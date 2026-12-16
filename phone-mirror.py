#!/usr/bin/env python3
import argparse
import base64
import binascii
import http.server
import ipaddress
import json
import mimetypes
import os
import pathlib
import queue
import secrets
import socket
import socketserver
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile


DEFAULT_PORT = 28743
APK_PORT = 28744
PRESENCE_PORT = 28745
FILE_TRANSFER_PORT = 28747
PC_REMOTE_PORT = 28748
TAILSCALE_NETWORK = ipaddress.ip_network("100.64.0.0/10")
APP_NAME = "AL-LINK phone mirror"
APK_NAME = "direct-mirror.apk"
CAMERA_CONTROL_SOCKET = os.environ.get(
    "CAMREC_CAMERA_CONTROL_SOCKET",
    str(pathlib.Path(
        os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/camrec-{os.getuid()}"
    ) / "camrec-camera.sock"),
)
PRESENCE_LOCK = threading.Lock()
PAIR_AUTH_LOCK = threading.Lock()
PAIR_AUTH_FAILURES = {}
PRESENCE_DEVICES = {}
PENDING_CAMERA_REQUESTS = {}
PENDING_FILE_REQUESTS = {}
PENDING_FILE_TRANSFERS = {}
RECORDER_ACTIONS = {
    "pause": ("pause",),
    "rotate": ("rotate",),
    "switch": ("switch",),
    "layout": ("layout",),
    "zoom_in": ("zoom", "in"),
    "zoom_out": ("zoom", "out"),
    "zoom_reset": ("zoom", "reset"),
}
RECORDER_START_OPTIONS = {
    "start_phone_circle": ("phone", "circle"),
    "start_phone_fullscreen": ("phone", "fullscreen"),
    "start_pc_circle": ("pc", "circle"),
    "start_pc_fullscreen": ("pc", "fullscreen"),
    "start_none": ("none", ""),
}
RECORDER_STOP_OPTIONS = {
    "stop_save": "save",
    "stop_discard": "discard",
}


def pair_attempt_allowed(address):
    with PAIR_AUTH_LOCK:
        failures, locked_until = PAIR_AUTH_FAILURES.get(address, (0, 0.0))
        return time.monotonic() >= locked_until


def record_pair_failure(address):
    now = time.monotonic()
    with PAIR_AUTH_LOCK:
        failures, locked_until = PAIR_AUTH_FAILURES.get(address, (0, 0.0))
        failures += 1
        PAIR_AUTH_FAILURES[address] = (
            0 if failures >= 5 else failures,
            now + 300 if failures >= 5 else locked_until,
        )


def clear_pair_failures(address):
    with PAIR_AUTH_LOCK:
        PAIR_AUTH_FAILURES.pop(address, None)


def open_mirror_window(connection, reconnect_acceptor=None):
    from mirror_viewer import show_mirror

    show_mirror(connection, reconnect_acceptor)


def pair_connection(connection, address, pin):
    if not pair_attempt_allowed(address[0]):
        return False
    try:
        connection.settimeout(8)
        handshake = b""
        while not handshake.endswith(b"\n") and len(handshake) <= 64:
            data = connection.recv(1)
            if not data:
                break
            handshake += data
        expected = f"CAMREC/1 {pin}\n".encode("ascii")
        if not secrets.compare_digest(handshake, expected):
            record_pair_failure(address[0])
            response = b"ERR PIN\n" if handshake.startswith(b"CAMREC/1 ") else b"ERR PROTOCOL\n"
            connection.sendall(response)
            print(f"Rejected an unpaired connection from {address[0]}.")
            return False
        clear_pair_failures(address[0])
        connection.sendall(b"OK\n")
        connection.settimeout(None)
        return True
    except OSError as error:
        print(f"Could not complete pairing with {address[0]}: {error}", file=sys.stderr)
        return False


def accept_reconnection(server, pin, should_stop):
    while not should_stop():
        try:
            connection, address = server.accept()
        except socket.timeout:
            continue
        except OSError:
            if should_stop():
                return None
            raise
        if pair_connection(connection, address, pin):
            print(f"Phone reconnected from {address[0]}; reusing mirror window.", flush=True)
            return connection
        connection.close()
    return None


def local_ipv4_addresses():
    addresses = set()
    try:
        result = subprocess.run(
            ["ip", "-o", "-4", "addr", "show"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        for line in result.stdout.splitlines():
            fields = line.split()
            if "inet" in fields:
                address = fields[fields.index("inet") + 1].split("/", 1)[0]
                if not ipaddress.ip_address(address).is_loopback:
                    addresses.add(address)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    if not addresses:
        try:
            for result in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = result[4][0]
                if not ipaddress.ip_address(address).is_loopback:
                    addresses.add(address)
        except (OSError, ValueError):
            pass
    return sorted(addresses)


def receive_mirror(connection, player):
    try:
        connection.settimeout(None)
        with connection, player.stdin:
            while True:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                player.stdin.write(chunk)
                player.stdin.flush()
    finally:
        if player.poll() is None:
            player.terminate()
        player.wait()


def start_apk_server(apk_path):
    if not apk_path.is_file():
        return None

    class ApkHandler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(apk_path.parent), **kwargs)

        def do_GET(self):
            if self.path not in ("/", f"/{APK_NAME}"):
                self.send_error(404)
                return
            self.path = f"/{APK_NAME}"
            super().do_GET()

        def log_message(self, _format, *_args):
            pass

    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", APK_PORT), ApkHandler)
    except OSError as error:
        print(f"Could not start APK download server: {error}", file=sys.stderr)
        return None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def handle_presence_connection(connection, address, pin):
    authenticated = False
    device_id = None
    writer_lock = threading.Lock()
    try:
        connection.settimeout(10)
        if not pair_attempt_allowed(address[0]):
            connection.sendall(b"ERR LOCKED\n")
            return
        handshake = bytearray()
        while not handshake.endswith(b"\n") and len(handshake) <= 256:
            data = connection.recv(1)
            if not data:
                return
            handshake.extend(data)
        parts = bytes(handshake[:-1]).split(b" ", 2)
        if (
            len(handshake) > 256
            or len(parts) != 3
            or parts[0] != b"CAMREC-PRESENCE/1"
            or not secrets.compare_digest(parts[1], pin.encode("ascii"))
        ):
            record_pair_failure(address[0])
            connection.sendall(b"ERR PAIRING\n")
            return
        clear_pair_failures(address[0])
        model = base64.b64decode(parts[2], validate=True).decode("utf-8").strip()
        if not model or any(ord(char) < 32 for char in model):
            connection.sendall(b"ERR DEVICE\n")
            return
        connection.sendall(b"OK\n")
        connection.settimeout(20)
        authenticated = True
        device_id = uuid.uuid4().hex
        with PRESENCE_LOCK:
            PRESENCE_DEVICES[device_id] = {
                "connection": connection,
                "model": model,
                "address": address[0],
                "host": connection.getsockname()[0],
                "writer_lock": writer_lock,
            }
        print(
            f"Phone connected in standby ({model}) from {address[0]}; "
            "screen sharing is off.",
            flush=True,
        )
        reader = connection.makefile("rb")
        while True:
            message = reader.readline(1_048_577)
            if not message:
                break
            if len(message) > 1_048_576 or not message.endswith(b"\n"):
                raise ValueError("AL-LINK standby message exceeded its size limit.")
            if message == b"PING\n":
                with writer_lock:
                    connection.sendall(b"PONG\n")
            elif message.startswith(b"CAMERA_STATUS "):
                parts = message.decode("utf-8", "replace").strip().split(" ", 2)
                if len(parts) == 3:
                    with PRESENCE_LOCK:
                        pending = PENDING_CAMERA_REQUESTS.get(parts[1])
                        if pending is not None:
                            pending["status"] = parts[2]
                    print(f"Phone camera status ({model}): {parts[2]}", flush=True)
            elif message.startswith(b"RECORDER_ACTION "):
                parts = message.decode("ascii", "replace").strip().split(" ", 1)
                if len(parts) == 2:
                    run_recorder_action(parts[1], model, device_id)
            elif message.startswith(b"FILE_RESPONSE "):
                parts = message.decode("ascii", "replace").strip().split(" ", 2)
                if len(parts) == 3:
                    with PRESENCE_LOCK:
                        responses = PENDING_FILE_REQUESTS.get(parts[1])
                    if responses is not None:
                        try:
                            responses.put_nowait(parts[2])
                        except queue.Full:
                            print("Ignored an unexpected duplicate phone file response.",
                                  file=sys.stderr)
            else:
                break
    except (OSError, UnicodeDecodeError, ValueError) as error:
        if authenticated:
            print(f"Standby connection from {address[0]} ended: {error}", file=sys.stderr)
    finally:
        if device_id is not None:
            with PRESENCE_LOCK:
                PRESENCE_DEVICES.pop(device_id, None)
        connection.close()
        if authenticated:
            print(f"Phone disconnected from standby ({address[0]}).", flush=True)


def run_recorder_action(action, model, device_id):
    arguments = RECORDER_ACTIONS.get(action)
    environment = {**os.environ, "CAMREC_REMOTE_ACTION": "1"}
    if action in RECORDER_START_OPTIONS:
        source, layout = RECORDER_START_OPTIONS[action]
        arguments = ("start",)
        environment["CAMREC_REMOTE_SOURCE"] = source
        environment["CAMREC_REMOTE_LAYOUT"] = layout
        if source == "phone":
            if (
                not isinstance(device_id, str)
                or len(device_id) != 32
                or any(char not in "0123456789abcdef" for char in device_id)
            ):
                print("Ignored phone-camera recording request without a device ID.",
                      file=sys.stderr)
                return
            environment["CAMREC_REMOTE_DEVICE_ID"] = device_id
    elif action in RECORDER_STOP_OPTIONS:
        arguments = ("stop",)
        environment["CAMREC_REMOTE_STOP_MODE"] = RECORDER_STOP_OPTIONS[action]
    if arguments is None:
        print(f"Ignored unsupported recorder action from {model}: {action!r}", file=sys.stderr)
        return
    recorder = shutil.which("record-toggle")
    if recorder is None:
        fallback = pathlib.Path("/usr/lib/cam-rec/record-toggle.sh")
        if fallback.is_file():
            recorder = str(fallback)
    if recorder is None:
        print(
            "Could not run a remote recorder action: record-toggle is not installed.",
            file=sys.stderr,
        )
        return
    log_path = pathlib.Path.home() / ".cache" / "cam-rec" / "remote-recorder.log"
    try:
        log_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as log:
            subprocess.Popen(
                [recorder, *arguments],
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        print(f"Remote recorder action from {model}: {action}", flush=True)
    except OSError as error:
        print(f"Could not run remote recorder action {action}: {error}", file=sys.stderr)


def register_file_request(device_id, request_id):
    with PRESENCE_LOCK:
        device = PRESENCE_DEVICES.get(device_id)
        if device is None:
            raise RuntimeError("The selected AL-LINK phone disconnected.")
        responses = queue.Queue(maxsize=4)
        PENDING_FILE_REQUESTS[request_id] = responses
    return device, responses


def request_phone_file(device, responses, request_id, request):
    encoded = base64.b64encode(
        json.dumps(request, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    try:
        with device["writer_lock"]:
            device["connection"].sendall(
                f"FILE_REQUEST {request_id} {encoded}\n".encode("ascii")
            )
    except OSError:
        with PRESENCE_LOCK:
            PENDING_FILE_REQUESTS.pop(request_id, None)
        raise RuntimeError("The AL-LINK phone connection was lost.")
    try:
        message = responses.get(timeout=30)
    except queue.Empty as error:
        with PRESENCE_LOCK:
            PENDING_FILE_REQUESTS.pop(request_id, None)
        raise RuntimeError("The phone did not respond to the file request.") from error
    return decode_phone_file_response(message, "file response")


def decode_phone_file_response(message, response_name):
    try:
        decoded = base64.b64decode(message, validate=True).decode("utf-8")
        response = json.loads(decoded)
        if not isinstance(response, dict):
            raise ValueError("Phone file response must be a JSON object.")
        return response
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise RuntimeError(f"The phone returned an invalid {response_name}.") from error


def copy_exact(source, destination, size):
    remaining = size
    while remaining:
        chunk = source.read(min(1024 * 1024, remaining))
        if not chunk:
            raise OSError("File transfer ended before the expected size.")
        destination.write(chunk)
        remaining -= len(chunk)


def perform_phone_file_operation(request):
    device_id = request.get("deviceId")
    operation = request.get("operation")
    if not isinstance(device_id, str) or not isinstance(operation, str):
        raise ValueError("A connected phone and file operation are required.")
    allowed = {
        "info", "list", "mkdir", "delete", "rename", "copy", "move",
        "upload", "download", "install-apk",
    }
    if operation not in allowed:
        raise ValueError("Unsupported phone-file operation.")
    request_id = uuid.uuid4().hex
    device, responses = register_file_request(device_id, request_id)
    remote = {"operation": operation}
    for key in ("parentId", "offset", "documentId", "name", "sourceParentId",
                "destinationParentId"):
        if key in request:
            remote[key] = request[key]

    transfer_state = None
    temp_path = None
    try:
        if operation in ("upload", "download", "install-apk"):
            token = secrets.token_hex(24)
            transfer_queue = queue.Queue(maxsize=1)
            transfer_done = threading.Event()
            transfer_state = {
                "token": token,
                "connection": transfer_queue,
                "done": transfer_done,
            }
            with PRESENCE_LOCK:
                PENDING_FILE_TRANSFERS[request_id] = transfer_state
            remote.update({
                "host": device["host"],
                "port": FILE_TRANSFER_PORT,
                "token": token,
            })
            if operation in ("upload", "install-apk"):
                source_path = pathlib.Path(request.get("localPath", ""))
                if not source_path.is_file():
                    raise ValueError("Select a regular local APK file.")
                if operation == "install-apk":
                    if source_path.suffix.lower() != ".apk":
                        raise ValueError("Select a file with the .apk extension.")
                    if not zipfile.is_zipfile(source_path):
                        raise ValueError("The selected file is not a valid APK archive.")
                    with zipfile.ZipFile(source_path) as apk:
                        try:
                            apk.getinfo("AndroidManifest.xml")
                        except KeyError:
                            raise ValueError("The selected archive is not an Android APK.")
                size = source_path.stat().st_size
                if operation == "install-apk" and (
                    size <= 0 or size > 250 * 1024 * 1024
                ):
                    raise ValueError("APK must be between 1 byte and 250 MiB.")
                if operation == "upload" and size > 2 * 1024 * 1024 * 1024:
                    raise ValueError("File exceeds the 2 GiB transfer limit.")
                remote.update({
                    "name": source_path.name,
                    "size": size,
                    "mime": mimetypes.guess_type(source_path.name)[0]
                    or "application/octet-stream",
                })
            else:
                destination = pathlib.Path(request.get("localPath", ""))
                if destination.exists() and not request.get("overwrite", False):
                    raise FileExistsError("The download destination already exists.")
                destination.parent.mkdir(parents=True, exist_ok=True)
                temp_path = destination.with_name(
                    destination.name + f".{request_id}.part"
                )

        result = request_phone_file(device, responses, request_id, remote)
        if result.get("ok") is not True:
            raise RuntimeError(result.get("error", "Phone file operation failed."))
        if operation not in ("upload", "download", "install-apk"):
            return result

        size = result.get("size")
        if not isinstance(size, int) or size < 0 or size > 2 * 1024 * 1024 * 1024:
            raise RuntimeError("The phone returned an invalid file size.")
        try:
            transfer_connection = transfer_state["connection"].get(timeout=30)
        except queue.Empty as error:
            raise RuntimeError("The phone did not start the file transfer.") from error
        try:
            transfer_connection.settimeout(120)
            if operation in ("upload", "install-apk"):
                with pathlib.Path(request["localPath"]).open("rb") as source:
                    with transfer_connection.makefile("wb") as target:
                        copy_exact(source, target, size)
            else:
                destination = pathlib.Path(request["localPath"])
                with transfer_connection.makefile("rb") as source, temp_path.open("wb") as target:
                    copy_exact(source, target, size)
                os.replace(temp_path, destination)
        finally:
            transfer_state["done"].set()
            transfer_connection.close()
        try:
            result = decode_phone_file_response(
                responses.get(timeout=30), "transfer result"
            )
        except queue.Empty as error:
            raise RuntimeError("The phone did not confirm the completed transfer.") from error
        if result.get("ok") is not True:
            raise RuntimeError(result.get("error", "Phone file transfer failed."))
        return {
            "ok": True,
            "name": result.get("name", request.get("name", "")),
            "size": size,
        }
    finally:
        with PRESENCE_LOCK:
            PENDING_FILE_REQUESTS.pop(request_id, None)
            PENDING_FILE_TRANSFERS.pop(request_id, None)
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def read_bounded_line(connection, limit=256):
    line = bytearray()
    while len(line) <= limit:
        character = connection.recv(1)
        if not character:
            return bytes(line)
        line.extend(character)
        if character == b"\n":
            return bytes(line)
    raise ValueError("File transfer handshake is too long.")


class FileTransferServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def file_transfer_server():
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            connection = self.request
            connection.settimeout(30)
            try:
                parts = read_bounded_line(connection).decode("ascii").strip().split(" ")
                if len(parts) != 3 or parts[0] != "CAMREC-FILE/1":
                    return
                request_id, token = parts[1], parts[2]
                with PRESENCE_LOCK:
                    state = PENDING_FILE_TRANSFERS.get(request_id)
                if state is None or not secrets.compare_digest(state["token"], token):
                    return
                state["connection"].put(connection, timeout=5)
                connection.sendall(b"OK\n")
                state["done"].wait(timeout=1800)
            except (OSError, UnicodeDecodeError, ValueError, queue.Full):
                return
            finally:
                connection.close()

    try:
        return FileTransferServer(("0.0.0.0", FILE_TRANSFER_PORT), Handler)
    except OSError as error:
        raise OSError(
            f"Could not listen for shared-file transfers on port {FILE_TRANSFER_PORT}: {error}"
        ) from error


class CameraControlServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def camera_control_server():
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                request = json.loads(self.rfile.readline(4096))
                action = request.get("action")
                if action == "list":
                    with PRESENCE_LOCK:
                        devices = [
                            {
                                "id": device_id,
                                "model": device["model"],
                                "host": device["host"],
                            }
                            for device_id, device in PRESENCE_DEVICES.items()
                        ]
                    self.wfile.write((json.dumps({"devices": devices}) + "\n").encode())
                    return

                if action == "switch-camera":
                    device_id = request.get("id")
                    if not isinstance(device_id, str):
                        raise ValueError("A connected phone identifier is required.")
                    with PRESENCE_LOCK:
                        device = PRESENCE_DEVICES.get(device_id)
                    if device is None:
                        raise ValueError("The selected AL-LINK phone disconnected.")
                    with device["writer_lock"]:
                        device["connection"].sendall(b"CAMERA_TOGGLE\n")
                    self.wfile.write(b'{"ok":true}\n')
                    return

                if action == "files":
                    result = perform_phone_file_operation(request)
                    self.wfile.write(
                        (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
                    )
                    return

                if action == "install-apk":
                    apk_path = request.get("path")
                    device_id = request.get("id")
                    if not isinstance(apk_path, str) or not isinstance(device_id, str):
                        raise ValueError("An APK path and connected phone are required.")
                    result = perform_phone_file_operation({
                        "deviceId": device_id,
                        "operation": "install-apk",
                        "localPath": apk_path,
                    })
                    self.wfile.write(
                        (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
                    )
                    return

                if action == "status":
                    token = request.get("token")
                    with PRESENCE_LOCK:
                        pending = PENDING_CAMERA_REQUESTS.get(token)
                        status = None if pending is None else pending["status"]
                    self.wfile.write((json.dumps({"status": status}) + "\n").encode())
                    return

                if action == "finish":
                    token = request.get("token")
                    with PRESENCE_LOCK:
                        PENDING_CAMERA_REQUESTS.pop(token, None)
                    self.wfile.write(b'{"ok":true}\n')
                    return

                if action != "start":
                    raise ValueError("Unsupported camera control action.")
                device_id = request.get("id")
                host = request.get("host")
                port = request.get("port")
                token = request.get("token")
                if (
                    not isinstance(device_id, str)
                    or not isinstance(host, str)
                    or not isinstance(port, int)
                    or not 1 <= port <= 65535
                    or not isinstance(token, str)
                    or not token.isalnum()
                    or len(token) != 32
                ):
                    raise ValueError("Invalid camera request.")
                with PRESENCE_LOCK:
                    device = PRESENCE_DEVICES.get(device_id)
                    for old_token, old_request in list(PENDING_CAMERA_REQUESTS.items()):
                        if old_request["created"] < time.monotonic() - 60:
                            PENDING_CAMERA_REQUESTS.pop(old_token, None)
                    PENDING_CAMERA_REQUESTS[token] = {
                        "status": None,
                        "created": time.monotonic(),
                    }
                if device is None:
                    with PRESENCE_LOCK:
                        PENDING_CAMERA_REQUESTS.pop(token, None)
                    raise ValueError("The selected AL-LINK phone disconnected.")
                command = f"CAMERA_REQUEST {host} {port} {token}\n".encode("ascii")
                try:
                    with device["writer_lock"]:
                        device["connection"].sendall(command)
                except OSError:
                    with PRESENCE_LOCK:
                        PENDING_CAMERA_REQUESTS.pop(token, None)
                    raise
                self.wfile.write(b'{"ok":true}\n')
            except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as error:
                self.wfile.write(
                    (json.dumps({"ok": False, "error": str(error)}) + "\n").encode()
                )

    try:
        socket_parent = pathlib.Path(CAMERA_CONTROL_SOCKET).parent
        socket_parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent_info = socket_parent.stat()
        if parent_info.st_uid != os.getuid():
            raise OSError("The local camera control directory is not owned by this user.")
        if socket_parent == pathlib.Path(f"/tmp/camrec-{os.getuid()}"):
            socket_parent.chmod(0o700)
        elif parent_info.st_mode & 0o077:
            raise OSError("The local camera control directory must be private to this user.")
        pathlib.Path(CAMERA_CONTROL_SOCKET).unlink(missing_ok=True)
        server = CameraControlServer(CAMERA_CONTROL_SOCKET, Handler)
        pathlib.Path(CAMERA_CONTROL_SOCKET).chmod(0o600)
        return server
    except OSError as error:
        raise OSError(f"Could not start local camera control socket: {error}") from error


def serve_presence(server, pin, should_stop):
    while not should_stop():
        try:
            connection, address = server.accept()
        except socket.timeout:
            continue
        except OSError:
            if should_stop():
                return
            raise
        threading.Thread(
            target=handle_presence_connection,
            args=(connection, address, pin),
            daemon=True,
        ).start()


def start_presence_server(pin):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.settimeout(1)
    try:
        server.bind(("0.0.0.0", PRESENCE_PORT))
        server.listen(5)
    except OSError as error:
        server.close()
        raise OSError(
            f"Could not listen for standby connections on port {PRESENCE_PORT}: {error}"
        ) from error
    return server


def main():
    parser = argparse.ArgumentParser(description="Receive an AL-LINK Android screen mirror.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gst", "1.0")
    except (ImportError, ValueError) as error:
        print(f"GTK 3 and GStreamer are required for mirroring: {error}", file=sys.stderr)
        return 1

    try:
        from pc_remote import get_or_create_pin

        pin = get_or_create_pin("phone-pairing.pin")
    except (OSError, RuntimeError) as error:
        print(f"Could not load the saved phone pairing PIN: {error}", file=sys.stderr)
        return 1
    addresses = local_ipv4_addresses()
    if not addresses:
        print("No local IPv4 address found. Connect the phone and computer to a local network first.", file=sys.stderr)
        return 1

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.settimeout(1)
    try:
        server.bind(("0.0.0.0", args.port))
        server.listen(1)
    except OSError as error:
        server.close()
        print(f"Could not listen on port {args.port}: {error}", file=sys.stderr)
        return 1
    try:
        presence_server = start_presence_server(pin)
    except OSError as error:
        server.close()
        print(error, file=sys.stderr)
        return 1
    try:
        transfer_server = file_transfer_server()
    except OSError as error:
        server.close()
        presence_server.close()
        print(error, file=sys.stderr)
        return 1
    try:
        from pc_remote import (
            get_or_create_fingerprint_alias,
            get_or_create_pin,
            start_server as start_pc_remote_server,
        )
        from pc_pairing_qr import print_pairing_qr

        pc_remote_pin = get_or_create_pin("pc-remote.pin")
        pc_remote_server = start_pc_remote_server(pc_remote_pin)
        pc_fingerprint_alias = get_or_create_fingerprint_alias(
            pc_remote_server.fingerprint
        )
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        server.close()
        presence_server.close()
        transfer_server.server_close()
        print(f"Could not start the secure PC remote service: {error}", file=sys.stderr)
        return 1

    print("AL-LINK direct phone mirror is waiting.")
    tailnet_addresses = [
        address for address in addresses
        if ipaddress.ip_address(address) in TAILSCALE_NETWORK
    ]
    local_addresses = [address for address in addresses if address not in tailnet_addresses]
    if local_addresses:
        print("Same-network addresses:")
    for address in local_addresses:
        print(f"  {address}")
    if tailnet_addresses:
        print("Tailscale addresses (use across different networks when both devices are on your tailnet):")
        for address in tailnet_addresses:
            print(f"  {address}")
    if not tailnet_addresses:
        print("For different networks, connect both devices to the same Tailscale network first.")
    print("Enter the computer address, port, and PIN in the Android app.")
    print(f"Port: {args.port}")
    print(f"Standby connection port: {PRESENCE_PORT}")
    print(f"Shared-file transfer port: {FILE_TRANSFER_PORT}")
    print(f"Secure PC remote port: {PC_REMOTE_PORT}")
    print(f"PC TLS fingerprint code: {pc_fingerprint_alias}")
    print(f"PC remote TLS certificate SHA-256: {pc_remote_server.fingerprint}")
    print(f"PC remote session PIN: {pc_remote_pin}")
    print(f"Pairing PIN: {pin}")
    if local_addresses:
        print()
        print_pairing_qr(
            local_addresses[0], args.port, pin, pc_remote_pin,
            pc_remote_server.fingerprint,
            label=f"Same-network setup QR for {local_addresses[0]} "
                  "(scan in AL-LINK; keep private):",
        )
    if tailnet_addresses:
        print()
        print_pairing_qr(
            tailnet_addresses[0], args.port, pin, pc_remote_pin,
            pc_remote_server.fingerprint,
            label=f"Tailscale setup QR for {tailnet_addresses[0]} "
                  "(scan in AL-LINK; keep private):",
        )
    apk_path = pathlib.Path(__file__).with_name(APK_NAME)
    apk_server = start_apk_server(apk_path)
    if apk_server:
        for address in addresses:
            print(f"Android app download: http://{address}:{APK_PORT}/{APK_NAME}")
    print("Press Ctrl+C to stop.", flush=True)

    presence_stop = threading.Event()
    presence_thread = threading.Thread(
        target=serve_presence,
        args=(presence_server, pin, presence_stop.is_set),
        daemon=True,
    )
    presence_thread.start()
    try:
        camera_control = camera_control_server()
    except OSError as error:
        server.close()
        pc_remote_server.shutdown()
        pc_remote_server.server_close()
        presence_stop.set()
        presence_server.close()
        transfer_server.server_close()
        print(error, file=sys.stderr)
        return 1
    camera_control_thread = threading.Thread(
        target=camera_control.serve_forever,
        daemon=True,
    )
    camera_control_thread.start()
    transfer_thread = threading.Thread(
        target=transfer_server.serve_forever,
        daemon=True,
    )
    transfer_thread.start()
    try:
        while True:
            try:
                connection, address = server.accept()
            except socket.timeout:
                continue
            try:
                if not pair_connection(connection, address, pin):
                    connection.close()
                    continue

                print(f"Connected to phone at {address[0]}; opening mirror window.", flush=True)
                reconnect_acceptor = lambda should_stop: accept_reconnection(
                    server, pin, should_stop
                )
                open_mirror_window(connection, reconnect_acceptor)
                print("Mirror disconnected; waiting for another connection.", flush=True)
            except (OSError, subprocess.SubprocessError) as error:
                print(f"Mirror connection ended: {error}", file=sys.stderr)
                connection.close()
    except KeyboardInterrupt:
        print("\nStopping mirror receiver.")
    finally:
        server.close()
        presence_stop.set()
        presence_server.close()
        camera_control.shutdown()
        camera_control.server_close()
        transfer_server.shutdown()
        transfer_server.server_close()
        pathlib.Path(CAMERA_CONTROL_SOCKET).unlink(missing_ok=True)
        if apk_server:
            apk_server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())