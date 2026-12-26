#!/usr/bin/env python3
import json
import os
import pathlib
import socket
import sys


def control_socket_path():
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    default_dir = runtime_dir or f"/tmp/camrec-{os.getuid()}"
    return os.environ.get(
        "CAMREC_CAMERA_CONTROL_SOCKET",
        str(pathlib.Path(default_dir) / "camrec-camera.sock"),
    )


def request_receiver(request):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(1800)
            connection.connect(control_socket_path())
            connection.sendall(
                json.dumps(request, separators=(",", ":")).encode("utf-8") + b"\n"
            )
            response = bytearray()
            while len(response) <= 65536:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                response.extend(chunk)
                if b"\n" in chunk:
                    break
    except FileNotFoundError as error:
        raise RuntimeError(
            "The CAM_REC receiver is not running. Start it with 'cam service start'."
        ) from error
    except (OSError, TimeoutError) as error:
        raise RuntimeError(f"Could not contact the CAM_REC receiver: {error}") from error
    if not response or len(response) > 65536 or b"\n" not in response:
        raise RuntimeError("The CAM_REC receiver returned an incomplete response.")
    try:
        return json.loads(response.split(b"\n", 1)[0].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("The CAM_REC receiver returned an invalid response.") from error


def choose_device(devices):
    if not devices:
        raise RuntimeError(
            "No CAM_REC phone is connected. Connect the phone in CAM_REC and try again."
        )
    if len(devices) == 1:
        return devices[0]
    print("Choose a connected CAM_REC phone:")
    for index, device in enumerate(devices, start=1):
        model = device.get("model") or "Android phone"
        host = device.get("host") or "unknown address"
        print(f"  {index}. {model} ({host})")
    try:
        selection = input("Phone number: ").strip()
        index = int(selection) - 1
    except (EOFError, ValueError) as error:
        raise RuntimeError("Enter the number of the phone to receive the APK.") from error
    if index < 0 or index >= len(devices):
        raise RuntimeError("That phone number is not in the list.")
    return devices[index]


def main(argv):
    if len(argv) != 2:
        print("Usage: alink install app.apk", file=sys.stderr)
        return 2
    apk_path = pathlib.Path(argv[1]).expanduser()
    if apk_path.suffix.lower() != ".apk":
        print("Select a file with the .apk extension.", file=sys.stderr)
        return 2
    try:
        apk_path = apk_path.resolve(strict=True)
        if not apk_path.is_file():
            raise RuntimeError("Select a regular local APK file.")
        if apk_path.stat().st_size <= 0 or apk_path.stat().st_size > 250 * 1024 * 1024:
            raise RuntimeError("APK must be between 1 byte and 250 MiB.")
        result = request_receiver({"action": "list"})
        if result.get("ok") is False:
            raise RuntimeError(result.get("error", "Could not list connected phones."))
        device = choose_device(result.get("devices", []))
        print(f"Sending {apk_path.name} to {device.get('model') or 'Android phone'}…")
        result = request_receiver({
            "action": "install-apk",
            "id": device["id"],
            "path": str(apk_path),
        })
        if result.get("ok") is not True:
            raise RuntimeError(result.get("error", "The phone did not accept the APK."))
    except (OSError, KeyError, RuntimeError) as error:
        print(error, file=sys.stderr)
        return 1
    print(
        f"{apk_path.name} was sent. On the phone, tap the CAM_REC install "
        "notification (or open Android Device Tools and choose “Review APK sent "
        "from computer”), then review and confirm Android’s installer prompt."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
