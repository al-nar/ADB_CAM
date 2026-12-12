#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd)

ACTION=${1:-}
if [[ "$ACTION" == "cam" ]]; then
    ACTION=${2:-}
fi

notify_update() {
    local title=$1 message=$2
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -t 5000 "$title" "$message" >/dev/null 2>&1 || true
    fi
}

manage_mirror_service() {
    local operation=${2:-status}
    local config_dir="${XDG_CONFIG_HOME:-$HOME/.config}"
    local unit_dir="$config_dir/systemd/user"
    local autostart_dir="$config_dir/autostart"
    local unit_path="$unit_dir/cam-rec-mirror.service"
    local autostart_path="$autostart_dir/cam-rec-mirror.desktop"
    if [[ "$1" == "cam" ]]; then
        operation=${3:-status}
    fi

    if ! command -v systemctl >/dev/null 2>&1; then
        echo "systemd user services are not available on this system." >&2
        return 1
    fi

    case "$operation" in
        install)
            if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
                echo "Run this command from the PC desktop session to install autostart." >&2
                return 1
            fi
            install -d -m 700 "$unit_dir" "$autostart_dir"
            cat > "$unit_path" <<EOF
[Unit]
Description=CAM_REC Android phone mirror and remote receiver
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 "$SCRIPT_DIR/phone-mirror.py"
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=5
KillSignal=SIGINT
TimeoutStopSec=20
EOF
            cat > "$autostart_path" <<EOF
[Desktop Entry]
Type=Application
Name=CAM_REC Phone Receiver
Comment=Start the saved CAM_REC phone connection at desktop login
Exec="$SCRIPT_DIR/adb-cam.sh" service start
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
            chmod 600 "$unit_path"
            chmod 644 "$autostart_path"
            systemctl --user daemon-reload
            systemctl --user import-environment \
                DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS
            systemctl --user restart cam-rec-mirror.service
            printf 'Receiver service installed and started.\n'
            printf 'It will start again at desktop login after reboot; closing this terminal is safe.\n'
            printf 'Status: adb-cam service status\nLogs:   adb-cam service logs\n'
            ;;
        start)
            systemctl --user import-environment \
                DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS
            systemctl --user start cam-rec-mirror.service
            ;;
        restart)
            systemctl --user import-environment \
                DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS
            systemctl --user restart cam-rec-mirror.service
            printf 'Receiver restarted. The paired phone should reconnect automatically; its saved PIN is unchanged.\n'
            ;;
        stop)
            systemctl --user stop cam-rec-mirror.service
            ;;
        status)
            systemctl --user status --no-pager cam-rec-mirror.service
            ;;
        logs)
            journalctl --user -u cam-rec-mirror.service -n 60 --no-pager
            ;;
        uninstall)
            if systemctl --user is-active --quiet cam-rec-mirror.service; then
                systemctl --user stop cam-rec-mirror.service
            fi
            rm -f "$autostart_path" "$unit_path"
            systemctl --user daemon-reload
            printf 'Receiver service removed. The saved pairing PIN was kept.\n'
            ;;
        *)
            echo "Usage: adb-cam service {install|start|stop|restart|status|logs|uninstall}" >&2
            return 2
            ;;
    esac
}

case "$ACTION" in
    update)
        set +e
        "$SCRIPT_DIR/record-toggle.sh" update
        status=$?
        set -e
        if [[ "$status" -ne 0 ]]; then
            notify_update "ADB CAM update" "The update is unavailable or failed. Reinstall the old folder with bash install.sh, then run adb-cam update."
        fi
        exit "$status"
        ;;
    mirror)
        exec "$SCRIPT_DIR/phone-mirror.py" "${@:2}"
        ;;
    service)
        manage_mirror_service "$@"
        ;;
    devices)
        if ! command -v adb >/dev/null 2>&1; then
            echo "adb is not installed." >&2
            exit 1
        fi
        adb devices -l
        ;;
    files)
        if [[ ! -f "$SCRIPT_DIR/phone-file-manager.py" ]]; then
            echo "CAM_REC phone file manager is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/phone-file-manager.py"
        ;;
    install)
        if [[ ! -f "$SCRIPT_DIR/phone-install.py" ]]; then
            echo "CAM_REC APK install command is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/phone-install.py" "${2:-}"
        ;;
    credentials)
        if [[ ! -f "$SCRIPT_DIR/pc-credentials.py" ]]; then
            echo "CAM_REC credential recovery tool is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/pc-credentials.py"
        ;;
    connect)
        if [[ -z "${2:-}" || "$2" != *:* ]]; then
            echo "Usage: adb-cam connect IP:PORT" >&2
            exit 2
        fi
        if ! command -v adb >/dev/null 2>&1; then
            echo "adb is not installed." >&2
            exit 1
        fi
        adb connect "$2"
        install -d "${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle"
        printf '%s\n' "$2" > "${XDG_CONFIG_HOME:-$HOME/.config}/record-toggle/phone_addr"
        adb devices -l
        ;;
    *)
        echo "Usage: cam install APK | cam credentials | adb-cam {update|mirror [--port PORT]|service ACTION|files|devices|connect IP:PORT}" >&2
        exit 2
        ;;
esac
