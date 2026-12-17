#!/usr/bin/env python3
"""Windows implementation of the AL-LINK PC remote API on TCP port 28748."""

import asyncio
import ctypes
import datetime
import getpass
import hashlib
import http.server
import importlib
import ipaddress
import json
import math
import os
import pathlib
import platform
import re
import secrets
import shutil
import ssl
import string
import subprocess
import sys
import threading
import time
import urllib.parse

try:
    import winreg
except ImportError:
    winreg = None

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


PORT = 28748
MAX_REQUEST = 16_384
MAX_PC_FILE_DOWNLOAD_SIZE = 2 * 1024 * 1024 * 1024
MAX_PC_FILE_SEARCH_SCANNED = 20_000
MAX_PC_FILE_SEARCH_RESULTS = 1_000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _registry_value_exists(key, name):
    try:
        winreg.QueryValueEx(key, name)
        return True
    except OSError:
        return False


def _is_path_within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _is_windows_name(name):
    if (not name or name in (".", "..") or name.endswith((".", " "))
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
            or any(char in name for char in '<>:"|?*')):
        return False
    stem = name.split(".", 1)[0].upper()
    return stem not in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }


def is_native_windows():
    return os.name == "nt"


def run_powershell(script, timeout=15):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=NO_WINDOW,
    )
    if result.returncode:
        message = (result.stderr or result.stdout).strip()
        raise RuntimeError(
            message[:1000] if message else "Windows PowerShell command failed."
        )
    return result


def config_directory():
    base = pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home() / "AppData" / "Local"))
    directory = base / "CAM_REC" / "remote"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


def get_or_create_pin(filename):
    if filename not in ("phone-pairing.pin", "pc-remote.pin"):
        raise ValueError("Unsupported pairing PIN file.")
    directory = config_directory()
    path = directory / filename
    try:
        value = path.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9]{6}", value):
            raise OSError("The saved pairing PIN file is invalid.")
        return value
    except FileNotFoundError:
        value = f"{secrets.randbelow(1_000_000):06d}"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(value + "\n", encoding="ascii")
        try:
            os.replace(temporary, path)
        except OSError:
            temporary.unlink(missing_ok=True)
            return path.read_text(encoding="ascii").strip()
        return value


def certificate_files():
    directory = config_directory()
    certificate = directory / "server.crt"
    private_key = directory / "server.key"
    if not certificate.exists() or not private_key.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CAM_REC-PC")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA256())
        )
        private_key.write_bytes(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fingerprint = hashlib.sha256(
        x509.load_pem_x509_certificate(certificate.read_bytes()).public_bytes(
            serialization.Encoding.DER
        )
    ).hexdigest()
    return certificate, private_key, fingerprint


def get_or_create_fingerprint_alias(fingerprint):
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("Invalid PC TLS certificate fingerprint.")
    directory = config_directory()
    path = directory / "pc-remote.alias"
    try:
        saved_alias, saved_fingerprint = path.read_text(encoding="ascii").strip().split()
        if re.fullmatch(r"[a-z]{5}", saved_alias) and secrets.compare_digest(
                saved_fingerprint, fingerprint):
            return saved_alias
    except (FileNotFoundError, UnicodeError, ValueError):
        pass
    alias = "".join(secrets.choice(string.ascii_lowercase) for _ in range(5))
    temporary = path.with_suffix(".tmp")
    temporary.write_text(f"{alias} {fingerprint}\n", encoding="ascii")
    os.replace(temporary, path)
    return alias


class WindowsPcRemoteServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, pin, host="0.0.0.0"):
        certificate, private_key, self.fingerprint = certificate_files()
        self.fingerprint_alias = get_or_create_fingerprint_alias(self.fingerprint)
        self.pin = pin
        self.auth_lock = threading.Lock()
        self.auth_failures = {}
        self.unlock_lock = threading.Lock()
        self.unlock_failures = {}
        self.screen_lock = threading.Lock()
        self.camera_lock = threading.Lock()
        super().__init__((host, PORT), WindowsPcRemoteHandler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(certificate), str(private_key))
        self.socket = context.wrap_socket(self.socket, server_side=True)


class WindowsPcRemoteHandler(http.server.BaseHTTPRequestHandler):
    server: WindowsPcRemoteServer

    def log_message(self, _format, *_args):
        return

    def authorized(self):
        supplied = self.headers.get("X-CAMREC-PIN", "")
        address = self.client_address[0]
        now = time.monotonic()
        with self.server.auth_lock:
            failures, locked_until = self.server.auth_failures.get(address, (0, 0))
            if now < locked_until:
                self.send_json(429, {"error": "Remote controls are temporarily limited."})
                return False
        if not secrets.compare_digest(supplied, self.server.pin):
            with self.server.auth_lock:
                failures, locked_until = self.server.auth_failures.get(address, (0, 0))
                failures += 1
                if failures >= 5:
                    locked_until = now + 300
                    failures = 0
                self.server.auth_failures[address] = (failures, locked_until)
            self.send_json(401, {"error": "The PC remote PIN is invalid."})
            return False
        with self.server.auth_lock:
            self.server.auth_failures.pop(address, None)
        return True

    def send_json(self, status, value):
        body = json.dumps(value, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_REQUEST:
            raise ValueError("Invalid request size.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Incomplete request.")
        value = json.loads(body.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Invalid JSON request.")
        return value

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/v1/fingerprint" or parsed.path.startswith("/v1/fingerprint/"):
            match = re.fullmatch(r"/v1/fingerprint/([a-z]{5})", parsed.path)
            if not match:
                self.send_json(404, {"error": "PC fingerprint code was not recognized."})
                return
            if not self.authorized():
                return
            if not secrets.compare_digest(match.group(1), self.server.fingerprint_alias):
                self.send_json(404, {"error": "PC fingerprint code was not recognized."})
                return
            self.send_json(200, {
                "alias": self.server.fingerprint_alias,
                "fingerprint": self.server.fingerprint,
            })
            return
        if parsed.path == "/v1/wake-info":
            if self.authorized():
                self.send_json(200, self.get_wake_info())
            return
        if parsed.path in ("/v1/files", "/v1/files/download", "/v1/files/search"):
            if not self.authorized():
                return
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            try:
                if parsed.path == "/v1/files/search":
                    offset_text = query.get("offset", ["0"])[0]
                    if not offset_text.isdigit() or len(offset_text) > 6:
                        raise ValueError("Invalid PC file search offset.")
                    self.send_json(200, self.search_pc_files(
                        query.get("q", [""])[0],
                        int(offset_text),
                    ))
                else:
                    target = self.resolve_pc_file_path(query.get("path", [""])[0])
                    if parsed.path == "/v1/files/download":
                        self.send_pc_file(target)
                    else:
                        if not target.is_dir():
                            raise ValueError("The selected PC folder is unavailable.")
                        offset_text = query.get("offset", ["0"])[0]
                        if not offset_text.isdigit() or len(offset_text) > 6:
                            raise ValueError("Invalid PC file list offset.")
                        self.send_json(200, self.list_pc_files(
                            target, int(offset_text)
                        ))
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": str(error)})
            return
        if parsed.path in ("/v1/apps", "/v1/windows"):
            if not self.authorized():
                return
            try:
                if parsed.path == "/v1/apps":
                    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                    self.send_json(
                        200, self.list_apps(query.get("q", [""])[0])
                    )
                else:
                    self.send_json(200, {"windows": self.list_windows()})
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if parsed.path in ("/v1/screen-stream", "/v1/camera-stream"):
            if not self.authorized():
                return
            camera_stream = parsed.path == "/v1/camera-stream"
            stream_lock = self.server.camera_lock if camera_stream else self.server.screen_lock
            if not stream_lock.acquire(blocking=False):
                self.send_json(429, {"error": (
                    "A PC camera stream is already active."
                    if camera_stream else "A PC screen stream is already active."
                )})
                return
            self.stream_mjpeg(camera_stream, stream_lock)
            return
        if parsed.path == "/v1/location":
            if not self.authorized():
                return
            try:
                self.send_json(200, {"location": self.get_pc_location()})
            except (OSError, RuntimeError, asyncio.TimeoutError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if parsed.path == "/v1/apk":
            if not self.authorized():
                return
            apk_path = pathlib.Path(__file__).with_name("direct-mirror.apk")
            try:
                metadata = apk_path.stat()
                if not apk_path.is_file() or not 0 < metadata.st_size <= 250 * 1024 * 1024:
                    raise OSError("The PC APK file is unavailable.")
                apk = apk_path.open("rb")
            except OSError as error:
                self.send_json(404, {"error": str(error)})
                return
            with apk:
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Length", str(metadata.st_size))
                self.send_header("Content-Disposition", 'attachment; filename="direct-mirror.apk"')
                self.end_headers()
                try:
                    while chunk := apk.read(64 * 1024):
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            return
        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        if not self.authorized():
            return
        if parsed.path == "/v1/files/upload":
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            try:
                target = self.resolve_pc_upload_target(
                    query.get("directory", [""])[0],
                    query.get("name", [""])[0],
                )
                length_text = self.headers.get("Content-Length", "")
                if not length_text.isdigit():
                    raise ValueError("Invalid phone upload size.")
                length = int(length_text)
                if length <= 0 or length > MAX_PC_FILE_DOWNLOAD_SIZE:
                    raise ValueError("Invalid phone upload size.")
                self.receive_pc_file_upload(target, length)
            except FileExistsError as error:
                self.send_json(409, {"error": str(error)})
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": str(error)})
            return
        try:
            request = self.read_json()
            if parsed.path == "/v1/action":
                status, message = self.perform_action(request)
                self.send_json(status, {"message": message})
            elif parsed.path == "/v1/files/mkdir":
                message = self.create_pc_folder(request.get("parent", ""), request.get("name", ""))
                self.send_json(200, {"message": message})
            elif parsed.path == "/v1/files/delete":
                message = self.delete_pc_file(request.get("path", ""))
                self.send_json(200, {"message": message})
            elif parsed.path == "/v1/apps/launch":
                message = self.launch_app(request.get("id", ""))
                self.send_json(200, {"message": message})
            elif parsed.path == "/v1/apps/uninstall":
                message = self.uninstall_app(request.get("id", ""))
                self.send_json(200, {"message": message})
            elif parsed.path == "/v1/windows/close":
                message = self.close_window(request.get("id", ""))
                self.send_json(200, {"message": message})
            elif parsed.path == "/v1/diagnostics":
                self.send_json(200, {"output": self.run_diagnostic(request)})
            elif parsed.path == "/v1/unlock":
                self.perform_unlock(request)
            elif parsed.path == "/v1/password/change":
                self.send_json(200, {
                    "message": self.change_account_password(request)
                })
            elif parsed.path == "/v1/login":
                self.send_json(501, {"error": "Login control is not supported in Windows session service."})
            else:
                self.send_error(404)
        except FileExistsError as error:
            self.send_json(409, {"error": str(error)})
        except (json.JSONDecodeError, OSError, RuntimeError, ValueError) as error:
            self.send_json(400, {"error": str(error)})

    @staticmethod
    def perform_action(request):
        if not isinstance(request, dict):
            raise ValueError("Invalid PC action.")
        action = request.get("action")
        if action in ("volume_up", "volume_down"):
            virtual_key = 0xAF if action == "volume_up" else 0xAE
            keybd_event = ctypes.windll.user32.keybd_event
            keybd_event.argtypes = [
                ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_size_t
            ]
            keybd_event.restype = None
            keybd_event(virtual_key, 0, 0, 0)
            keybd_event(virtual_key, 0, 0x0002, 0)
            return 200, "Windows volume changed."
        if action in ("brightness_up", "brightness_down"):
            change = 10 if action == "brightness_up" else -10
            script = (
                "$ErrorActionPreference='Stop'; "
                "$b=Get-CimInstance -Namespace root/WMI -ClassName "
                "WmiMonitorBrightness | Select-Object -First 1; "
                "$m=Get-CimInstance -Namespace root/WMI -ClassName "
                "WmiMonitorBrightnessMethods | Select-Object -First 1; "
                "if (-not $b -or -not $m) { throw 'No adjustable display found.' }; "
                f"$v=[Math]::Max(0,[Math]::Min(100,$b.CurrentBrightness+({change}))); "
                "$result=$m.WmiSetBrightness(1,$v); "
                "if ($result.ReturnValue -ne 0) { throw 'Display rejected brightness change.' }"
            )
            try:
                run_powershell(script, timeout=10)
            except RuntimeError as wmi_error:
                try:
                    if not WindowsPcRemoteHandler.adjust_ddc_brightness(change):
                        raise RuntimeError(
                            "No display supports brightness control through Windows "
                            "WMI or DDC/CI. For an external monitor, enable DDC/CI in "
                            "its on-screen menu."
                        ) from wmi_error
                except OSError as ddc_error:
                    raise RuntimeError(
                        "Windows could not adjust brightness through WMI or DDC/CI. "
                        "For an external monitor, enable DDC/CI in its on-screen menu."
                    ) from ddc_error
            return 200, "Windows brightness changed."
        if action == "wake":
            keybd_event = ctypes.windll.user32.keybd_event
            keybd_event.argtypes = [
                ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_size_t
            ]
            keybd_event.restype = None
            keybd_event(0x10, 0, 0, 0)
            keybd_event(0x10, 0, 0x0002, 0)
            return 200, "Windows display wake was requested. Sign in at the PC to unlock."
        if action == "lock":
            lock_workstation = ctypes.windll.user32.LockWorkStation
            lock_workstation.argtypes = []
            lock_workstation.restype = ctypes.c_int
            if not lock_workstation():
                raise OSError("Windows could not lock the workstation.")
            return 200, "Windows lock screen requested."
        if action in ("suspend", "hibernate"):
            set_suspend_state = ctypes.windll.powrprof.SetSuspendState
            set_suspend_state.argtypes = [ctypes.c_ubyte] * 3
            set_suspend_state.restype = ctypes.c_ubyte
            if not set_suspend_state(action == "hibernate", False, False):
                raise OSError("Windows could not enter the requested power state.")
            return 200, f"Windows {action} was requested."
        if action in ("reboot", "poweroff", "restart"):
            commands = {
                "reboot": ["shutdown", "/r", "/t", "0"],
                "restart": ["shutdown", "/r", "/t", "0"],
                "poweroff": ["shutdown", "/s", "/t", "0"],
            }
            subprocess.run(
                commands[action], check=True, timeout=10,
                creationflags=NO_WINDOW,
            )
            return 200, f"Windows {action} was requested."
        if action == "password-settings":
            subprocess.Popen(
                ["explorer.exe", "ms-settings:signinoptions"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return 200, "Opened Windows sign-in options."
        raise ValueError("Unsupported PC action.")

    @staticmethod
    def resolve_pc_file_path(relative_path):
        if not isinstance(relative_path, str) or "\x00" in relative_path:
            raise ValueError("Invalid PC file path.")
        if len(relative_path) > 4096:
            raise ValueError("PC file path is too long.")
        normalized = pathlib.PureWindowsPath(relative_path)
        if normalized.is_absolute() or normalized.drive or normalized.root:
            raise ValueError("PC file paths must be relative.")
        parts = normalized.parts
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError("Hidden files and parent-folder paths are not available.")
        if any(part.startswith(".") or not _is_windows_name(part) for part in parts):
            raise ValueError("Hidden files and parent-folder paths are not available.")
        home = pathlib.Path.home().resolve()
        target = home.joinpath(*parts)
        current = home
        for part in parts:
            current = current / part
            if current.is_symlink() or (
                    hasattr(current, "is_junction") and current.is_junction()):
                raise ValueError("Symbolic links are not available in the PC file browser.")
        resolved = target.resolve(strict=False)
        try:
            resolved.relative_to(home)
        except ValueError as error:
            raise ValueError("PC file access is limited to your home folder.") from error
        return resolved

    @classmethod
    def create_pc_folder(cls, parent_path, name):
        if (not isinstance(name, str) or not _is_windows_name(name)
                or name.startswith(".") or "/" in name or "\\" in name
                or len(name.encode("utf-8")) > 255):
            raise ValueError("Choose a visible folder name without path separators.")
        parent = cls.resolve_pc_file_path(parent_path)
        if not parent.is_dir():
            raise ValueError("The selected PC location is not a folder.")
        target = parent / name
        try:
            target.mkdir()
        except FileExistsError:
            raise FileExistsError("A file or folder with that name already exists on the PC.")
        return f"Created folder {name} on the PC."

    @classmethod
    def delete_pc_file(cls, relative_path):
        target = cls.resolve_pc_file_path(relative_path)
        home = pathlib.Path.home().resolve()
        if target == home:
            raise ValueError("The PC home folder cannot be deleted.")
        if target.is_symlink() or (
                hasattr(target, "is_junction") and target.is_junction()):
            raise ValueError("Symbolic links are not available in the PC file browser.")
        if target.is_dir():
            shutil.rmtree(target)
            return f"Deleted folder {target.name} and its contents from the PC."
        if target.is_file():
            target.unlink()
            return f"Deleted file {target.name} from the PC."
        raise ValueError("Only regular files and folders can be deleted from the PC.")

    @classmethod
    def list_pc_files(cls, directory, offset=0):
        if offset < 0 or offset > 1_000_000:
            raise ValueError("Invalid PC file list offset.")
        home = pathlib.Path.home().resolve()
        relative_directory = directory.relative_to(home)
        entries = []
        for child in directory.iterdir():
            if (child.name.startswith(".") or not _is_windows_name(child.name)
                    or child.is_symlink()
                    or (hasattr(child, "is_junction") and child.is_junction())):
                continue
            relative = (relative_directory / child.name).as_posix()
            stat_result = child.stat()
            entries.append({
                "name": child.name,
                "path": relative,
                "directory": child.is_dir(),
                "size": 0 if child.is_dir() else stat_result.st_size,
                "location": relative,
            })
        entries.sort(key=lambda item: (not item["directory"], item["name"].lower()))
        page = entries[offset:offset + 200]
        return {
            "offset": offset,
            "total": len(entries),
            "has_more": offset + len(page) < len(entries),
            "entries": page,
        }

    @classmethod
    def search_pc_files(cls, query, offset=0):
        if not isinstance(query, str) or not query or len(query) > 128 or "\n" in query:
            raise ValueError("Enter a valid PC file search.")
        if offset < 0:
            raise ValueError("Invalid PC file search offset.")
        home = pathlib.Path.home().resolve()
        needle = query.casefold()
        matches = []
        scanned = 0
        truncated = False
        for root, dirs, files in os.walk(home, followlinks=False):
            dirs[:] = [
                name for name in dirs
                if (not name.startswith(".") and _is_windows_name(name)
                    and not (pathlib.Path(root) / name).is_symlink()
                    and not (
                        hasattr(pathlib.Path(root) / name, "is_junction")
                        and (pathlib.Path(root) / name).is_junction()
                    ))
            ]
            for name in dirs + files:
                scanned += 1
                if scanned > MAX_PC_FILE_SEARCH_SCANNED:
                    truncated = True
                    dirs[:] = []
                    break
                if (name.startswith(".") or not _is_windows_name(name)
                        or needle not in name.casefold()):
                    continue
                path = pathlib.Path(root) / name
                if path.is_symlink():
                    continue
                relative = path.relative_to(home).as_posix()
                matches.append({
                    "name": name,
                    "path": relative,
                    "directory": path.is_dir(),
                    "size": 0 if path.is_dir() else path.stat().st_size,
                    "location": (
                        "" if pathlib.PurePosixPath(relative).parent == pathlib.PurePosixPath(".")
                        else pathlib.PurePosixPath(relative).parent.as_posix()
                    ),
                })
                if len(matches) >= MAX_PC_FILE_SEARCH_RESULTS:
                    truncated = True
                    dirs[:] = []
                    break
        matches.sort(key=lambda item: (not item["directory"], item["name"].lower()))
        page = matches[offset:offset + 200]
        return {
            "offset": offset,
            "total": len(matches),
            "has_more": offset + len(page) < len(matches),
            "truncated": truncated,
            "scanned": scanned,
            "entries": page,
        }

    @classmethod
    def resolve_pc_upload_target(cls, parent_path, name):
        if (not isinstance(name, str) or not _is_windows_name(name)
                or name.startswith(".") or "/" in name or "\\" in name
                or len(name.encode("utf-8")) > 255):
            raise ValueError("Choose a visible upload filename without path separators.")
        parent = cls.resolve_pc_file_path(parent_path)
        if not parent.is_dir():
            raise ValueError("The selected PC upload folder is unavailable.")
        target = parent / name
        if target.exists():
            raise FileExistsError("A file or folder already exists with that name.")
        return target

    def receive_pc_file_upload(self, target, length):
        complete = False
        temporary = target.with_name("." + target.name + ".upload")
        try:
            with temporary.open("xb") as output:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(64 * 1024, remaining))
                    if not chunk:
                        raise ValueError("The phone file upload ended before completion.")
                    output.write(chunk)
                    remaining -= len(chunk)
                output.flush()
                os.fsync(output.fileno())
            os.link(temporary, target)
            temporary.unlink()
            complete = True
            relative = target.relative_to(pathlib.Path.home().resolve()).as_posix()
            self.send_json(201, {"path": relative, "size": length})
        finally:
            if not complete:
                temporary.unlink(missing_ok=True)

    def send_pc_file(self, target):
        if not target.is_file() or target.is_symlink():
            raise ValueError("Only regular PC files can be downloaded.")
        size = target.stat().st_size
        if size > MAX_PC_FILE_DOWNLOAD_SIZE:
            raise ValueError("The selected PC file is too large.")
        with target.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while chunk := source.read(64 * 1024):
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def stream_mjpeg(self, camera_stream, stream_lock):
        capture = None
        headers_sent = False
        try:
            if camera_stream:
                camera_device = self.get_camera_device()
                arguments = [
                    self.ffmpeg_executable(), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "dshow", "-i", f"video={camera_device}",
                    "-vf", "fps=5,scale=960:-2",
                    "-q:v", "7", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ]
            else:
                arguments = [
                    self.ffmpeg_executable(), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "gdigrab", "-framerate", "8", "-i", "desktop",
                    "-vf", "scale=1280:-2",
                    "-q:v", "7", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ]
            capture = subprocess.Popen(
                arguments,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
            frame = self.read_jpeg_frame(capture.stdout)
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            headers_sent = True
            while True:
                self.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(frame)).encode("ascii")
                    + b"\r\n\r\n" + frame + b"\r\n"
                )
                self.wfile.flush()
                frame = self.read_jpeg_frame(capture.stdout)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            if not headers_sent:
                message = str(error)
                if isinstance(error, FileNotFoundError):
                    message = (
                        "FFmpeg is missing. Reinstall AL-LINK or put FFmpeg on the "
                        "Windows PATH, then restart Phone Mirror."
                    )
                self.send_json(503, {"error": message})
        finally:
            if capture is not None and capture.poll() is None:
                capture.terminate()
                try:
                    capture.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    capture.kill()
                    capture.wait()
            if capture is not None and capture.stdout:
                capture.stdout.close()
            stream_lock.release()

    @staticmethod
    def ffmpeg_executable():
        executable = (
            pathlib.Path(sys.executable).resolve().parent
            / "ffmpeg" / "bin" / "ffmpeg.exe"
        )
        if executable.is_file():
            return str(executable)
        return shutil.which("ffmpeg") or "ffmpeg"

    @staticmethod
    def adjust_ddc_brightness(change):
        if not is_native_windows():
            return False

        class PhysicalMonitor(ctypes.Structure):
            _fields_ = [
                ("handle", ctypes.c_void_p),
                ("description", ctypes.c_wchar * 128),
            ]

        dxva2 = ctypes.WinDLL("dxva2")
        user32 = ctypes.windll.user32
        dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)
        ]
        dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR.restype = ctypes.c_int
        dxva2.GetPhysicalMonitorsFromHMONITOR.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(PhysicalMonitor)
        ]
        dxva2.GetPhysicalMonitorsFromHMONITOR.restype = ctypes.c_int
        dxva2.GetVCPFeatureAndVCPFeatureReply.argtypes = [
            ctypes.c_void_p, ctypes.c_ubyte, ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
        ]
        dxva2.GetVCPFeatureAndVCPFeatureReply.restype = ctypes.c_int
        dxva2.SetVCPFeature.argtypes = [
            ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_uint
        ]
        dxva2.SetVCPFeature.restype = ctypes.c_int
        dxva2.DestroyPhysicalMonitors.argtypes = [
            ctypes.c_uint, ctypes.POINTER(PhysicalMonitor)
        ]
        dxva2.DestroyPhysicalMonitors.restype = ctypes.c_int
        user32.EnumDisplayMonitors.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t
        ]
        user32.EnumDisplayMonitors.restype = ctypes.c_int
        monitors = []
        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_size_t,
        )

        def enumerate_monitor(handle, _dc, _rect, _data):
            count = ctypes.c_uint()
            if not dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(
                    handle, ctypes.byref(count)) or not count.value:
                return 1
            physical = (PhysicalMonitor * count.value)()
            if dxva2.GetPhysicalMonitorsFromHMONITOR(
                    handle, count.value, physical):
                monitors.append(physical)
            return 1

        callback = callback_type(enumerate_monitor)
        if not user32.EnumDisplayMonitors(None, None, callback, 0):
            raise OSError("Windows could not enumerate physical displays.")

        changed = False
        try:
            for physical in monitors:
                for monitor in physical:
                    current = ctypes.c_uint()
                    maximum = ctypes.c_uint()
                    vcp_type = ctypes.c_int()
                    supported = dxva2.GetVCPFeatureAndVCPFeatureReply(
                        monitor.handle, 0x10, ctypes.byref(vcp_type),
                        ctypes.byref(current), ctypes.byref(maximum),
                    )
                    if not supported or maximum.value <= 0:
                        continue
                    target = max(0, min(
                        maximum.value,
                        current.value + change * maximum.value // 100,
                    ))
                    changed = bool(dxva2.SetVCPFeature(
                        monitor.handle, 0x10, target
                    )) or changed
        finally:
            for physical in monitors:
                dxva2.DestroyPhysicalMonitors(len(physical), physical)
        return changed

    @staticmethod
    def get_camera_device():
        configured = os.environ.get("CAMREC_PC_CAMERA_DEVICE", "").strip()
        if configured:
            return configured
        result = subprocess.run(
            [
                WindowsPcRemoteHandler.ffmpeg_executable(),
                "-nostdin", "-hide_banner", "-list_devices", "true",
                "-f", "dshow", "-i", "dummy",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=NO_WINDOW,
        )
        devices = re.findall(
            r'^\s*(?:\[[^\]]+\]\s*)?"([^"]+)"\s+\(video\)\s*$',
            result.stderr,
            flags=re.MULTILINE,
        )
        if not devices:
            raise RuntimeError(
                "No DirectShow camera was found. Connect a camera or set "
                "CAMREC_PC_CAMERA_DEVICE."
            )
        return devices[0]

    @staticmethod
    def read_jpeg_frame(source):
        start = source.read(2)
        if not start or start != b"\xff\xd8":
            raise RuntimeError("The PC stream produced invalid JPEG data.")
        frame = bytearray(start)
        while True:
            marker = source.read(1)
            if not marker:
                raise RuntimeError("The PC stream ended.")
            frame.extend(marker)
            if len(frame) > 8 * 1024 * 1024:
                raise RuntimeError("The PC frame was too large.")
            if marker != b"\xff":
                continue
            marker = source.read(1)
            if not marker:
                raise RuntimeError("The PC stream ended.")
            frame.extend(marker)
            if marker in (b"\xd9",):
                return bytes(frame)
            if marker in (b"\x00", b"\xd8") or 0xd0 <= marker[0] <= 0xd7:
                continue
            length_bytes = source.read(2)
            if len(length_bytes) != 2:
                raise RuntimeError("The PC stream ended.")
            length = int.from_bytes(length_bytes, "big")
            if length < 2:
                raise RuntimeError("The PC stream produced invalid JPEG data.")
            payload = source.read(length - 2)
            if len(payload) != length - 2:
                raise RuntimeError("The PC stream ended.")
            frame.extend(length_bytes)
            frame.extend(payload)

    @staticmethod
    def _shortcut_apps():
        apps = {}
        roots = [
            pathlib.Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            pathlib.Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for root in roots:
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.suffix.lower() not in (".lnk", ".url"):
                    continue
                name = path.stem
                app_id = "shortcut:" + str(path.resolve())
                apps[app_id] = {"id": app_id, "name": name}
        return apps

    @staticmethod
    def _start_apps():
        result = run_powershell(
            "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress",
            timeout=20,
        )
        if not result.stdout.strip():
            return []
        values = json.loads(result.stdout)
        if values is None:
            return []
        if isinstance(values, dict):
            values = [values]
        if not isinstance(values, list):
            raise RuntimeError("Windows returned an invalid Start menu app list.")
        return [
            {"id": "uwp:" + str(item["AppID"]), "name": str(item["Name"])}
            for item in values
            if isinstance(item, dict)
            and isinstance(item.get("AppID"), str)
            and isinstance(item.get("Name"), str)
            and item["AppID"]
            and item["Name"].strip()
        ]

    @classmethod
    def list_apps(cls, query=""):
        if (not isinstance(query, str) or len(query) > 128
                or any(ord(char) < 32 for char in query)):
            raise ValueError("Invalid Windows app search.")
        needle = query.strip().casefold()
        apps = list(cls._shortcut_apps().values()) + cls._start_apps()
        unique = {}
        for app in apps:
            if (not needle or needle in app["name"].casefold()
                    or needle in app["id"].casefold()):
                unique[app["id"]] = app
        results = sorted(
            unique.values(), key=lambda app: app["name"].casefold()
        )
        return {
            "apps": results[:500],
            "total": len(results),
            "truncated": len(results) > 500,
        }

    @classmethod
    def launch_app(cls, app_id):
        if not isinstance(app_id, str):
            raise ValueError("Invalid Windows app selection.")
        if app_id.startswith("uwp:"):
            app_aumid = app_id[4:]
            if not re.fullmatch(r"[A-Za-z0-9._-]+![A-Za-z0-9._-]+", app_aumid):
                raise ValueError("Invalid Windows app selection.")
            if not any(item["id"] == app_id for item in cls._start_apps()):
                raise ValueError("That Windows app is no longer available.")
            subprocess.Popen(
                ["explorer.exe", "shell:AppsFolder\\" + app_aumid],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "Opened the Windows app."
        if not app_id.startswith("shortcut:"):
            raise ValueError("Invalid Windows app selection.")
        match = cls._shortcut_apps().get(app_id)
        if match is None:
            raise ValueError("That Windows app is no longer available.")
        path = pathlib.Path(app_id.removeprefix("shortcut:"))
        if not path.is_file() or path.suffix.lower() not in (".lnk", ".url"):
            raise ValueError("The selected Windows app is unavailable.")
        os.startfile(str(path))
        return f"Launched {match['name']} on the PC."

    @staticmethod
    def _uninstall_entries():
        if winreg is None:
            raise RuntimeError("Windows installed-app records are unavailable.")
        entries = []
        seen = set()
        path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
        for root, scope in ((winreg.HKEY_CURRENT_USER, "user"),
                            (winreg.HKEY_LOCAL_MACHINE, "machine")):
            for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for index in range(count):
                            subkey = winreg.EnumKey(key, index)
                            identity = (scope, subkey.casefold())
                            if identity in seen:
                                continue
                            seen.add(identity)
                            try:
                                with winreg.OpenKey(key, subkey) as entry:
                                    name = winreg.QueryValueEx(entry, "DisplayName")[0]
                                    if (
                                            not isinstance(name, str)
                                            or not name.strip()
                                            or (
                                                _registry_value_exists(entry, "SystemComponent")
                                                and winreg.QueryValueEx(
                                                    entry, "SystemComponent"
                                                )[0]
                                            )
                                            or (
                                                _registry_value_exists(entry, "NoRemove")
                                                and winreg.QueryValueEx(
                                                    entry, "NoRemove"
                                                )[0]
                                            )):
                                        continue
                                    uninstall = winreg.QueryValueEx(
                                        entry, "UninstallString"
                                    )[0]
                                    quiet_uninstall = None
                                    try:
                                        quiet_uninstall = winreg.QueryValueEx(
                                            entry, "QuietUninstallString"
                                        )[0]
                                    except OSError:
                                        pass
                                    entries.append({
                                        "name": name.strip(),
                                        "uninstall": uninstall,
                                        "quiet_uninstall": quiet_uninstall,
                                        "key": subkey,
                                        "scope": scope,
                                        "windows_installer": bool(
                                            winreg.QueryValueEx(
                                                entry, "WindowsInstaller"
                                            )[0]
                                        ) if _registry_value_exists(
                                            entry, "WindowsInstaller"
                                        ) else False,
                                    })
                            except OSError:
                                continue
                except OSError:
                    continue
        return entries

    @classmethod
    def uninstall_app(cls, app_id):
        if not isinstance(app_id, str):
            raise ValueError("Invalid Windows app selection.")
        if app_id.startswith("uwp:"):
            app_aumid = app_id[4:]
            if not re.fullmatch(r"([A-Za-z0-9._-]+)!([A-Za-z0-9._-]+)", app_aumid):
                raise ValueError("Invalid Windows app selection.")
            if not any(item["id"] == app_id for item in cls._start_apps()):
                raise ValueError("That Windows app is no longer available.")
            family = app_aumid.split("!", 1)[0]
            package_script = (
                "$family='" + family.replace("'", "''") + "'; "
                "$p=Get-AppxPackage | Where-Object { $_.PackageFamilyName -eq $family } "
                "| Select-Object -First 1 -ExpandProperty PackageFullName; "
                "if (-not $p) { throw 'The Windows package is unavailable.' }; "
                "Remove-AppxPackage -Package $p -ErrorAction Stop"
            )
            run_powershell(package_script, timeout=180)
            return "Uninstalled the Windows app for the current user."

        app = cls._shortcut_apps().get(app_id)
        if app is None:
            raise ValueError("That Windows app is no longer available.")
        matches = [
            entry for entry in cls._uninstall_entries()
            if entry["name"].casefold() == app["name"].casefold()
        ]
        if len(matches) != 1:
            raise ValueError(
                "A unique supported Windows uninstaller could not be matched to this app."
            )
        entry = matches[0]
        if entry["windows_installer"]:
            product_code = entry["key"]
            if not re.fullmatch(
                    r"\{[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}\}",
                    product_code):
                raise ValueError("The Windows Installer product code is invalid.")
            arguments = ["msiexec.exe", "/x", product_code]
        else:
            arguments = cls._parse_safe_uninstaller(entry["uninstall"])
        subprocess.Popen(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return f"Started the uninstaller for {app['name']}; follow its prompts on Windows."

    @staticmethod
    def _parse_safe_uninstaller(command):
        if not isinstance(command, str) or not command.strip():
            raise ValueError("The Windows app has no supported uninstaller.")
        command = os.path.expandvars(command)
        shell32 = ctypes.windll.shell32
        argc = ctypes.c_int()
        shell32.CommandLineToArgvW.argtypes = [
            ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)
        ]
        shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
        argv = shell32.CommandLineToArgvW(command, ctypes.byref(argc))
        if not argv:
            raise ValueError("The Windows app's uninstaller command is invalid.")
        try:
            arguments = [argv[index] for index in range(argc.value)]
        finally:
            local_free = ctypes.windll.kernel32.LocalFree
            local_free.argtypes = [ctypes.c_void_p]
            local_free.restype = ctypes.c_void_p
            local_free(ctypes.cast(argv, ctypes.c_void_p))
        if not arguments:
            raise ValueError("The Windows app's uninstaller command is invalid.")
        executable = pathlib.Path(arguments[0])
        executable_name = executable.name.casefold()
        if executable_name in {
                "cmd.exe", "powershell.exe", "pwsh.exe", "wscript.exe",
                "cscript.exe", "mshta.exe", "rundll32.exe", "regsvr32.exe"}:
            raise ValueError("This app's uninstaller uses an unsupported command interpreter.")
        if executable_name in ("msiexec", "msiexec.exe"):
            if len(arguments) < 3 or arguments[1].casefold() not in ("/i", "/x"):
                raise ValueError("The Windows Installer command is invalid.")
            product = arguments[2]
            if not re.fullmatch(
                    r"\{[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}\}",
                    product):
                raise ValueError("The Windows Installer product code is invalid.")
            return ["msiexec.exe", "/x", product]
        resolved = executable.resolve()
        trusted_roots = [
            pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files")).resolve(),
            pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")).resolve(),
            (pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home()))
             / "Programs").resolve(),
        ]
        if not resolved.is_file() or not any(
                _is_path_within(resolved, root) for root in trusted_roots):
            raise ValueError(
                "The app's uninstaller is outside a trusted Windows application folder."
            )
        return [str(resolved), *arguments[1:]]

    @staticmethod
    def list_windows():
        if not is_native_windows():
            return []
        import ctypes
        results = []
        user32 = ctypes.windll.user32
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows.argtypes = [callback_type, ctypes.c_void_p]
        user32.EnumWindows.restype = ctypes.c_bool
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindow.restype = ctypes.c_bool
        user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user32.IsWindowVisible.restype = ctypes.c_bool
        user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int
        ]
        user32.GetWindowTextW.restype = ctypes.c_int

        def enum_callback(handle, _lparam):
            window_handle = ctypes.c_void_p(handle)
            if (user32.IsWindowVisible(window_handle)
                    and user32.GetWindowTextLengthW(window_handle) > 0):
                length = user32.GetWindowTextLengthW(window_handle) + 1
                buffer = ctypes.create_unicode_buffer(length)
                user32.GetWindowTextW(window_handle, buffer, length)
                results.append({"id": str(window_handle.value), "title": buffer.value})
            return True
        user32.EnumWindows(callback_type(enum_callback), 0)
        return results

    @staticmethod
    def close_window(window_id):
        if (not isinstance(window_id, str)
                or not re.fullmatch(r"[0-9]{1,20}", window_id)):
            raise ValueError("Invalid Windows window ID.")
        import ctypes
        handle_value = int(window_id)
        if handle_value > (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1:
            raise ValueError("Invalid Windows window ID.")
        if not any(item["id"] == window_id for item in WindowsPcRemoteHandler.list_windows()):
            raise ValueError("The selected Windows window is no longer available.")
        handle = ctypes.c_void_p(handle_value)
        user32 = ctypes.windll.user32
        user32.IsWindow.argtypes = [ctypes.c_void_p]
        user32.IsWindow.restype = ctypes.c_bool
        user32.PostMessageW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
        ]
        user32.PostMessageW.restype = ctypes.c_bool
        if not user32.IsWindow(handle):
            raise ValueError("The selected Windows window is no longer available.")
        if not user32.PostMessageW(handle, 0x0010, 0, 0):
            raise OSError("Windows could not request closure of the selected window.")
        return "Requested graceful closure of the selected Windows window."

    def perform_unlock(self, request):
        password = request.pop("password", None) if isinstance(request, dict) else None
        try:
            if not isinstance(password, str) or not password or len(password) > 256:
                raise ValueError("Enter a valid Windows password.")
            self.send_json(
                501,
                {
                    "error": (
                        "Windows protects sign-in with its secure desktop. AL-LINK cannot "
                        "submit a password to unlock it; sign in at the PC."
                    )
                },
            )
        finally:
            password = ""

    @staticmethod
    def change_account_password(request):
        if not isinstance(request, dict):
            raise ValueError("Invalid password-change request.")
        current_password = request.pop("current_password", None)
        new_password = request.pop("new_password", None)
        confirmation = request.pop("confirm_password", None)
        try:
            passwords = (current_password, new_password, confirmation)
            if any(
                    not isinstance(password, str)
                    or not password
                    or len(password) > 256
                    or any(ord(char) < 32 or ord(char) == 127 for char in password)
                    for password in passwords):
                raise ValueError("Enter valid passwords of up to 256 characters.")
            if not secrets.compare_digest(
                    new_password.encode("utf-8"), confirmation.encode("utf-8")):
                raise ValueError("The new password entries do not match.")

            username = os.environ.get("USERNAME") or getpass.getuser()
            domain = os.environ.get("USERDOMAIN", "")
            computer = os.environ.get("COMPUTERNAME", "")
            if domain and domain.casefold() not in {
                    computer.casefold(), "localhost", "."}:
                username = domain + "\\" + username

            netapi = ctypes.WinDLL("netapi32")
            change_password = netapi.NetUserChangePassword
            change_password.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_wchar_p,
                ctypes.c_wchar_p,
                ctypes.c_wchar_p,
            ]
            change_password.restype = ctypes.c_uint32
            status = change_password(
                None, username, current_password, new_password
            )
            if status == 0:
                return "Windows changed the account password."
            messages = {
                5: "Windows denied the password change for this account.",
                86: "Windows rejected the current password.",
                2244: "Windows rejected a password that was used recently.",
                2245: "Windows password policy rejected the new password.",
                2247: "Windows password policy does not allow changing the password yet.",
            }
            raise RuntimeError(messages.get(
                status, f"Windows could not change the password (error {status})."
            ))
        finally:
            current_password = ""
            new_password = ""
            confirmation = ""
            for key in ("current_password", "new_password", "confirm_password"):
                request[key] = ""

    @staticmethod
    def get_pc_location():
        try:
            geolocation = importlib.import_module(
                "winrt.windows.devices.geolocation"
            )
        except ImportError as error:
            raise RuntimeError(
                "Windows location support is not installed with this AL-LINK build."
            ) from error
        Geolocator = geolocation.Geolocator
        PositionStatus = geolocation.PositionStatus

        async def locate():
            geolocator = Geolocator()
            if geolocator.location_status == PositionStatus.DISABLED:
                raise RuntimeError(
                    "Enable Windows Location services and allow desktop apps to use location."
                )
            position = await asyncio.wait_for(
                geolocator.get_geoposition_async(), timeout=25
            )
            coordinate = position.coordinate
            point = coordinate.point.position
            latitude = float(point.latitude)
            longitude = float(point.longitude)
            accuracy = float(coordinate.accuracy)
            if (not math.isfinite(latitude) or not math.isfinite(longitude)
                    or not math.isfinite(accuracy)
                    or not -90 <= latitude <= 90 or not -180 <= longitude <= 180
                    or accuracy < 0):
                raise RuntimeError("Windows returned invalid location coordinates.")
            return {
                "latitude": latitude,
                "longitude": longitude,
                "accuracy_meters": accuracy,
            }

        try:
            return asyncio.run(locate())
        except asyncio.TimeoutError as error:
            raise RuntimeError(
                "Windows location lookup timed out. Check Location services and try again."
            ) from error

    @staticmethod
    def get_wake_info():
        script = r"""
$ErrorActionPreference = 'Stop'
$found = @()
$routes = Get-NetRoute -AddressFamily IPv4 -DestinationPrefix '0.0.0.0/0' |
    Sort-Object RouteMetric, InterfaceMetric
foreach ($route in $routes) {
    $adapter = Get-NetAdapter -InterfaceIndex $route.ifIndex -ErrorAction SilentlyContinue
    if (-not $adapter -or $adapter.Status -ne 'Up' -or -not $adapter.HardwareInterface) {
        continue
    }
    $address = Get-NetIPAddress -InterfaceIndex $route.ifIndex -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
        Select-Object -First 1
    if ($address) {
        $found += [pscustomobject]@{
            interface = $adapter.Name
            mac = $adapter.MacAddress
            address = $address.IPAddress
            prefix = $address.PrefixLength
        }
    }
}
$found | ConvertTo-Json -Compress
"""
        result = run_powershell(script, timeout=10)
        try:
            interfaces = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError("Windows returned invalid Wake-on-LAN interface data.") from error
        if isinstance(interfaces, dict):
            interfaces = [interfaces]
        for interface in interfaces or []:
            mac = str(interface.get("mac", "")).lower().replace("-", ":")
            address = interface.get("address", "")
            prefix = interface.get("prefix")
            if (not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac)
                    or not isinstance(prefix, int) or not 0 <= prefix <= 30):
                continue
            try:
                network = ipaddress.ip_interface(f"{address}/{prefix}").network
            except ValueError:
                continue
            return {
                "interface": str(interface.get("interface", "")),
                "mac": mac,
                "broadcast": str(network.broadcast_address),
            }
        raise RuntimeError(
            "Could not find an active physical Windows network adapter with an "
            "IPv4 gateway and broadcast address for Wake-on-LAN."
        )

    @staticmethod
    def run_diagnostic(request):
        action = request.get("action") if isinstance(request, dict) else None
        if action == "system_info":
            details = platform.uname()
            return f"System: {details.system}\nRelease: {details.release}\nArchitecture: {details.machine}\nPython: {platform.python_version()}"
        if action == "disk_space":
            usage = shutil.disk_usage(pathlib.Path.home())
            gib = 1024 ** 3
            return f"Disk: {pathlib.Path.home()}\nTotal: {usage.total / gib:.1f} GiB\nUsed: {usage.used / gib:.1f} GiB\nFree: {usage.free / gib:.1f} GiB"
        if action == "network_status":
            import psutil
            addresses = []
            for interface, entries in psutil.net_if_addrs().items():
                for entry in entries:
                    if entry.family.name.startswith("AF_INET"):
                        addresses.append(f"{interface}: {entry.address}")
            return "Interfaces:\n" + "\n".join(addresses[:200])
        if action == "camrec_status":
            process = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CAM_REC-Mirror.exe"],
                                     check=False, capture_output=True, text=True,
                                     timeout=5, creationflags=NO_WINDOW)
            return "AL-LINK phone receiver:\n" + process.stdout.strip()[:3000]
        raise ValueError("That diagnostic action is not available.")


def start_server(pin):
    server = WindowsPcRemoteServer(pin)
    threading.Thread(
        target=server.serve_forever,
        name="camrec-windows-pc-remote",
        daemon=True,
    ).start()
    return server
