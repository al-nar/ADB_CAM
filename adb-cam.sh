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
Description=AL-LINK Android phone mirror and remote receiver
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
Name=AL-LINK Phone Receiver
Comment=Start the saved AL-LINK phone connection at desktop login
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

manage_login_service() {
    local operation=${2:-status}
    if [[ "$1" == "cam" ]]; then
        operation=${3:-status}
    fi

    if ! command -v systemctl >/dev/null 2>&1; then
        echo "system services are not available on this system." >&2
        return 1
    fi
    if [[ "$EUID" -ne 0 ]]; then
        echo "Run 'sudo adb-cam login-service $operation' to manage the startup-login service." >&2
        return 1
    fi

    case "$operation" in
        install)
            local user=${SUDO_USER:-}
            if [[ -z "$user" || "$user" == "root" ]] || ! id "$user" >/dev/null 2>&1; then
                echo "Run this command with sudo from the desktop user's account." >&2
                return 1
            fi
            if ! command -v lightdm >/dev/null 2>&1; then
                echo "The startup-login service currently requires LightDM." >&2
                return 1
            fi
            local uid home remote_dir service_source install_dir config_dir
            uid=$(id -u "$user")
            home=$(getent passwd "$user" | cut -d: -f6)
            if [[ -z "$home" || ! -d "$home" ]]; then
                echo "Could not locate the desktop user's home folder." >&2
                return 1
            fi
            remote_dir="$home/.config/cam-rec-mirror/remote"
            for file in server.crt server.key pc-remote.pin pc-remote.alias; do
                if [[ ! -f "$remote_dir/$file" || -L "$remote_dir/$file" ]] \
                        || [[ "$(stat -c %u "$remote_dir/$file")" != "$uid" ]]; then
                    echo "Missing or untrusted pairing file: $remote_dir/$file" >&2
                    echo "Start AL-LINK once from the desktop, then retry." >&2
                    return 1
                fi
            done
            service_source="$SCRIPT_DIR/pc_login_service.py"
            if [[ ! -f "$service_source" ]]; then
                echo "The AL-LINK startup-login service program is missing." >&2
                return 1
            fi
            install_dir=/usr/local/libexec
            config_dir=/etc/cam-rec-mirror/login
            install -d -o root -g root -m 755 "$install_dir"
            install -o root -g root -m 755 "$service_source" \
                "$install_dir/al-link-login-service.py"
            install -d -o root -g root -m 700 "$config_dir"
            install -o root -g root -m 644 "$remote_dir/server.crt" "$config_dir/server.crt"
            install -o root -g root -m 600 "$remote_dir/server.key" "$config_dir/server.key"
            install -o root -g root -m 600 "$remote_dir/pc-remote.pin" \
                "$config_dir/pc-remote.pin"
            install -o root -g root -m 600 "$remote_dir/pc-remote.alias" \
                "$config_dir/pc-remote.alias"
            cat > /etc/systemd/system/al-link-login.service <<'EOF'
[Unit]
Description=AL-LINK LightDM startup login
After=network.target lightdm.service
Wants=lightdm.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 /usr/local/libexec/al-link-login-service.py --config-dir /etc/cam-rec-mirror/login
Environment=PYTHONUNBUFFERED=1
Environment=DISPLAY=:0
Environment=XAUTHORITY=/var/run/lightdm/root/:0
Restart=on-failure
RestartSec=3
RuntimeDirectory=al-link-login
RuntimeDirectoryMode=0700
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX

[Install]
WantedBy=multi-user.target
EOF
            chmod 644 /etc/systemd/system/al-link-login.service
            systemctl daemon-reload
            systemctl enable --now al-link-login.service
            printf 'AL-LINK startup login installed and started.\n'
            printf 'It accepts login requests only at the LightDM greeter, over pinned TLS.\n'
            printf 'Allow TCP port 28749 from the phone network in the PC firewall.\n'
            printf 'Status: sudo adb-cam login-service status\n'
            ;;
        start)
            systemctl start al-link-login.service
            ;;
        restart)
            systemctl restart al-link-login.service
            ;;
        stop)
            systemctl stop al-link-login.service
            ;;
        status)
            systemctl status --no-pager al-link-login.service
            ;;
        logs)
            journalctl -u al-link-login.service -n 60 --no-pager
            ;;
        uninstall)
            systemctl disable --now al-link-login.service 2>/dev/null || true
            rm -f /etc/systemd/system/al-link-login.service
            rm -f /usr/local/libexec/al-link-login-service.py
            rm -f /etc/cam-rec-mirror/login/server.crt
            rm -f /etc/cam-rec-mirror/login/server.key
            rm -f /etc/cam-rec-mirror/login/pc-remote.pin
            rm -f /etc/cam-rec-mirror/login/pc-remote.alias
            rmdir /etc/cam-rec-mirror/login 2>/dev/null || true
            rmdir /etc/cam-rec-mirror 2>/dev/null || true
            systemctl daemon-reload
            printf 'AL-LINK startup-login service removed.\n'
            ;;
        *)
            echo "Usage: sudo adb-cam login-service {install|start|stop|restart|status|logs|uninstall}" >&2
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
    login-service)
        manage_login_service "$@"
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
            echo "AL-LINK phone file manager is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/phone-file-manager.py"
        ;;
    install)
        if [[ ! -f "$SCRIPT_DIR/phone-install.py" ]]; then
            echo "AL-LINK APK install command is not installed." >&2
            exit 1
        fi
        exec python3 "$SCRIPT_DIR/phone-install.py" "${2:-}"
        ;;
    credentials)
        if [[ ! -f "$SCRIPT_DIR/pc-credentials.py" ]]; then
            echo "AL-LINK credential recovery tool is not installed." >&2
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
        echo "Usage: cam install APK | cam credentials | adb-cam {update|mirror [--port PORT]|service ACTION|login-service ACTION|files|devices|connect IP:PORT}" >&2
        exit 2
        ;;
esac
