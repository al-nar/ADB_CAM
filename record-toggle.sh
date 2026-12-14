#!/usr/bin/env bash
# Screen recorder toggle: start | pause | stop
# Pause/resume works by recording separate segments and joining them on stop,
# so the paused time is cut cleanly out of the final video.

export DISPLAY=${DISPLAY:-:0.0}
ACTION=${1:-}
ARG=${2:-}
SCRIPT_DIR=$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")

# --- Paths / state --------------------------------------------------------
RUN_DIR="${XDG_RUNTIME_DIR:-/tmp}/screen_rec_$(id -u)"
mkdir -p "$RUN_DIR" && chmod 700 "$RUN_DIR"

LOCK_FILE="$RUN_DIR/lock"
PID_FILE="$RUN_DIR/ffmpeg.pid"
PAUSE_FILE="$RUN_DIR/paused"
SESSION_FILE="$RUN_DIR/session"
SEG_FILE="$RUN_DIR/seg_count"
AUDIO_FILE="$RUN_DIR/audio_src"
MOD_FILE="$RUN_DIR/echo_module.id"
PHONE_AUDIO_FIFO="$RUN_DIR/phone_audio.pcm"
PHONE_AUDIO_CONNECTED="$RUN_DIR/phone_audio.connected"
PHONE_AUDIO_PID_FILE="$RUN_DIR/phone_audio.pid"
PHONE_AUDIO_LOG="$RUN_DIR/phone_audio.log"
CAM_PID_FILE="$RUN_DIR/circle_cam.pid"
OVERLAY_STATE_FILE="$RUN_DIR/overlay_state"
LOG_FILE="$RUN_DIR/ffmpeg.log"

OUT_DIR="${REC_OUT_DIR:-$HOME/Videos}"
SEG_DIR="$OUT_DIR/.rec_segments"
FINAL_TEMP="$OUT_DIR/.temp_screen_recording.mp4"
mkdir -p "$OUT_DIR"

UI="$SCRIPT_DIR/rec-ui.py"
CAM="$SCRIPT_DIR/circle-cam.py"
DIALOG="$SCRIPT_DIR/rec-dialog.py"   # always-on-top selection dialogs (falls back to zenity/yad/Tk)
NOTIFY_DELAY=2.1   # lets the on-screen notification disappear before capturing

# --- Single-instance lock -------------------------------------------------
# A "pid lock" instead of flock. A flock file descriptor is inherited by any
# daemon started from this script (for example the adb server), and that
# daemon then holds the lock forever, so pause/stop silently do nothing.
LOCK_DIR="$RUN_DIR/lock.d"
SELF_NAME=$(basename "$0")

acquire_lock() {
    local i holder
    for i in 1 2 3; do
        if mkdir "$LOCK_DIR" 2>/dev/null; then
            echo $$ > "$LOCK_DIR/pid"
            trap 'rm -rf "$LOCK_DIR"' EXIT
            return 0
        fi
        holder=$(cat "$LOCK_DIR/pid" 2>/dev/null)
        if [ -z "$holder" ]; then          # lock was just created; give it a moment
            sleep 0.3
            holder=$(cat "$LOCK_DIR/pid" 2>/dev/null)
        fi
        if [[ $holder =~ ^[0-9]+$ ]] && [ -d "/proc/$holder" ] \
           && tr '\0' ' ' < "/proc/$holder/cmdline" 2>/dev/null | grep -q -- "$SELF_NAME"; then
            return 1                       # another instance is really running
        fi
        rm -rf "$LOCK_DIR"                 # stale lock from a crashed instance
    done
    return 1
}
acquire_lock || exit 0

# --- Helpers --------------------------------------------------------------
notify_brief() {
    notify-send -t 2000 "$1" "$2" >/dev/null 2>&1
}

ui_error() {
    if [ -f "$UI" ] && command -v python3 >/dev/null 2>&1; then
        python3 "$UI" error "$1" || true
    else
        notify-send -u critical "Screen Recorder" "$1" >/dev/null 2>&1
        echo "$1" >&2
    fi
}

is_ffmpeg() {
    local pid=$1 state
    [[ $pid =~ ^[0-9]+$ ]] || return 1
    [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "ffmpeg" ] || return 1
    state=$(awk '{print $3}' "/proc/$pid/stat" 2>/dev/null)
    [ -n "$state" ] && [ "$state" != "Z" ]
}

recording_live() {
    is_ffmpeg "$(cat "$PID_FILE" 2>/dev/null)"
}

is_cam() {
    local pid=$1
    [[ $pid =~ ^[0-9]+$ ]] || return 1
    tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q "circle-cam"
}

stop_cam() {
    local f pid
    # Current pidfile plus the one used by the old version of this script.
    for f in "$CAM_PID_FILE" /tmp/circle_cam.pid; do
        pid=$(cat "$f" 2>/dev/null)
        is_cam "$pid" && kill "$pid" 2>/dev/null
        rm -f "$f"
    done
    # Catch stray/orphaned camera processes that have no pidfile.
    # Anchored so it only matches "python3 ... circle-cam.py", not an editor.
    pkill -u "$(id -u)" -f '^python3? .*circle-cam\.py' 2>/dev/null
    sleep 0.3
    pkill -9 -u "$(id -u)" -f '^python3? .*circle-cam\.py' 2>/dev/null
    stop_phone_cam
    stop_net_cam
    rm -f "$OVERLAY_STATE_FILE"
    rm -f "$CAMREC_ID_FILE"
    rm -f "$CAM_ROWS_FILE" "$CAM_CUR_FILE"
    return 0
}

# --- Phone camera (scrcpy -> v4l2loopback) --------------------------------
PHONE_CAM_DEV="${PHONE_CAM_DEV:-/dev/video10}"
PHONE_CAM_ID="${PHONE_CAM_ID:-1}"            # 1 = front, 0 = back
PHONE_CAM_SIZE="${PHONE_CAM_SIZE:-1280x720}"
PHONE_ADB="${PHONE_ADB:-}"                   # optional, e.g. 192.168.40.235:36745
SCRCPY_PID_FILE="$RUN_DIR/scrcpy.pid"
SCRCPY_LOG="$RUN_DIR/scrcpy.log"
PHONE_CAMERA_BRIDGE="$SCRIPT_DIR/phone-camera-bridge.py"
CAMREC_CONTROL_SOCKET="${XDG_RUNTIME_DIR:-/tmp/camrec-$(id -u)}/camrec-camera.sock"
CAMREC_PID_FILE="$RUN_DIR/camrec-camera.pid"
CAMREC_ID_FILE="$RUN_DIR/camrec-camera.id"
CAMREC_LOG="$RUN_DIR/camrec-camera.log"
CAM_LOG="$RUN_DIR/circle-cam.log"
PHONE_AUDIO_HELPER="$SCRIPT_DIR/phone-audio.py"
PHONE_AUDIO_PORT=28750

# --- Camera takeover: free the camera if other apps are using it ------------
CAM_TAKEOVER="${CAM_TAKEOVER:-1}"    # 1 = close other apps that hold the camera; 0 = leave them alone
TAKEOVER_LOG="$RUN_DIR/takeover.log"
# Never close these: audio/video system services and our own helpers.
PROTECTED_RE='^(pipewire|pipewire-pulse|wireplumber|pulseaudio|Xorg|Xwayland|systemd|dbus-daemon|xfce4-session|xfwm4|scrcpy)$'
# Phone packages that must never be force-stopped.
PHONE_PROTECTED_RE='^(android|com\.android\.shell|com\.android\.systemui|com\.android\.phone|com\.android\.server\..*|com\.google\.android\.gms)$'

# Prints the PIDs that have device $1 open (only our own processes are visible/killable).
pids_using_device() {
    local real
    real=$(readlink -f "$1" 2>/dev/null)
    [ -n "$real" ] || return 0
    find /proc/[0-9]*/fd -maxdepth 1 -lname "$real" -printf '%h\n' 2>/dev/null \
        | sed 's#/proc/\([0-9]*\)/fd#\1#' | sort -un
}

# Close other programs on this PC that are using camera device $1.
free_camera() {
    [ "$CAM_TAKEOVER" = "1" ] || return 0
    local dev=$1 pid name me keep1 keep2 closed=() names=""
    [ -e "$dev" ] || return 0
    me=$(id -u)
    keep1=$(cat "$SCRCPY_PID_FILE" 2>/dev/null)
    keep2=$(cat "$NETCAM_PID_FILE" 2>/dev/null)
    for pid in $(pids_using_device "$dev"); do
        [ "$pid" = "$$" ] && continue
        [ "$pid" = "$keep1" ] || [ "$pid" = "$keep2" ] && continue
        [ "$(stat -c %u "/proc/$pid" 2>/dev/null)" = "$me" ] || continue
        name=$(cat "/proc/$pid/comm" 2>/dev/null)
        [[ $name =~ $PROTECTED_RE ]] && continue
        if kill "$pid" 2>/dev/null; then
            closed+=("$pid:$name")
            names+="$name "
        fi
    done
    [ "${#closed[@]}" -gt 0 ] || return 0
    sleep 1.5
    for pid in "${closed[@]}"; do
        name=${pid#*:}; pid=${pid%%:*}
        # still alive after a polite request: force it
        [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "$name" ] && kill -9 "$pid" 2>/dev/null
    done
    sleep 0.3
    echo "$(date +%T) took over $dev from: $names" >> "$TAKEOVER_LOG"
    notify_brief "Camera taken over" "Closed: $names"
    return 0
}

# Prints the package names of phone apps that currently hold the camera.
phone_camera_clients() {
    local dump section
    dump=$(timeout 8 adb -s "$1" shell dumpsys media.camera 2>/dev/null | tr -d '\r')
    [ -n "$dump" ] || return 0
    # Prefer the "Active Camera Clients" part; otherwise use lines about open devices.
    section=$(awk '/Active Camera Clients/{f=1; next} /^== /{f=0} f' <<<"$dump")
    if [ -z "${section//[[:space:]]/}" ]; then
        section=$(grep -iE 'device is open|client package|client name' <<<"$dump")
    fi
    grep -oE '[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+' <<<"$section" | sort -u
}

# Force-stop phone apps that are holding the camera (best effort).
free_phone_camera() {
    [ "$CAM_TAKEOVER" = "1" ] || return 0
    local serial=$1 installed p stopped=""
    installed=$(timeout 8 adb -s "$serial" shell pm list packages 2>/dev/null | tr -d '\r' | sed 's/^package://')
    [ -n "$installed" ] || return 0
    for p in $(phone_camera_clients "$serial"); do
        grep -qx -- "$p" <<<"$installed" || continue     # only real installed packages
        [[ $p =~ $PHONE_PROTECTED_RE ]] && continue
        if timeout 8 adb -s "$serial" shell am force-stop "$p" >/dev/null 2>&1; then
            stopped+="$p "
        fi
    done
    if [ -n "$stopped" ]; then
        echo "takeover: force-stopped on phone: $stopped" >> "$SCRCPY_LOG"
        notify_brief "Phone camera taken over" "Stopped: $stopped"
        sleep 1
    fi
    return 0
}

# --- Network camera (no adb): phone app serves video, ffmpeg feeds the virtual camera
NET_URL_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle/net_url"
NETCAM_PID_FILE="$RUN_DIR/netcam.pid"
NETCAM_LOG="$RUN_DIR/netcam.log"
NET_URL=""
PHONE_SOURCE=""      # "adb" (scrcpy) or "net" (URL) once a phone camera is chosen

is_netcam() {
    local pid=$1
    [[ $pid =~ ^[0-9]+$ ]] || return 1
    [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "ffmpeg" ] || return 1
    tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q -- '-f v4l2 '
}

stop_net_cam() {
    local pid i
    pid=$(cat "$NETCAM_PID_FILE" 2>/dev/null)
    if is_netcam "$pid"; then
        kill "$pid" 2>/dev/null
        for i in $(seq 1 25); do is_netcam "$pid" || break; sleep 0.2; done
        is_netcam "$pid" && kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$NETCAM_PID_FILE"
    # A bridge without a pidfile (never matches the screen-recording ffmpeg).
    pkill -u "$(id -u)" -f "^ffmpeg .*-f v4l2 $PHONE_CAM_DEV" 2>/dev/null
    return 0
}

# Asks for the stream address. Sets NET_URL. Returns 1 if cancelled.
net_url_dialog() {
    local base msg url attempt
    base="Use a camera app on the phone (no adb needed)"$'\n\n'
    base+="1. Install IP Webcam or DroidCam on the phone and start its server."$'\n'
    base+="2. Type the video address it shows below."$'\n\n'
    base+="Examples:"$'\n'
    base+="  http://192.168.40.235:8080/video     (IP Webcam)"$'\n'
    base+="  http://192.168.40.235:4747/video     (DroidCam)"$'\n'
    base+="  rtsp://192.168.40.235:8554/live      (RTSP)"$'\n\n'
    base+="Different network? Install Tailscale on the phone and this PC, then use"$'\n'
    base+="the phone's 100.x.y.z address. Press Back to return to the list."
    msg="$base"

    for attempt in 1 2 3; do
        url=$(phone_prompt "$msg" "$NET_URL_FILE") || return 1
        url=${url//[[:space:]]/}
        [ -z "$url" ] && return 1
        if [[ $url =~ ^(https?|rtsp|rtmp|srt|udp|tcp)://[^[:space:]]+$ ]]; then
            mkdir -p "$(dirname "$NET_URL_FILE")"
            echo "$url" > "$NET_URL_FILE"
            NET_URL=$url
            return 0
        fi
        msg="Invalid address: '$url'. It must start with http://, https://, rtsp:// ..."$'\n\n'"$base"
    done
    return 1
}

# Starts the ffmpeg bridge: stream URL -> virtual camera. Returns 0 when frames flow.
start_net_cam() {
    local url=$1 pid i extra=()
    [ -n "$url" ] || return 1
    stop_net_cam
    free_camera "$PHONE_CAM_DEV"
    : > "$NETCAM_LOG"
    case "$url" in
        rtsp://*)       extra+=(-rtsp_transport tcp) ;;
        http://*|https://*) extra+=(-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5) ;;
    esac
    ffmpeg -nostdin -hide_banner -loglevel info -nostats \
        -fflags nobuffer -flags low_delay "${extra[@]}" -i "$url" \
        -an -pix_fmt yuv420p -f v4l2 "$PHONE_CAM_DEV" \
        >>"$NETCAM_LOG" 2>&1 9>&- </dev/null &
    pid=$!
    echo "$pid" > "$NETCAM_PID_FILE"

    for i in $(seq 1 60); do   # up to ~15 seconds
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$NETCAM_PID_FILE"
            return 1
        fi
        if grep -q '^Output #0' "$NETCAM_LOG" 2>/dev/null; then
            sleep 1.5          # make sure it keeps running after opening the output
            kill -0 "$pid" 2>/dev/null && return 0
            rm -f "$NETCAM_PID_FILE"
            return 1
        fi
        sleep 0.25
    done
    stop_net_cam
    return 1
}

# --- Camera layout: circle overlay or fullscreen -----------------------------
CAM_LAYOUT="${CAM_LAYOUT:-ask}"      # ask | circle | fullscreen  (ask = show the question each time)
LAYOUT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle/layout"

# Prints "circle" or "fullscreen". Asks unless CAM_LAYOUT is preset.
choose_layout() {
    local last choice items
    case "$CAM_LAYOUT" in
        circle|fullscreen) echo "$CAM_LAYOUT"; return 0 ;;
    esac
    last=$(cat "$LAYOUT_FILE" 2>/dev/null)
    if [ "$last" = "fullscreen" ]; then
        items=(fullscreen "Fullscreen window (starts maximized; minimize, resize and move it like any window)"
               circle     "Circle overlay (small round window over your screen)")
    else
        items=(circle     "Circle overlay (small round window over your screen)"
               fullscreen "Fullscreen window (starts maximized; minimize, resize and move it like any window)")
    fi
    choice=$(choose_item "Camera layout" \
        "How should the camera appear in the recording?"$'\n'"The one you used last is listed first. Cancel = circle overlay." \
        "Use circle" "${items[@]}") || choice="circle"
    case "$choice" in
        circle|fullscreen) ;;
        *) choice="circle" ;;
    esac
    mkdir -p "$(dirname "$LAYOUT_FILE")"
    echo "$choice" > "$LAYOUT_FILE"
    echo "$choice"
}

# --- Camera orientation: ask the phone how its camera sensor is mounted -------
# Android reports the camera's sensor orientation (0/90/180/270). The raw picture
# has to be turned clockwise by that angle to be upright with the phone held
# upright. Prints the number of 90-degree clockwise steps (0-3); 0 if unknown.
phone_default_rotation() {
    local serial=$1 id=$2 deg
    deg=$(timeout 15 adb -s "$serial" shell dumpsys media.camera 2>/dev/null | tr -d '\r' | awk -v want="$id" '
        /static information/ {
            h = $0
            sub(/ *static information.*/, "", h)
            sub(/ *\(v[0-9.]+\) *$/, "", h)
            sub(/.*[^0-9]/, "", h)
            cur = h
            next
        }
        /android\.sensor\.orientation/ { w = 1; next }
        w {
            if (match($0, /\[ *[0-9]+/)) {
                v = substr($0, RSTART, RLENGTH)
                gsub(/[^0-9]/, "", v)
                if (cur == want) { print v; exit }
            }
            w = 0
        }')
    case "$deg" in
        90)  echo 1 ;;
        180) echo 2 ;;
        270) echo 3 ;;
        *)   echo 0 ;;
    esac
}

# --- Switching cameras while recording (phones connected with adb) -----------
CAM_ROWS_FILE="$RUN_DIR/cam_rows"       # cameras of the phone in use: id|facing|max|sizes
CAM_CUR_FILE="$RUN_DIR/cam_current"     # serial|id of the camera in use

# Starts the camera window. Uses CAM_DEVICE CAM_MIRROR CAM_FACING CAM_ROTATE_DEFAULT.
# $1 = circle | fullscreen
launch_overlay() {
    local pid attempt i
    [ -n "$CAM_DEVICE" ] && [ -f "$CAM" ] || return 1
    printf '%s|%s|%s|%s|%s\n' \
        "$CAM_DEVICE" "$CAM_MIRROR" "$CAM_FACING" "$CAM_ROTATE_DEFAULT" "$1" > "$OVERLAY_STATE_FILE"
    mkdir -p "$(dirname "$LAYOUT_FILE")"
    printf '%s\n' "$1" > "$LAYOUT_FILE"
    : > "$CAM_LOG"
    for attempt in 1 2 3; do
        CAM_DEVICE="$CAM_DEVICE" CAM_MIRROR="$CAM_MIRROR" CAM_FACING="$CAM_FACING" CAM_LAYOUT="$1" \
            CAM_ROTATE_DEFAULT="$CAM_ROTATE_DEFAULT" CAM_CMD_FILE="$CAM_CMD_FILE" \
            python3 "$CAM" >>"$CAM_LOG" 2>&1 9>&- &
        pid=$!
        echo "$pid" > "$CAM_PID_FILE"
        for i in $(seq 1 15); do
            if grep -qx "CAMERA_FRAME_READY $pid" "$CAM_LOG" 2>/dev/null && is_cam "$pid"; then
                return 0
            fi
            is_cam "$pid" || break
            sleep 0.2
        done
        if is_cam "$pid"; then
            kill "$pid" 2>/dev/null
            wait "$pid" 2>/dev/null || true
        fi
        printf 'Camera preview did not receive a frame on startup attempt %s/3.\n' \
            "$attempt" >>"$CAM_LOG"
        sleep "$attempt"
    done
    rm -f "$CAM_PID_FILE"
    return 1
}

# Closes only the camera window (the phone stream keeps running) and waits until it is gone.
stop_overlay() {
    local pid i
    pid=$(cat "$CAM_PID_FILE" 2>/dev/null)
    is_cam "$pid" && kill "$pid" 2>/dev/null
    rm -f "$CAM_PID_FILE"
    pkill -u "$(id -u)" -f '^python3? .*circle-cam\.py' 2>/dev/null
    for i in $(seq 1 15); do
        pgrep -u "$(id -u)" -f '^python3? .*circle-cam\.py' >/dev/null 2>&1 || break
        sleep 0.2
    done
}

# Prints the camera row that follows camera id $1 in CAM_ROWS (wraps around).
next_camera_row() {
    local cur=$1 i id idx=0
    for i in "${!CAM_ROWS[@]}"; do
        IFS='|' read -r id _ <<<"${CAM_ROWS[$i]}"
        [ "$id" = "$cur" ] && idx=$i
    done
    echo "${CAM_ROWS[$(( (idx + 1) % ${#CAM_ROWS[@]} ))]}"
}

# Restarts the phone stream on camera ($1 id, $2 facing, $3 sizes).
switch_phone_camera_to() {
    PHONE_CAM_ID=$1
    PHONE_FACING=$2
    PHONE_CAM_SIZE_USED=$(pick_size "$3")
    start_phone_cam
}

# --- Shortcuts that only exist while recording -------------------------------
# Ctrl+Shift+S (and the others) are normal shortcuts in other programs: Save As,
# private window, and so on. A desktop-wide shortcut takes the key away from every
# program, so these are registered only while a recording is running and removed
# afterwards. Ctrl+Shift+R (start) is the one that stays registered all the time.
SELF_PATH=$(readlink -f "$0")
CAM_CMD_FILE="$RUN_DIR/cam_cmd"
HOTKEYS=(
    "<Primary><Shift>P|pause"
    "<Primary><Shift>S|stop"
    "<Primary><Shift>O|rotate"
    "<Primary><Shift>X|switch"
    "<Primary><Shift>F|layout"
    "<Primary><Shift>Up|zoom in"
    "<Primary><Shift>Down|zoom out"
)

bind_start_hotkey() {
    command -v xfconf-query >/dev/null 2>&1 || return 0
    local key="<Primary><Shift>R"
    xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -n -t string -s "$SELF_PATH start" >/dev/null 2>&1 \
        || xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -s "$SELF_PATH start" >/dev/null 2>&1
}

bind_hotkeys() {
    command -v xfconf-query >/dev/null 2>&1 || return 0
    local e key cmd
    for e in "${HOTKEYS[@]}"; do
        key=${e%%|*}; cmd=${e#*|}
        xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -n -t string -s "$SELF_PATH $cmd" >/dev/null 2>&1 \
            || xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -s "$SELF_PATH $cmd" >/dev/null 2>&1
    done
    return 0
}

unbind_hotkeys() {
    command -v xfconf-query >/dev/null 2>&1 || return 0
    local e key
    for e in "${HOTKEYS[@]}"; do
        key=${e%%|*}
        xfconf-query -c xfce4-keyboard-shortcuts -p "/commands/custom/$key" -r >/dev/null 2>&1
    done
    return 0
}

# Nothing is recording but one of our shortcuts fired: release all of them and hand
# the key press back to the program you were using ($1 = key name for xdotool).
passthrough() {
    unbind_hotkeys
    if command -v xdotool >/dev/null 2>&1; then
        sleep 0.4      # let the desktop let go of the shortcut first
        xdotool key --clearmodifiers "$1" >/dev/null 2>&1
    else
        notify_brief "Shortcut released" "Press it again to use it in your program"
    fi
    return 0
}

# --- Phone auto-rotate (so the picture follows how you hold the phone) -------
PHONE_AUTOROTATE="${PHONE_AUTOROTATE:-1}"   # 1 = turn on the phone's auto-rotate while recording
ACCEL_FILE="$RUN_DIR/accel_rotation"

# Remember the phone's current auto-rotate setting, then switch it on.
enable_autorotate() {
    [ "$PHONE_AUTOROTATE" = "1" ] || return 0
    local old
    old=$(timeout 5 adb -s "$1" shell settings get system accelerometer_rotation 2>/dev/null | tr -d '\r')
    [[ $old =~ ^[01]$ ]] || return 0
    echo "$1 $old" > "$ACCEL_FILE"
    if [ "$old" != "1" ]; then
        timeout 5 adb -s "$1" shell settings put system accelerometer_rotation 1 >/dev/null 2>&1
    fi
    return 0
}

# Put the phone's auto-rotate setting back the way it was.
restore_autorotate() {
    [ -f "$ACCEL_FILE" ] || return 0
    local serial old
    read -r serial old < "$ACCEL_FILE"
    rm -f "$ACCEL_FILE"
    [[ $old =~ ^[01]$ ]] || return 0
    timeout 5 adb -s "$serial" shell settings put system accelerometer_rotation "$old" >/dev/null 2>&1
    return 0
}

stop_phone_cam() {
    local pid i
    pid=$(cat "$CAMREC_PID_FILE" 2>/dev/null)
    if [[ $pid =~ ^[0-9]+$ ]] && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "python3" ]; then
        kill "$pid" 2>/dev/null
        for i in $(seq 1 25); do [ -d "/proc/$pid" ] || break; sleep 0.2; done
        [ -d "/proc/$pid" ] && kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$CAMREC_PID_FILE"
    pid=$(cat "$SCRCPY_PID_FILE" 2>/dev/null)
    if [[ $pid =~ ^[0-9]+$ ]] && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "scrcpy" ]; then
        kill "$pid" 2>/dev/null
        for i in $(seq 1 25); do [ -d "/proc/$pid" ] || break; sleep 0.2; done
        [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "scrcpy" ] && kill -9 "$pid" 2>/dev/null
    fi
    rm -f "$SCRCPY_PID_FILE"
    # Stray camera sessions (e.g. one started by hand) would keep the phone's
    # camera busy and cause "system-wide limit for open cameras".
    pkill -u "$(id -u)" -f '^scrcpy .*--video-source=camera' 2>/dev/null
    restore_autorotate
    return 0
}

PHONE_ADDR_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle/phone_addr"

adb_has_device() {
    adb devices 2>/dev/null | awk 'NR>1 && $2=="device"{f=1} END{exit !f}'
}

# Shows an input box with $1 as the text. Prints what was typed.
# Returns 1 if cancelled or no dialog tool is available.
phone_prompt() {
    local msg=$1 deffile=${2:-$PHONE_ADDR_FILE} last out rc
    last=$(cat "$deffile" 2>/dev/null)
    if [ -f "$DIALOG" ] && command -v python3 >/dev/null 2>&1; then
        out=$(python3 "$DIALOG" entry "Phone camera" "$msg" "Back" "Connect" "$last" 2>/dev/null); rc=$?
        if [ "$rc" -eq 0 ]; then printf '%s\n' "$out"; return 0; fi
        [ "$rc" -eq 1 ] && return 1
    fi
    if command -v zenity >/dev/null 2>&1; then
        zenity --entry --title="Phone camera" --width=480 \
            --ok-label="Connect" --cancel-label="Back" \
            --text="$msg" --entry-text="$last" 2>/dev/null
    elif command -v yad >/dev/null 2>&1; then
        yad --entry --title="Phone camera" --width=480 \
            --button="Back:1" --button="Connect:0" \
            --text="$msg" --entry-text="$last" 2>/dev/null
    else
        PROMPT_MSG="$msg" PROMPT_DEF="$last" python3 - 2>/dev/null <<'PY'
import os
import tkinter as tk
from tkinter import simpledialog
root = tk.Tk()
root.withdraw()
r = simpledialog.askstring("Phone camera", os.environ["PROMPT_MSG"],
                           initialvalue=os.environ.get("PROMPT_DEF", ""),
                           parent=root)
if r:
    print(r.strip())
PY
    fi
}

# --- Device discovery: list adb devices, show hardware, pick a camera -------
declare -A DEV_LABEL DEV_SDK DEV_NAME
declare -A CAMREC_LABEL
DEV_SERIALS=()
CAMREC_DEVICE_IDS=()
DEV_PROBLEMS=""
CAM_ROWS=()
PHONE_SERIAL=""
PHONE_FACING="front"
PHONE_CAM_SIZE_USED=""
AUTO_SELECT_SINGLE="${AUTO_SELECT_SINGLE:-0}"   # 1 = skip the chooser when only one phone is available

scan_camrec_devices() {
    CAMREC_DEVICE_IDS=()
    CAMREC_LABEL=()
    [ -S "$CAMREC_CONTROL_SOCKET" ] || return 0
    local entry device_id model
    while IFS='|' read -r device_id model; do
        [ -n "$device_id" ] || continue
        CAMREC_DEVICE_IDS+=("$device_id")
        CAMREC_LABEL[$device_id]="CAM_REC phone: $model"
    done < <(
        python3 "$PHONE_CAMERA_BRIDGE" --list 2>/dev/null |
            python3 -c 'import json,sys; data=json.load(sys.stdin); [sys.stdout.write(d["id"]+"|"+d["model"]+"\n") for d in data.get("devices", [])]' 2>/dev/null
    )
}

# choose_item TITLE TEXT CANCEL_LABEL ID LABEL [ID LABEL ...]
# Shows a list and prints the chosen ID. Returns 1 on cancel/no dialog tool.
choose_item() {
    local title=$1 text=$2 cancel=$3 out rc
    shift 3
    if [ -f "$DIALOG" ] && command -v python3 >/dev/null 2>&1; then
        out=$(python3 "$DIALOG" list "$title" "$text" "$cancel" "$@" 2>/dev/null); rc=$?
        if [ "$rc" -eq 0 ] && [ -n "$out" ]; then printf '%s\n' "$out"; return 0; fi
        [ "$rc" -eq 1 ] && return 1
        # any other result: the on-top dialog could not be shown, use the fallbacks below
    fi
    if command -v zenity >/dev/null 2>&1; then
        out=$(zenity --list --title="$title" --text="$text" --width=700 --height=380 \
            --column=ID --column="Option" --hide-column=1 --print-column=1 \
            --ok-label="Select" --cancel-label="$cancel" "$@" 2>/dev/null) || return 1
    elif command -v yad >/dev/null 2>&1; then
        out=$(yad --list --title="$title" --text="$text" --width=700 --height=380 \
            --column=ID --column="Option" --hide-column=1 --print-column=1 --separator= \
            --button="$cancel:1" --button="Select:0" "$@" 2>/dev/null) || return 1
        out=${out%|}
    else
        out=$(python3 - "$title" "$text" "$cancel" "$@" 2>/dev/null <<'PY'
import sys, tkinter as tk
title, text, cancel = sys.argv[1:4]
rest = sys.argv[4:]
ids, labels = rest[0::2], rest[1::2]
root = tk.Tk()
root.title(title)
tk.Label(root, text=text, justify="left").pack(padx=12, pady=8)
lb = tk.Listbox(root, width=80, height=min(12, max(4, len(labels))), exportselection=False)
for l in labels:
    lb.insert("end", l)
lb.selection_set(0)
lb.pack(padx=12)
res = []
def ok(*_):
    s = lb.curselection()
    if s:
        res.append(ids[s[0]])
    root.destroy()
bf = tk.Frame(root)
bf.pack(pady=8)
tk.Button(bf, text="Select", command=ok).pack(side="left", padx=6)
tk.Button(bf, text=cancel, command=root.destroy).pack(side="left", padx=6)
lb.bind("<Double-Button-1>", ok)
root.bind("<Return>", ok)
root.bind("<Escape>", lambda e: root.destroy())
root.attributes("-topmost", True)
root.mainloop()
if res:
    print(res[0])
PY
) || return 1
    fi
    [ -n "$out" ] || return 1
    printf '%s\n' "$out"
}

choose_audio_source() {
    AUDIO_SOURCE=pc
    [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ] && return 0
    local choice
    choice=$(choose_item "Recording audio source" \
        "Choose which microphone to include in this Linux screen recording." \
        "Cancel" \
        pc "PC microphone (default)" \
        phone "AL-LINK phone microphone (activate on the phone)") || return 1
    case "$choice" in
        pc|phone) AUDIO_SOURCE=$choice ;;
        *) return 1 ;;
    esac
}

# Fills DEV_SERIALS / DEV_LABEL / DEV_SDK / DEV_PROBLEMS from `adb devices`.
scan_adb_devices() {
    DEV_SERIALS=(); DEV_LABEL=(); DEV_SDK=(); DEV_NAME=(); DEV_PROBLEMS=""
    local serial state rest info manu model rel sdk chars kind conn name
    while read -r serial state rest; do
        [ -z "$serial" ] && continue
        [ -z "$state" ] && continue
        [[ $serial == \** ]] && continue
        case "$state" in
            device) ;;
            unauthorized) DEV_PROBLEMS+="$serial: unauthorized (accept the USB debugging prompt on the phone)"$'\n'; continue ;;
            offline)      DEV_PROBLEMS+="$serial: offline (unplug/replug or reconnect it)"$'\n'; continue ;;
            *) continue ;;
        esac
        info=$(timeout 5 adb -s "$serial" shell \
            'getprop ro.product.manufacturer; getprop ro.product.model; getprop ro.build.version.release; getprop ro.build.version.sdk; getprop ro.build.characteristics' \
            2>/dev/null | tr -d '\r')
        { read -r manu; read -r model; read -r rel; read -r sdk; read -r chars; } <<<"$info"
        [[ $sdk =~ ^[0-9]+$ ]] || sdk=0
        kind="Phone"
        case ",$chars," in *,tablet,*) kind="Tablet" ;; esac
        case "$serial" in
            *:*|*_adb-tls*) conn="Wi-Fi" ;;
            *)              conn="USB" ;;
        esac
        if [ -n "$manu" ] && [[ $model == "$manu"* ]]; then name=$model; else name="$manu $model"; fi
        [ -z "${name// /}" ] && name="Unknown device"
        DEV_SERIALS+=("$serial")
        DEV_NAME[$serial]=$name
        DEV_SDK[$serial]=$sdk
        DEV_LABEL[$serial]="$kind: $name | Android ${rel:-?} | $conn ($serial)"
        [ "$sdk" -lt 31 ] && DEV_LABEL[$serial]+=" | camera needs Android 12+"
    done < <(adb devices 2>/dev/null | tail -n +2)
}

# Fills CAM_ROWS with "id|facing|maxsize|sizes" using scrcpy --list-cameras.
list_cameras() {
    CAM_ROWS=()
    local line id="" facing="" max="" sizes=""
    local re='--camera-id=([0-9]+)[[:space:]]*\(([a-z]+),[[:space:]]*([0-9]+x[0-9]+)'
    local re2='^[[:space:]]*-[[:space:]]+([0-9]+x[0-9]+)'
    while IFS= read -r line; do
        if [[ $line =~ $re ]]; then
            [ -n "$id" ] && CAM_ROWS+=("$id|$facing|$max|$sizes")
            id=${BASH_REMATCH[1]}; facing=${BASH_REMATCH[2]}; max=${BASH_REMATCH[3]}; sizes=""
        elif [ -n "$id" ] && [[ $line =~ $re2 ]]; then
            sizes+="${BASH_REMATCH[1]} "
        fi
    done < <(timeout 20 scrcpy -s "$1" --list-cameras 2>&1 | tr -d '\r')
    [ -n "$id" ] && CAM_ROWS+=("$id|$facing|$max|$sizes")
    return 0
}

# pick_size "WxH WxH ..." -> prints the size to use (preferred one if supported).
pick_size() {
    local want=$PHONE_CAM_SIZE s w h area best="" bestarea=0 maxs="" maxarea=0
    [ -z "${1// /}" ] && { echo "$want"; return; }
    for s in $1; do [ "$s" = "$want" ] && { echo "$want"; return; }; done
    # Not supported: smallest size that is at least 1280x720, else the largest.
    for s in $1; do
        w=${s%x*}; h=${s#*x}; area=$((w * h))
        if [ "$w" -ge 1280 ] && [ "$h" -ge 720 ]; then
            if [ -z "$best" ] || [ "$area" -lt "$bestarea" ]; then best=$s; bestarea=$area; fi
        fi
        if [ "$area" -gt "$maxarea" ]; then maxs=$s; maxarea=$area; fi
    done
    echo "${best:-${maxs:-$want}}"
}

# Lets the user pick a camera on device $1. Sets PHONE_SERIAL, PHONE_CAM_ID,
# PHONE_FACING, PHONE_CAM_SIZE_USED. Returns 1 if cancelled / none found.
select_camera_for() {
    local serial=$1 row id facing max sizes items=() choice
    list_cameras "$serial"
    if [ "${#CAM_ROWS[@]}" -eq 0 ]; then
        notify_brief "No cameras found" "${DEV_NAME[$serial]} did not report any camera"
        return 1
    fi
    if [ "${#CAM_ROWS[@]}" -eq 1 ]; then
        choice=${CAM_ROWS[0]%%|*}
    else
        for row in "${CAM_ROWS[@]}"; do
            IFS='|' read -r id facing max sizes <<<"$row"
            items+=("$id" "${facing^} camera (id $id), up to $max")
        done
        choice=$(choose_item "Choose camera" "Cameras found on ${DEV_NAME[$serial]}:" "Back" "${items[@]}") || return 1
    fi
    for row in "${CAM_ROWS[@]}"; do
        IFS='|' read -r id facing max sizes <<<"$row"
        if [ "$id" = "$choice" ]; then
            PHONE_SERIAL=$serial
            PHONE_CAM_ID=$id
            PHONE_FACING=$facing
            PHONE_CAM_SIZE_USED=$(pick_size "$sizes")
            return 0
        fi
    done
    return 1
}

# Asks for IP:PORT and runs `adb connect`. Returns 0 on success.
wifi_connect_dialog() {
    local base msg addr out attempt
    base="Connect your phone over Wi-Fi or Tailscale"$'\n\n'
    base+="On the phone: Settings / Developer options / Wireless debugging."$'\n'
    base+="Look for 'IP address and Port' and type it below as IP:PORT."$'\n\n'
    base+="Example:  192.168.40.235:36745"$'\n\n'
    base+="For different networks, join the same Tailscale tailnet on both devices."$'\n\n'
    base+="First time? Use 'Pair device with pairing code' on the phone and run"$'\n'
    base+="adb pair IP:PAIRING_PORT in a terminal once. Press Back to return to the list."
    msg="$base"

    for attempt in 1 2 3; do
        addr=$(phone_prompt "$msg") || return 1
        addr=${addr//[[:space:]]/}
        [ -z "$addr" ] && return 1

        if [[ ! $addr =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}:[0-9]{1,5}$ ]]; then
            msg="Invalid format: '$addr'. Use IP:PORT, e.g. 192.168.40.235:36745"$'\n\n'"$base"
            continue
        fi
        out=$(timeout 10 adb connect "$addr" 2>&1)
        if grep -qiE 'connected to|already connected' <<<"$out"; then
            mkdir -p "$(dirname "$PHONE_ADDR_FILE")"
            echo "$addr" > "$PHONE_ADDR_FILE"
            return 0
        fi
        msg="Could not connect to $addr:"$'\n'"${out:-no response (timeout)}"$'\n\n'
        msg+="Check that Wireless debugging is ON and the port is current (it changes"$'\n'
        msg+="each time it is toggled). For remote access, both devices need Tailscale on the same tailnet."$'\n\n'"$base"
    done
    return 1
}

# Main entry: detect adb devices, show them, let the user pick device + camera.
# Returns 0 when a camera was chosen, 1 when we should use the PC camera.
select_phone_camera() {
    PHONE_SERIAL=""
    PHONE_SOURCE=""
    local have_adb=1 saved_addr
    if ! command -v adb >/dev/null 2>&1 || ! command -v scrcpy >/dev/null 2>&1; then
        have_adb=0
    fi
    if [ ! -e "$PHONE_CAM_DEV" ]; then
        notify_brief "Phone camera" "v4l2loopback not loaded ($PHONE_CAM_DEV missing)"
        return 1
    fi

    if [ "$have_adb" = "1" ]; then
        notify_brief "Phone camera" "Looking for connected devices..."
        adb start-server >/dev/null 2>&1
        saved_addr=${PHONE_ADB:-$(cat "$PHONE_ADDR_FILE" 2>/dev/null || true)}
        [ -n "$saved_addr" ] && timeout 10 adb connect "$saved_addr" >/dev/null 2>&1 || true
    fi

    local choice serial items text auto=$AUTO_SELECT_SINGLE
    while :; do
        scan_camrec_devices
        if [ "$have_adb" = "1" ]; then
            scan_adb_devices
        else
            DEV_SERIALS=(); DEV_PROBLEMS=""
        fi
        items=()
        for serial in "${DEV_SERIALS[@]}"; do
            items+=("dev:$serial" "${DEV_LABEL[$serial]}")
        done
        local camrec_id
        for camrec_id in "${CAMREC_DEVICE_IDS[@]}"; do
            items+=("camrec:$camrec_id" "${CAMREC_LABEL[$camrec_id]}")
        done
        [ "$have_adb" = "1" ] && items+=("wifi" "Connect a phone over Wi-Fi with adb (enter IP:PORT)...")
        items+=("url" "Network camera app, no adb (IP Webcam / DroidCam / RTSP address)..."
                "refresh" "Rescan devices"
                "pc" "Use the PC camera")

        if [ "$have_adb" != "1" ] && [ "${#CAMREC_DEVICE_IDS[@]}" -gt 0 ]; then
            text="AL-LINK phone connected in standby. Select it to start camera streaming."
        elif [ "$have_adb" != "1" ]; then
            text="adb or scrcpy is not installed. Connect AL-LINK in standby or use a network camera URL."
        elif [ "${#DEV_SERIALS[@]}" -eq 0 ]; then
            text="No Android device detected over adb."$'\n'
            if [ "${#CAMREC_DEVICE_IDS[@]}" -eq 0 ]; then
                text+="Plug in with USB, use Wi-Fi ADB, connect CAM_REC in standby, or use a network camera URL."
            else
                text+="A CAM_REC phone is also available in standby."
            fi
        else
            text="Pick the device to use as your camera."$'\n'
            text+="adb camera streaming needs Android 12 or newer."
        fi
        [ -n "$DEV_PROBLEMS" ] && text+=$'\n\n'"Not usable right now:"$'\n'"$DEV_PROBLEMS"

        if [ "$auto" = "1" ] \
            && [ "$(( ${#DEV_SERIALS[@]} + ${#CAMREC_DEVICE_IDS[@]} ))" -eq 1 ]; then
            if [ "${#DEV_SERIALS[@]}" -eq 1 ]; then
                choice="dev:${DEV_SERIALS[0]}"
            else
                choice="camrec:${CAMREC_DEVICE_IDS[0]}"
            fi
        else
            choice=$(choose_item "Phone camera" "$text" "Use PC camera" "${items[@]}") || return 1
        fi
        auto=0

        case "$choice" in
            pc|"") return 1 ;;
            refresh) continue ;;
            wifi) wifi_connect_dialog; continue ;;
            url)
                if net_url_dialog; then
                    PHONE_SOURCE="net"
                    return 0
                fi
                continue
                ;;
            dev:*)
                serial=${choice#dev:}
                if [ "${DEV_SDK[$serial]:-0}" -lt 31 ]; then
                    notify_brief "Not supported" "${DEV_NAME[$serial]} needs Android 12+ for camera streaming"
                    continue
                fi
                if select_camera_for "$serial"; then
                    PHONE_SOURCE="adb"
                    return 0
                fi
                ;;
            camrec:*)
                PHONE_SOURCE="camrec"
                PHONE_SERIAL=${choice#camrec:}
                return 0
                ;;
        esac
    done
}

# Starts scrcpy for the chosen device/camera. $1 = size, $2 = "nowin" to hide its window.
_launch_scrcpy() {
    local size=$1 mode=$2 pid i st cam_seen=0
    local extra=() runner=()
    [ "$mode" = "nowin" ] && extra+=(--no-window)
    # scrcpy prints its own messages to stdout. Into a file that is block-buffered,
    # so "sink started" would only appear when scrcpy exits. Force line buffering.
    command -v stdbuf >/dev/null 2>&1 && runner=(stdbuf -oL -eL)

    echo "=== attempt: scrcpy -s $PHONE_SERIAL --camera-id=$PHONE_CAM_ID --camera-size=$size ${extra[*]}" >> "$SCRCPY_LOG"
    "${runner[@]}" scrcpy -s "$PHONE_SERIAL" --video-source=camera --camera-id="$PHONE_CAM_ID" \
        --camera-size="$size" --camera-fps=30 \
        --no-audio --no-playback "${extra[@]}" --v4l2-sink="$PHONE_CAM_DEV" \
        >>"$SCRCPY_LOG" 2>&1 9>&- </dev/null &
    pid=$!
    echo "$pid" > "$SCRCPY_PID_FILE"

    for i in $(seq 1 75); do   # up to ~15 seconds
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$SCRCPY_PID_FILE"
            return 1
        fi
        # State of the latest attempt: 0 nothing yet, 1 camera opened,
        # 2 v4l2 sink started, 3 error reported.
        st=$(awk '/^=== attempt/{s=0} /ERROR/{s=3} /v4l2 sink started/{if(s<3)s=2} /Using camera/{if(s<1)s=1} END{print s+0}' "$SCRCPY_LOG" 2>/dev/null)
        case "$st" in
            3)
                stop_phone_cam
                return 1
                ;;
            2)
                sleep 1   # make sure the camera did not fail right after opening
                kill -0 "$pid" 2>/dev/null && return 0
                rm -f "$SCRCPY_PID_FILE"
                return 1
                ;;
            1)
                # Fallback if the "sink started" line is not seen: camera opened,
                # no error, process still alive for ~3 seconds.
                [ "$cam_seen" -eq 0 ] && cam_seen=$i
                if [ $((i - cam_seen)) -ge 15 ]; then
                    return 0
                fi
                ;;
        esac
        sleep 0.2
    done
    stop_phone_cam
    return 1
}

start_phone_cam() {
    local size
    [ -n "$PHONE_SERIAL" ] || return 1
    size=${PHONE_CAM_SIZE_USED:-$PHONE_CAM_SIZE}
    stop_phone_cam
    : > "$SCRCPY_LOG"
    enable_autorotate "$PHONE_SERIAL"
    free_phone_camera "$PHONE_SERIAL"   # close phone apps that hold the camera
    free_camera "$PHONE_CAM_DEV"        # and PC programs reading the virtual camera
    # Hide scrcpy's own window if this scrcpy supports it (it would otherwise
    # appear on screen and end up in the recording).
    if scrcpy --help 2>&1 | grep -q -- '--no-window'; then
        _launch_scrcpy "$size" nowin && return 0
        stop_phone_cam
        sleep 3   # give the phone time to release the camera before retrying
        enable_autorotate "$PHONE_SERIAL"
        free_phone_camera "$PHONE_SERIAL"
    fi
    _launch_scrcpy "$size" "" && return 0
    stop_phone_cam
    return 1
}

start_camrec_phone_cam() {
    local device_id=$1 pid i
    [ -S "$CAMREC_CONTROL_SOCKET" ] || return 1
    [ -f "$PHONE_CAMERA_BRIDGE" ] || return 1
    stop_phone_cam
    free_camera "$PHONE_CAM_DEV"
    : > "$CAMREC_LOG"
    python3 "$PHONE_CAMERA_BRIDGE" --stream "$device_id" \
        --video-device "$PHONE_CAM_DEV" >>"$CAMREC_LOG" 2>&1 9>&- </dev/null &
    pid=$!
    echo "$pid" > "$CAMREC_PID_FILE"
    for i in $(seq 1 100); do
        if ! kill -0 "$pid" 2>/dev/null; then
            rm -f "$CAMREC_PID_FILE"
            return 1
        fi
        if grep -q '^STREAM_READY$' "$CAMREC_LOG" 2>/dev/null; then
            sleep 0.5
            kill -0 "$pid" 2>/dev/null && return 0
            rm -f "$CAMREC_PID_FILE"
            return 1
        fi
        sleep 0.25
    done
    stop_phone_cam
    return 1
}

get_screen_size() {
    local size
    # Whole X screen (covers multi-monitor setups), not just the first mode.
    size=$(xrandr 2>/dev/null | sed -n 's/.*current \([0-9]\+\) x \([0-9]\+\).*/\1x\2/p' | head -n1)
    if [ -z "$size" ] && command -v xdpyinfo >/dev/null 2>&1; then
        size=$(xdpyinfo 2>/dev/null | awk '/dimensions:/{print $2; exit}')
    fi
    echo "${size:-1366x768}"
}

get_capture_size() {
    local size width height panel_height=0 panel_width panel_y line
    size=$(get_screen_size)
    width=${size%x*}
    height=${size#*x}

    if command -v xwininfo >/dev/null 2>&1; then
        while IFS= read -r line; do
            [[ $line == *'"xfce4-panel"'* ]] || continue
            if [[ $line =~ ([0-9]+)x([0-9]+)\+[0-9]+\+[0-9]+[[:space:]]+\+[0-9]+\+([0-9]+) ]]; then
                panel_width=${BASH_REMATCH[1]}
                panel_height=${BASH_REMATCH[2]}
                panel_y=${BASH_REMATCH[3]}
                if (( panel_width >= width && panel_y + panel_height >= height )); then
                    panel_height=$((height - panel_y))
                    break
                fi
                panel_height=0
            fi
        done < <(xwininfo -root -tree 2>/dev/null)
    fi

    if (( panel_height > 0 && panel_height < height )); then
        height=$((height - panel_height))
    fi
    echo "${width}x${height}"
}

setup_audio() {
    : > "$AUDIO_FILE"
    command -v pactl >/dev/null 2>&1 || return 0
    pactl info >/dev/null 2>&1 || return 0

    has_src() { pactl list short sources 2>/dev/null | awk '{print $2}' | grep -qx "NoiselessMic"; }

    if ! has_src; then
        local mod
        if mod=$(pactl load-module module-echo-cancel source_name=NoiselessMic 2>/dev/null); then
            echo "$mod" > "$MOD_FILE"
            sleep 0.5
        fi
    fi
    if has_src; then
        echo "NoiselessMic" > "$AUDIO_FILE"
    else
        echo "default" > "$AUDIO_FILE"
    fi
}

release_audio() {
    if [ -f "$MOD_FILE" ]; then
        pactl unload-module "$(cat "$MOD_FILE")" >/dev/null 2>&1
        rm -f "$MOD_FILE"
    fi
    stop_phone_audio
}

stop_phone_audio() {
    local pid
    pid=$(cat "$PHONE_AUDIO_PID_FILE" 2>/dev/null)
    if [[ $pid =~ ^[0-9]+$ ]] \
        && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "python3" ] \
        && tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q 'phone-audio\.py'; then
        kill "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null || true
    fi
    rm -f "$PHONE_AUDIO_PID_FILE" "$PHONE_AUDIO_CONNECTED" "$PHONE_AUDIO_FIFO"
}

setup_phone_audio() {
    stop_phone_audio
    [ -f "$PHONE_AUDIO_HELPER" ] || {
        ui_error "The phone microphone receiver is missing: $PHONE_AUDIO_HELPER"
        return 1
    }
    command -v mkfifo >/dev/null 2>&1 || {
        ui_error "mkfifo is required for phone microphone recording."
        return 1
    }
    rm -f "$PHONE_AUDIO_FIFO" "$PHONE_AUDIO_CONNECTED"
    if ! mkfifo -m 600 "$PHONE_AUDIO_FIFO"; then
        ui_error "Could not create the phone microphone audio pipe."
        return 1
    fi
    : > "$PHONE_AUDIO_LOG"
    python3 "$PHONE_AUDIO_HELPER" \
        --fifo "$PHONE_AUDIO_FIFO" \
        --connected-file "$PHONE_AUDIO_CONNECTED" \
        --port "$PHONE_AUDIO_PORT" >>"$PHONE_AUDIO_LOG" 2>&1 9>&- &
    echo $! > "$PHONE_AUDIO_PID_FILE"
    sleep 0.5
    if ! kill -0 "$(cat "$PHONE_AUDIO_PID_FILE")" 2>/dev/null; then
        local err
        err=$(tail -n 4 "$PHONE_AUDIO_LOG" 2>/dev/null)
        stop_phone_audio
        ui_error "Could not start the phone microphone receiver:"$'\n'"${err:-Check whether TCP port $PHONE_AUDIO_PORT is available.}"
        return 1
    fi
    notify_brief "Phone microphone" \
        "On the phone, open AL-LINK and tap Start phone microphone. Stop it from the notification."
}

wait_for_phone_audio() {
    local attempt
    for attempt in $(seq 1 120); do
        [ -f "$PHONE_AUDIO_CONNECTED" ] && return 0
        if ! kill -0 "$(cat "$PHONE_AUDIO_PID_FILE" 2>/dev/null)" 2>/dev/null; then
            break
        fi
        sleep 0.5
    done
    ui_error "No AL-LINK phone microphone connected. On the paired phone, allow microphone and notification permissions, then tap Start phone microphone in AL-LINK. The phone must reach this PC on TCP $PHONE_AUDIO_PORT."
    return 1
}

start_segment() {
    local n seg W H size audio_src
    n=$(( $(cat "$SEG_FILE" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "$SEG_FILE"
    seg=$(printf '%s/seg_%04d.mkv' "$SEG_DIR" "$n")

    size=$(get_capture_size) || return 1
    W=${size%x*}; H=${size#*x}
    W=$((W - W % 2)); H=$((H - H % 2))

    audio_src=$(cat "$AUDIO_FILE" 2>/dev/null)
    local audio_in=() audio_out=()
    if [ "$audio_src" = "phone" ]; then
        audio_in=(-thread_queue_size 512 -f s16le -ar 16000 -ac 1 -i "$PHONE_AUDIO_FIFO")
        audio_out=(-c:a aac -b:a 128k)
    elif [ -n "$audio_src" ]; then
        audio_in=(-thread_queue_size 512 -f pulse -i "$audio_src")
        audio_out=(-c:a aac -b:a 128k)
    fi

    ffmpeg -y -nostdin -thread_queue_size 512 \
        -f x11grab -framerate 30 -video_size "${W}x${H}" -i "$DISPLAY" \
        "${audio_in[@]}" \
        -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p \
        "${audio_out[@]}" "$seg" >>"$LOG_FILE" 2>&1 9>&- &
    echo $! > "$PID_FILE"

    sleep 1
    if ! recording_live; then
        rm -f "$PID_FILE"
        return 1
    fi
    return 0
}

stop_ffmpeg() {
    local pid i
    pid=$(cat "$PID_FILE" 2>/dev/null)
    if is_ffmpeg "$pid"; then
        kill -INT "$pid" 2>/dev/null
        for i in $(seq 1 50); do is_ffmpeg "$pid" || break; sleep 0.2; done
        if is_ffmpeg "$pid"; then
            kill -TERM "$pid" 2>/dev/null
            for i in $(seq 1 10); do is_ffmpeg "$pid" || break; sleep 0.2; done
        fi
        is_ffmpeg "$pid" && kill -KILL "$pid" 2>/dev/null
    fi
    rm -f "$PID_FILE"
}

cleanup_session() {
    stop_phone_audio
    rm -rf "$SEG_DIR"
    rm -f "$PID_FILE" "$PAUSE_FILE" "$SESSION_FILE" "$SEG_FILE" "$AUDIO_FILE" "$OVERLAY_STATE_FILE"
}

join_segments() {
    local list="$SEG_DIR/list.txt" f count=0
    : > "$list"
    for f in "$SEG_DIR"/seg_*.mkv; do
        [ -s "$f" ] || continue
        printf "file '%s'\n" "$f" >> "$list"
        count=$((count + 1))
    done
    [ "$count" -gt 0 ] || return 1

    rm -f "$FINAL_TEMP"
    ffmpeg -y -nostdin -f concat -safe 0 -i "$list" \
        -c copy -movflags +faststart "$FINAL_TEMP" >>"$LOG_FILE" 2>&1 \
        && [ -s "$FINAL_TEMP" ]
}

# --- Dependency checks ----------------------------------------------------
for cmd in ffmpeg python3; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        ui_error "Missing required command: $cmd"
        exit 1
    fi
done
if ! command -v xrandr >/dev/null 2>&1 && ! command -v xdpyinfo >/dev/null 2>&1; then
    ui_error "Missing xrandr or xdpyinfo (needed to detect screen size)"
    exit 1
fi
if [ ! -f "$UI" ]; then
    ui_error "Missing helper script: $UI"
    exit 1
fi

# --- Actions --------------------------------------------------------------
bind_start_hotkey
case "$ACTION" in
start)
    if [ -f "$SESSION_FILE" ]; then
        if [ -f "$PAUSE_FILE" ] || recording_live; then
            notify_brief "Screen Recorder" "Recording is already running!"
            exit 0
        fi
        cleanup_session   # stale session from a crash
        unbind_hotkeys
    fi

    if [ "${CAMREC_REMOTE_ACTION:-0}" != "1" ]; then
        python3 "$UI" confirm_start || exit 0
    fi

    stop_cam   # clear any leftover camera so we never end up with duplicates
    CAM_DEVICE=""
    CAM_MIRROR=1
    CAM_FACING=pc
    CAM_ROTATE_DEFAULT=0
    PHONE_OK=0
    if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
        case "${CAMREC_REMOTE_SOURCE:-}" in
            phone)
                PHONE_SOURCE=camrec
                PHONE_SERIAL=${CAMREC_REMOTE_DEVICE_ID:-}
                if [[ ! $PHONE_SERIAL =~ ^[0-9a-f]{32}$ ]]; then
                    ui_error "The selected phone camera is no longer connected."
                    release_audio
                    exit 1
                fi
                if start_camrec_phone_cam "$PHONE_SERIAL"; then
                    PHONE_OK=1
                else
                    err=$(tail -n 8 "$CAMREC_LOG" 2>/dev/null)
                    ui_error "Phone camera failed to start:"$'\n'"${err:-Check the phone connection and camera permission.}"$'\n\n'"Log: $CAMREC_LOG"
                    release_audio
                    exit 1
                fi
                ;;
            pc)
                if [ -e /dev/video0 ]; then
                    CAM_DEVICE="/dev/video0"
                    free_camera "$CAM_DEVICE"
                else
                    ui_error "No PC camera is available at /dev/video0."
                    release_audio
                    exit 1
                fi
                ;;
            none)
                ;;
            *)
                ui_error "The phone sent an invalid camera source."
                release_audio
                exit 1
                ;;
        esac
    elif select_phone_camera; then
        if [ "$PHONE_SOURCE" = "net" ]; then
            if start_net_cam "$NET_URL"; then
                PHONE_OK=1
            else
                err=$(grep -vE '^(ffmpeg version|  (built|configuration|lib))' "$NETCAM_LOG" 2>/dev/null | tail -n 6)
                ui_error "Network camera failed to start:"$'\n'"$err"$'\n\n'"Check that the address opens in a browser on this PC and the phone app is running."$'\n'"Log: $NETCAM_LOG"
            fi
        elif [ "$PHONE_SOURCE" = "camrec" ] && start_camrec_phone_cam "$PHONE_SERIAL"; then
            PHONE_OK=1
        elif [ "$PHONE_SOURCE" = "camrec" ]; then
            err=$(tail -n 8 "$CAMREC_LOG" 2>/dev/null)
            ui_error "CAM_REC phone camera failed to start:"$'\n'"${err:-No camera frames arrived. Check that the phone is connected in standby, camera permission is granted, and camera requests are enabled.}"$'\n\n'"Log: $CAMREC_LOG"
        elif start_phone_cam; then
            PHONE_OK=1
        else
            err=$(grep -vE '^(INFO|WARN): (OpenGL|Renderer|Trilinear)' "$SCRCPY_LOG" 2>/dev/null | tail -n 6)
            hint=""
            grep -qi "number of open cameras" "$SCRCPY_LOG" 2>/dev/null && \
                hint=$'\n\n'"The phone camera is still busy: close camera apps on the phone, or restart the phone."
            ui_error "Phone camera failed to start:"$'\n'"$err$hint"$'\n\n'"Log: $SCRCPY_LOG"
        fi
    fi
    if [ "$PHONE_OK" = "1" ]; then
        CAM_DEVICE="$PHONE_CAM_DEV"
        if [ "$PHONE_SOURCE" = "net" ]; then
            CAM_FACING=net
            CAM_MIRROR=0
        elif [ "$PHONE_SOURCE" = "camrec" ]; then
            CAM_FACING=camrec
            CAM_MIRROR=0
            printf '%s\n' "$PHONE_SERIAL" > "$CAMREC_ID_FILE"
        else
            CAM_FACING="$PHONE_FACING"
            [ "$PHONE_FACING" != "front" ] && CAM_MIRROR=0   # only mirror the front camera
            CAM_ROTATE_DEFAULT=$(phone_default_rotation "$PHONE_SERIAL" "$PHONE_CAM_ID")
            echo "camera sensor rotation (90-degree steps): $CAM_ROTATE_DEFAULT" >> "$SCRCPY_LOG"
            printf '%s\n' "${CAM_ROWS[@]}" > "$CAM_ROWS_FILE"
            echo "$PHONE_SERIAL|$PHONE_CAM_ID" > "$CAM_CUR_FILE"
        fi
    elif [ "${CAMREC_REMOTE_ACTION:-0}" != "1" ] && [ -e /dev/video0 ]; then
        CAM_DEVICE="/dev/video0"
        free_camera "$CAM_DEVICE"    # take the PC camera over from other programs
        notify_brief "Using the PC camera" "Phone camera was not connected"
    fi

    if ! choose_audio_source; then
        stop_cam
        exit 0
    fi
    if [ "$AUDIO_SOURCE" = "phone" ]; then
        printf '%s\n' phone > "$AUDIO_FILE"
        if ! setup_phone_audio; then
            stop_cam
            release_audio
            exit 1
        fi
    else
        setup_audio
    fi

    if [ -n "$CAM_DEVICE" ] && [ -f "$CAM" ]; then
        case "${CAMREC_REMOTE_LAYOUT:-}" in
            circle|fullscreen) LAYOUT=$CAMREC_REMOTE_LAYOUT ;;
            *) LAYOUT=$(choose_layout) ;;
        esac
        if ! launch_overlay "$LAYOUT"; then
            err=$(tail -n 8 "$CAM_LOG" 2>/dev/null)
            ui_error "Camera preview could not start:"$'\n'"${err:-The preview process exited during startup.}"$'\n\n'"Recording will continue without the camera overlay."
        fi
    fi

    if [ "$AUDIO_SOURCE" = "phone" ] && ! wait_for_phone_audio; then
        stop_cam
        release_audio
        cleanup_session
        exit 1
    fi

    python3 "$UI" countdown || true

    HINT="Ctrl+Shift+P: Pause  |  Ctrl+Shift+S: Stop  |  Ctrl+Shift+O: Rotate  |  Ctrl+Shift+F: Circle/Fullscreen"
    [ -s "$CAM_ROWS_FILE" ] && [ "$(wc -l < "$CAM_ROWS_FILE")" -gt 1 ] && HINT+="  |  Ctrl+Shift+X: Switch camera"
    notify_brief "🔴 Recording Started" "$HINT"
    sleep "$NOTIFY_DELAY"

    rm -rf "$SEG_DIR"; mkdir -p "$SEG_DIR"
    rm -f "$PAUSE_FILE" "$SEG_FILE"
    : > "$LOG_FILE"

    if ! start_segment; then
        stop_cam
        release_audio
        err=$(tail -n 3 "$LOG_FILE" 2>/dev/null)
        cleanup_session
        ui_error "FFmpeg failed to start:"$'\n'"$err"
        exit 1
    fi
    touch "$SESSION_FILE"
    bind_hotkeys
    ;;

pause)
    if [ ! -f "$SESSION_FILE" ]; then
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Screen Recorder" "No active recording to pause or resume"
            exit 0
        fi
        passthrough ctrl+shift+p
        exit 0
    fi
    if [ -f "$PAUSE_FILE" ]; then
        notify_brief "▶️ Recording Resumed" "Capture is active again"
        sleep "$NOTIFY_DELAY"
        if start_segment; then
            rm -f "$PAUSE_FILE"
        else
            ui_error "Could not resume recording:"$'\n'"$(tail -n 3 "$LOG_FILE" 2>/dev/null)"
            exit 1
        fi
    else
        if ! recording_live; then
            notify_brief "Screen Recorder" "Recorder is not running"
            exit 0
        fi
        stop_ffmpeg
        touch "$PAUSE_FILE"
        notify_brief "⏸️ Recording Paused" "Press Ctrl+Shift+P to resume"
    fi
    ;;

stop)
    if [ ! -f "$SESSION_FILE" ]; then
        stop_cam   # also turns off a stray camera when nothing is recording
        release_audio
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Screen Recorder" "No active recording to stop"
            exit 0
        fi
        passthrough ctrl+shift+s     # normal Save As (etc.) in the program you were using
        exit 0
    fi

    unbind_hotkeys    # recording is ending: the keys belong to your programs again
    stop_ffmpeg
    stop_cam
    release_audio
    rm -f "$PAUSE_FILE" "$SESSION_FILE"

    if ! join_segments; then
        err=$(tail -n 3 "$LOG_FILE" 2>/dev/null)
        cleanup_session
        rm -f "$FINAL_TEMP"
        ui_error "Recording file is empty or corrupted."$'\n'"$err"
        exit 1
    fi
    rm -rf "$SEG_DIR"
    rm -f "$PID_FILE" "$SEG_FILE" "$AUDIO_FILE"

    REMOTE_STOP_MODE=${CAMREC_REMOTE_STOP_MODE:-}
    if [ "$REMOTE_STOP_MODE" = "discard" ]; then
        rm -f "$FINAL_TEMP"
        notify_brief "Recording Discarded" "Temporary video deleted"
    elif [ "$REMOTE_STOP_MODE" = "save" ] || python3 "$UI" confirm_save; then
        SAVE_PATH=$(python3 "$UI" save_dialog)
        if [ -n "$SAVE_PATH" ]; then
            SAVE_PATH="${SAVE_PATH/#\~/$HOME}"
            case "${SAVE_PATH,,}" in
                *.mp4) ;;
                *) SAVE_PATH="${SAVE_PATH}.mp4" ;;
            esac
            if err=$(mv -f -- "$FINAL_TEMP" "$SAVE_PATH" 2>&1); then
                notify_brief "✅ Recording Saved" "Saved to $SAVE_PATH"
            else
                # Never lose the recording because of a bad path/permissions.
                FALLBACK="$OUT_DIR/recording_$(date +%Y%m%d_%H%M%S).mp4"
                if mv -f -- "$FINAL_TEMP" "$FALLBACK" 2>/dev/null; then
                    ui_error "Could not save to:"$'\n'"$SAVE_PATH"$'\n'"($err)"$'\n'"Saved instead to:"$'\n'"$FALLBACK"
                else
                    ui_error "Could not save the recording:"$'\n'"$err"
                fi
            fi
        else
            rm -f "$FINAL_TEMP"
            notify_brief "🗑️ Recording Discarded" "Save canceled"
        fi
    else
        rm -f "$FINAL_TEMP"
        notify_brief "🗑️ Recording Discarded" "Temporary video deleted"
    fi
    ;;

rotate)
    if [ ! -f "$SESSION_FILE" ]; then
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Rotate camera" "No active recording"
            exit 0
        fi
        passthrough ctrl+shift+o
        exit 0
    fi
    pid=$(cat "$CAM_PID_FILE" 2>/dev/null)
    if is_cam "$pid"; then
        kill -USR1 "$pid" 2>/dev/null     # circle-cam.py turns the picture 90 degrees and remembers it
    else
        notify_brief "Rotate camera" "No camera window is running"
    fi
    ;;

switch)
    if [ ! -f "$SESSION_FILE" ]; then
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Switch camera" "No active recording"
            exit 0
        fi
        passthrough ctrl+shift+x
        exit 0
    fi
    if [ -s "$CAMREC_ID_FILE" ]; then
        if python3 "$PHONE_CAMERA_BRIDGE" --switch "$(cat "$CAMREC_ID_FILE")" >/dev/null 2>&1; then
            notify_brief "Switch camera" "Switched CAM_REC phone camera"
        else
            ui_error "Could not switch the CAM_REC phone camera. Check that the phone is still connected and streaming."
        fi
        exit 0
    fi
    if [ ! -s "$CAM_ROWS_FILE" ] || [ ! -s "$CAM_CUR_FILE" ]; then
        notify_brief "Switch camera" "Only works with a phone connected through adb"
        exit 0
    fi
    mapfile -t CAM_ROWS < "$CAM_ROWS_FILE"
    IFS='|' read -r PHONE_SERIAL cur_id < "$CAM_CUR_FILE"
    if [ "${#CAM_ROWS[@]}" -lt 2 ]; then
        notify_brief "Switch camera" "This device has only one camera"
        exit 0
    fi

    old_row=""
    for row in "${CAM_ROWS[@]}"; do
        IFS='|' read -r rid _ <<<"$row"
        [ "$rid" = "$cur_id" ] && old_row=$row
    done
    new_row=$(next_camera_row "$cur_id")
    IFS='|' read -r new_id new_facing _ new_sizes <<<"$new_row"
    IFS='|' read -r old_id old_facing _ old_sizes <<<"$old_row"

    stop_overlay      # the recording keeps running; only the camera window closes
    if switch_phone_camera_to "$new_id" "$new_facing" "$new_sizes"; then
        echo "$PHONE_SERIAL|$new_id" > "$CAM_CUR_FILE"
    elif [ -n "$old_id" ] && switch_phone_camera_to "$old_id" "$old_facing" "$old_sizes"; then
        notify_brief "Switch camera" "Could not open the $new_facing camera, staying on the $old_facing one"
    else
        err=$(grep -vE '^(INFO|WARN): (OpenGL|Renderer|Trilinear)' "$SCRCPY_LOG" 2>/dev/null | tail -n 5)
        ui_error "Could not switch camera:"$'\n'"$err"$'\n\n'"Log: $SCRCPY_LOG"
        exit 1
    fi

    CAM_DEVICE="$PHONE_CAM_DEV"
    CAM_FACING="$PHONE_FACING"
    CAM_MIRROR=1
    [ "$PHONE_FACING" != "front" ] && CAM_MIRROR=0
    CAM_ROTATE_DEFAULT=$(phone_default_rotation "$PHONE_SERIAL" "$PHONE_CAM_ID")
    case "$CAM_LAYOUT" in
        circle|fullscreen) LAYOUT=$CAM_LAYOUT ;;
        *) LAYOUT=$(cat "$LAYOUT_FILE" 2>/dev/null); [ "$LAYOUT" = "fullscreen" ] || LAYOUT=circle ;;
    esac
    launch_overlay "$LAYOUT"
    ;;

layout)
    if [ ! -f "$SESSION_FILE" ]; then
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Camera layout" "No active recording"
            exit 0
        fi
        passthrough ctrl+shift+f
        exit 0
    fi
    pid=$(cat "$CAM_PID_FILE" 2>/dev/null)
    if ! is_cam "$pid"; then
        if [ ! -s "$OVERLAY_STATE_FILE" ]; then
            notify_brief "Camera layout" "No camera window or saved layout is available"
            exit 0
        fi
        IFS='|' read -r CAM_DEVICE CAM_MIRROR CAM_FACING CAM_ROTATE_DEFAULT LAYOUT < "$OVERLAY_STATE_FILE"
        if launch_overlay "$LAYOUT"; then
            notify_brief "Camera layout" "Camera preview restored in $LAYOUT layout"
        else
            err=$(tail -n 8 "$CAM_LOG" 2>/dev/null)
            ui_error "Camera preview could not be restored:"$'\n'"${err:-The preview process exited during startup.}"
            exit 1
        fi
        exit 0
    fi
    if [ ! -s "$OVERLAY_STATE_FILE" ]; then
        notify_brief "Camera layout" "Camera layout state is unavailable"
        exit 1
    fi
    IFS='|' read -r CAM_DEVICE CAM_MIRROR CAM_FACING CAM_ROTATE_DEFAULT current_layout < "$OVERLAY_STATE_FILE"
    case "$current_layout" in
        circle) LAYOUT=fullscreen ;;
        fullscreen) LAYOUT=circle ;;
        *)
            notify_brief "Camera layout" "Unknown current layout: $current_layout"
            exit 1
            ;;
    esac
    stop_overlay
    if launch_overlay "$LAYOUT"; then
        notify_brief "Camera layout" "Switched to $LAYOUT"
    else
        ui_error "Could not switch camera layout"
        exit 1
    fi
    ;;

update)
    notify_update_result() {
        notify-send -t 5000 "$1" "$2" >/dev/null 2>&1 || true
    }

    if ! command -v git >/dev/null 2>&1; then
        echo "Cannot update: git is not installed." >&2
        notify_update_result "ADB CAM update" "Update unavailable: git is not installed."
        exit 1
    fi

    remote_url="https://github.com/al-nar/ADB_CAM.git"
    temp_dir=$(mktemp -d "${TMPDIR:-/tmp}/adb-cam-update.XXXXXX") || exit 1
    trap 'rm -rf "$temp_dir"' EXIT

    if ! git clone --quiet --depth 1 --branch main "$remote_url" "$temp_dir/repo"; then
        echo "Could not fetch updates from GitHub." >&2
        notify_update_result "ADB CAM update" "Could not fetch updates from GitHub."
        exit 1
    fi

    changed=0
    managed_files=(
        record-toggle.sh record-toggleclear.sh
        rec-bar.py rec-controls.py rec-panel.py rec-ui.py rec-dialog.py
        circle-cam.py phone-camera-bridge.py phone-audio.py phone-mirror.py mirror-viewer.py direct-mirror.apk adb-cam.sh uninstall.sh
    )
    for relative in "${managed_files[@]}"; do
        if [ ! -f "$SCRIPT_DIR/$relative" ] || ! cmp -s "$temp_dir/repo/$relative" "$SCRIPT_DIR/$relative"; then
            changed=1
            break
        fi
    done

    if [ "$changed" -eq 0 ]; then
        echo "adb cam is up to date"
        notify_update_result "ADB CAM update" "adb cam is up to date"
        exit 0
    fi

    if bash "$temp_dir/repo/install.sh"; then
        echo "adb cam updated successfully"
        notify_update_result "ADB CAM update" "adb cam updated successfully"
    else
        echo "adb cam update failed" >&2
        notify_update_result "ADB CAM update" "adb cam update failed"
        exit 1
    fi
    ;;

zoom)
    case "$ARG" in
        in)    KEYNAME=ctrl+shift+Up ;;
        out)   KEYNAME=ctrl+shift+Down ;;
        reset) KEYNAME=ctrl+shift+Up ;;
        *)     ARG=in; KEYNAME=ctrl+shift+Up ;;
    esac
    if [ ! -f "$SESSION_FILE" ]; then
        if [ "${CAMREC_REMOTE_ACTION:-0}" = "1" ]; then
            notify_brief "Camera zoom" "No active recording"
            exit 0
        fi
        passthrough "$KEYNAME"
        exit 0
    fi
    pid=$(cat "$CAM_PID_FILE" 2>/dev/null)
    if is_cam "$pid"; then
        echo "$ARG" >> "$CAM_CMD_FILE"
        kill -USR2 "$pid" 2>/dev/null     # circle-cam.py reads the command and zooms
    else
        notify_brief "Zoom" "No camera window is running"
    fi
    ;;

*)
    echo "Usage: $0 {start|pause|stop|rotate|switch|layout|update|zoom in|zoom out|zoom reset}" >&2
    exit 2
    ;;
esac
