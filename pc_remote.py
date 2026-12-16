#!/usr/bin/env python3
import configparser
import collections
import hashlib
import http.server
import json
import os
import pathlib
import platform
import pty
import re
import secrets
import select
import shlex
import signal
import shutil
import ssl
import stat
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse


PORT = 28748
MAX_REQUEST = 16_384
MAX_PC_FILE_DOWNLOAD_SIZE = 2 * 1024 * 1024 * 1024
MAX_PC_FILE_SEARCH_SCANNED = 20_000
MAX_PC_FILE_SEARCH_RESULTS = 1_000


def get_or_create_pin(filename):
    if filename not in ("phone-pairing.pin", "pc-remote.pin"):
        raise ValueError("Unsupported pairing PIN file.")
    config_root = pathlib.Path(
        os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")
    )
    directory = config_root / "cam-rec-mirror" / "remote"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise OSError("The remote-control settings folder is not owned by this user.")
    directory.chmod(0o700)
    path = directory / filename

    def read_existing():
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise OSError("The saved pairing PIN file is not a trusted regular file.")
        if metadata.st_mode & 0o077:
            path.chmod(0o600)
        value = path.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[0-9]{6}", value):
            raise OSError("The saved pairing PIN file is invalid.")
        return value

    try:
        return read_existing()
    except FileNotFoundError:
        value = f"{secrets.randbelow(1_000_000):06d}"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
        except FileExistsError:
            return read_existing()
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as output:
                output.write(value + "\n")
                output.flush()
                os.fsync(output.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return value


def certificate_files():
    directory = pathlib.Path(
        os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")
    ) / "cam-rec-mirror" / "remote"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_uid != os.getuid():
        raise OSError("The remote-control certificate folder is not owned by this user.")
    directory.chmod(0o700)
    certificate = directory / "server.crt"
    private_key = directory / "server.key"
    if not certificate.exists() or not private_key.exists():
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            temporary_cert = pathlib.Path(temporary) / "server.crt"
            temporary_key = pathlib.Path(temporary) / "server.key"
            subprocess.run(
                [
                    "openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-nodes", "-days", "3650", "-subj", "/CN=CAM_REC-PC",
                    "-keyout", str(temporary_key), "-out", str(temporary_cert),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=20,
            )
            os.chmod(temporary_key, 0o600)
            os.replace(temporary_key, private_key)
            os.replace(temporary_cert, certificate)
    os.chmod(private_key, 0o600)
    digest = subprocess.run(
        ["openssl", "x509", "-in", str(certificate), "-outform", "DER"],
        check=True,
        capture_output=True,
        timeout=5,
    ).stdout
    fingerprint = hashlib.sha256(digest).hexdigest()
    return certificate, private_key, fingerprint


def get_or_create_fingerprint_alias(fingerprint):
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("Invalid PC TLS certificate fingerprint.")
    directory = pathlib.Path(
        os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")
    ) / "cam-rec-mirror" / "remote"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or directory.stat().st_uid != os.getuid():
        raise OSError("The remote-control settings folder is not owned by this user.")
    directory.chmod(0o700)
    path = directory / "pc-remote.alias"
    try:
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise OSError("The saved PC fingerprint code is not a trusted file.")
        if metadata.st_mode & 0o077:
            path.chmod(0o600)
        saved_alias, saved_fingerprint = path.read_text(encoding="ascii").strip().split()
        if re.fullmatch(r"[a-z]{5}", saved_alias) and secrets.compare_digest(
                saved_fingerprint, fingerprint):
            return saved_alias
    except FileNotFoundError:
        pass
    except (UnicodeError, ValueError):
        pass

    alias = "".join(secrets.choice(string.ascii_lowercase) for _ in range(5))
    temporary_path = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".pc-remote.alias.", dir=directory
        )
        temporary_path = pathlib.Path(temporary_name)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as output:
            output.write(f"{alias} {fingerprint}\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return alias


def screen_size():
    result = subprocess.run(
        ["xrandr", "--current"],
        check=True,
        capture_output=True,
        text=True,
        timeout=3,
    )
    match = re.search(r"current\s+(\d+)\s+x\s+(\d+)", result.stdout)
    if not match:
        raise RuntimeError("Could not determine the PC desktop dimensions.")
    return int(match.group(1)), int(match.group(2))


class PcRemoteServer(http.server.ThreadingHTTPServer):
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
        super().__init__((host, PORT), PcRemoteHandler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(certificate), str(private_key))
        self.socket = context.wrap_socket(self.socket, server_side=True)


class PcRemoteHandler(http.server.BaseHTTPRequestHandler):
    server: PcRemoteServer

    def log_message(self, _format, *_args):
        return

    def send_json(self, status, value):
        body = json.dumps(value, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed_path = urllib.parse.urlsplit(self.path)
        if parsed_path.path == "/v1/files/search":
            if not self.authorized():
                return
            query = urllib.parse.parse_qs(parsed_path.query, keep_blank_values=True)
            search_term = query.get("q", [""])[0]
            offset_value = query.get("offset", ["0"])[0]
            try:
                if not offset_value.isdigit() or len(offset_value) > 6:
                    raise ValueError("Invalid PC file search offset.")
                self.send_json(
                    200,
                    self.search_pc_files(search_term, int(offset_value)),
                )
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": str(error)})
            return
        if parsed_path.path in ("/v1/files", "/v1/files/download"):
            if not self.authorized():
                return
            query = urllib.parse.parse_qs(parsed_path.query, keep_blank_values=True)
            relative_path = query.get("path", [""])[0]
            try:
                target = self.resolve_pc_file_path(relative_path)
                if parsed_path.path == "/v1/files":
                    if not target.is_dir():
                        raise ValueError("The selected PC folder is unavailable.")
                    offset_value = query.get("offset", ["0"])[0]
                    if not offset_value.isdigit() or len(offset_value) > 6:
                        raise ValueError("Invalid PC file list offset.")
                    self.send_json(200, self.list_pc_files(target, int(offset_value)))
                else:
                    self.send_pc_file(target)
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": str(error)})
            return
        fingerprint_alias_match = re.fullmatch(
            r"/v1/fingerprint/([a-z]{5})", self.path
        )
        if fingerprint_alias_match:
            if not self.authorized():
                return
            supplied_alias = fingerprint_alias_match.group(1)
            if not secrets.compare_digest(supplied_alias, self.server.fingerprint_alias):
                self.send_json(404, {"error": "PC fingerprint code was not recognized."})
                return
            self.send_json(200, {
                "alias": self.server.fingerprint_alias,
                "fingerprint": self.server.fingerprint,
            })
            return
        if self.path == "/v1/location":
            if not self.authorized():
                return
            try:
                from pc_location import get_pc_location

                self.send_json(200, {"location": get_pc_location()})
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if self.path == "/v1/wake-info":
            if not self.authorized():
                return
            try:
                self.send_json(200, self.get_wake_on_lan_config())
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if self.path == "/v1/apk":
            if not self.authorized():
                return
            apk_path = pathlib.Path(__file__).with_name("direct-mirror.apk")
            try:
                metadata = apk_path.lstat()
                if (not stat.S_ISREG(metadata.st_mode)
                        or metadata.st_uid != os.getuid()
                        or not 0 < metadata.st_size <= 250 * 1024 * 1024):
                    raise OSError("The PC APK file is not a trusted regular file.")
                apk = apk_path.open("rb")
            except OSError as error:
                self.send_json(404, {"error": str(error)})
                return
            with apk:
                self.send_response(200)
                self.send_header(
                    "Content-Type", "application/vnd.android.package-archive"
                )
                self.send_header("Content-Length", str(metadata.st_size))
                self.send_header("Cache-Control", "no-store")
                self.send_header(
                    "Content-Disposition", 'attachment; filename="direct-mirror.apk"'
                )
                self.end_headers()
                try:
                    while chunk := apk.read(64 * 1024):
                        self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            return
        if parsed_path.path == "/v1/apps":
            if not self.authorized():
                return
            try:
                query = urllib.parse.parse_qs(
                    parsed_path.query, keep_blank_values=True
                ).get("q", [""])[0]
                self.send_json(200, self.list_desktop_apps(query))
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
            except (OSError, RuntimeError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if self.path == "/v1/windows":
            if not self.authorized():
                return
            try:
                self.send_json(200, {"windows": self.list_desktop_windows()})
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                self.send_json(503, {"error": str(error)})
            return
        if self.path not in ("/v1/screen-stream", "/v1/camera-stream"):
            self.send_error(404)
            return
        if not self.authorized():
            return
        camera_stream = self.path == "/v1/camera-stream"
        stream_lock = self.server.camera_lock if camera_stream else self.server.screen_lock
        if not stream_lock.acquire(blocking=False):
            message = "A PC camera stream is already active." if camera_stream else (
                "A PC screen stream is already active."
            )
            self.send_json(429, {"error": message})
            return
        capture = None
        headers_sent = False
        try:
            if camera_stream:
                camera_device = os.environ.get("CAMREC_PC_CAMERA_DEVICE", "/dev/video0")
                try:
                    device_info = os.stat(camera_device)
                except OSError as error:
                    raise RuntimeError(
                        f"PC camera device is unavailable: {camera_device}"
                    ) from error
                if not stat.S_ISCHR(device_info.st_mode):
                    raise RuntimeError(
                        f"PC camera path is not a video device: {camera_device}"
                    )
                capture_arguments = [
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "v4l2", "-i", camera_device,
                    "-vf", "fps=5,scale=960:-2",
                    "-q:v", "7", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ]
            else:
                width, height = screen_size()
                display = os.environ.get("DISPLAY", ":0")
                capture_arguments = [
                    "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "x11grab", "-framerate", "8",
                    "-video_size", f"{width}x{height}",
                    "-i", f"{display}+0,0", "-vf", "scale=1280:-2",
                    "-q:v", "7", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ]
            capture = subprocess.Popen(
                capture_arguments,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            stream_name = "PC camera" if camera_stream else "PC screen"
            frame = self.read_jpeg_frame(capture.stdout, stream_name)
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
                frame = self.read_jpeg_frame(capture.stdout, stream_name)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            if headers_sent:
                stream_name = "PC camera" if camera_stream else "PC screen"
                print(f"{stream_name} stream ended: {error}", file=sys.stderr)
            else:
                self.send_json(503, {"error": str(error)})
        finally:
            if capture is not None and capture.poll() is None:
                capture.terminate()
                try:
                    capture.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    capture.kill()
                    capture.wait()
            if capture is not None:
                if capture.stdout:
                    capture.stdout.close()
            stream_lock.release()

    @staticmethod
    def resolve_pc_file_path(relative_path):
        if not isinstance(relative_path, str) or "\x00" in relative_path:
            raise ValueError("Invalid PC file path.")
        if len(relative_path) > 4096 or pathlib.PurePosixPath(relative_path).is_absolute():
            raise ValueError("PC file path is invalid or too long.")
        parts = pathlib.PurePosixPath(relative_path).parts
        if any(part in (".", "..") or part.startswith(".") for part in parts):
            raise ValueError("Hidden files and parent-folder paths are not available.")
        home = pathlib.Path.home().resolve(strict=True)
        target = home.joinpath(*parts)
        current = home
        for part in parts:
            current = current / part
            try:
                if stat.S_ISLNK(current.lstat().st_mode):
                    raise ValueError("Symbolic links are not available in the PC file browser.")
            except FileNotFoundError:
                raise
        resolved = target.resolve(strict=True)
        try:
            resolved.relative_to(home)
        except ValueError as error:
            raise ValueError("PC file access is limited to your home folder.") from error
        if resolved.is_symlink():
            raise ValueError("Symbolic links are not available in the PC file browser.")
        return resolved

    @classmethod
    def create_pc_folder(cls, parent_path, name):
        if (not isinstance(name, str) or not name or name in (".", "..")
                or name.startswith(".") or "/" in name or "\\" in name
                or "\x00" in name or len(name.encode("utf-8")) > 255
                or any(ord(char) < 32 or ord(char) == 127 for char in name)):
            raise ValueError("Choose a visible folder name without path separators.")
        parent = cls.resolve_pc_file_path(parent_path)
        if not parent.is_dir():
            raise ValueError("The selected PC location is not a folder.")
        target = parent / name
        try:
            target.mkdir()
        except FileExistsError:
            raise FileExistsError(
                "A file or folder with that name already exists on the PC."
            ) from None
        return f"Created folder {name} on the PC."

    @classmethod
    def delete_pc_file(cls, relative_path):
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise ValueError("Select a PC file or folder to delete.")
        target = cls.resolve_pc_file_path(relative_path)
        home = pathlib.Path.home().resolve(strict=True)
        if target == home:
            raise ValueError("The PC home folder cannot be deleted.")
        metadata = target.lstat()
        if stat.S_ISDIR(metadata.st_mode):
            shutil.rmtree(target)
            return f"Deleted folder {target.name} and its contents from the PC."
        if stat.S_ISREG(metadata.st_mode):
            target.unlink()
            return f"Deleted file {target.name} from the PC."
        raise ValueError("Only regular files and folders can be deleted from the PC.")

    @classmethod
    def list_pc_files(cls, directory, offset=0):
        entries = []
        home = pathlib.Path.home().resolve(strict=True)
        relative_directory = directory.relative_to(home)
        with os.scandir(directory) as children:
            for child in children:
                if child.name.startswith("."):
                    continue
                try:
                    if child.is_symlink():
                        continue
                    relative_child = (relative_directory / child.name).as_posix()
                    item_path = cls.resolve_pc_file_path(relative_child)
                    item_stat = child.stat(follow_symlinks=False)
                except (OSError, RuntimeError, ValueError):
                    continue
                is_directory = stat.S_ISDIR(item_stat.st_mode)
                is_file = stat.S_ISREG(item_stat.st_mode)
                if not (is_directory or is_file):
                    continue
                relative = item_path.relative_to(pathlib.Path.home().resolve()).as_posix()
                entries.append({
                    "name": child.name,
                    "path": relative,
                    "directory": is_directory,
                    "size": item_stat.st_size if is_file else 0,
                })
                if len(entries) >= 100_000:
                    break
        entries.sort(key=lambda entry: (not entry["directory"], entry["name"].casefold()))
        page_size = 200
        page = entries[offset:offset + page_size]
        return {
            "entries": page,
            "offset": offset,
            "total": len(entries),
            "has_more": offset + len(page) < len(entries),
        }

    @classmethod
    def search_pc_files(cls, search_term, offset=0):
        if (not isinstance(search_term, str) or len(search_term) < 1
                or len(search_term) > 128 or "\x00" in search_term
                or any(ord(char) < 32 or ord(char) == 127 for char in search_term)):
            raise ValueError("Enter a search term between 1 and 128 characters.")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("Invalid PC file search offset.")

        home = pathlib.Path.home().resolve(strict=True)
        target_term = search_term.casefold()
        pending = collections.deque([(home, pathlib.PurePosixPath(), 0)])
        entries = []
        scanned = 0
        scan_limited = False

        while pending:
            directory, relative_directory, depth = pending.popleft()
            try:
                with os.scandir(directory) as children:
                    for child in children:
                        scanned += 1
                        if scanned > MAX_PC_FILE_SEARCH_SCANNED:
                            scan_limited = True
                            pending.clear()
                            break
                        if child.name.startswith("."):
                            continue
                        try:
                            if child.is_symlink():
                                continue
                            item_stat = child.stat(follow_symlinks=False)
                            is_directory = stat.S_ISDIR(item_stat.st_mode)
                            is_file = stat.S_ISREG(item_stat.st_mode)
                            if not (is_directory or is_file):
                                continue
                            relative_child = relative_directory / child.name
                            item_path = cls.resolve_pc_file_path(
                                relative_child.as_posix()
                            )
                        except (OSError, RuntimeError, ValueError):
                            continue

                        if target_term in child.name.casefold():
                            entries.append({
                                "name": child.name,
                                "path": item_path.relative_to(home).as_posix(),
                                "directory": is_directory,
                                "size": item_stat.st_size if is_file else 0,
                                "location": (
                                    "" if relative_directory == pathlib.PurePosixPath()
                                    else relative_directory.as_posix()
                                ),
                            })
                            if len(entries) > MAX_PC_FILE_SEARCH_RESULTS:
                                entries.pop()
                                scan_limited = True
                                pending.clear()
                                break
                        if is_directory and depth < 32:
                            pending.append((item_path, relative_child, depth + 1))
                        elif is_directory:
                            scan_limited = True
            except (OSError, RuntimeError):
                continue

        entries.sort(key=lambda entry: (
            not entry["directory"], entry["name"].casefold(), entry["path"].casefold()
        ))
        page_size = 200
        page = entries[offset:offset + page_size]
        return {
            "entries": page,
            "offset": offset,
            "total": len(entries),
            "has_more": offset + len(page) < len(entries),
            "truncated": scan_limited,
            "scanned": min(scanned, MAX_PC_FILE_SEARCH_SCANNED),
        }

    def send_pc_file(self, path):
        if not path.is_file():
            raise ValueError("The selected PC item is not a regular file.")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise ValueError("The selected PC item is not a regular file.")
            if metadata.st_size > MAX_PC_FILE_DOWNLOAD_SIZE:
                raise ValueError("This PC file is larger than the 2 GB download limit.")
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(metadata.st_size))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Disposition",
                "attachment; filename*=UTF-8''"
                + urllib.parse.quote(path.name, safe=""),
            )
            self.end_headers()
            try:
                remaining = metadata.st_size
                while remaining:
                    chunk = source.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                return
            except OSError as error:
                self.log_error("PC file transfer failed: %s", error)

    @staticmethod
    def read_jpeg_frame(stream, stream_name="PC screen"):
        data = bytearray()
        while True:
            chunk = stream.read1(16_384)
            if not chunk:
                raise RuntimeError(f"The {stream_name} capture stream ended.")
            data.extend(chunk)
            start = data.find(b"\xff\xd8")
            if start < 0:
                if len(data) > 1:
                    del data[:-1]
                continue
            end = data.find(b"\xff\xd9", start + 2)
            if end >= 0:
                return bytes(data[start:end + 2])
            if len(data) > 8 * 1024 * 1024:
                raise RuntimeError("The PC screen frame exceeded its size limit.")

    def do_POST(self):
        parsed_path = urllib.parse.urlsplit(self.path)
        if parsed_path.path == "/v1/files/upload":
            if not self.authorized():
                return
            query = urllib.parse.parse_qs(parsed_path.query, keep_blank_values=True)
            try:
                target = self.resolve_pc_upload_target(
                    query.get("directory", [""])[0],
                    query.get("name", [""])[0],
                )
                size_header = self.headers.get("Content-Length")
                if size_header is None or not size_header.isdigit():
                    self.send_json(411, {"error": "A valid upload size is required."})
                    return
                size = int(size_header)
                if size > MAX_PC_FILE_DOWNLOAD_SIZE:
                    self.send_json(413, {"error": "Uploads are limited to 2 GB."})
                    return
                self.receive_pc_file_upload(target, size)
            except FileExistsError as error:
                self.send_json(409, {"error": str(error)})
            except (OSError, RuntimeError, ValueError) as error:
                self.send_json(400, {"error": str(error)})
            return
        if parsed_path.path in (
                "/v1/files/mkdir", "/v1/files/delete", "/v1/apps/uninstall"):
            if not self.authorized():
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_REQUEST:
                    self.send_json(413, {"error": "Invalid input request size."})
                    return
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise ValueError("Invalid PC operation request.")
                if parsed_path.path == "/v1/files/mkdir":
                    message = self.create_pc_folder(
                        request.get("parent", ""), request.get("name")
                    )
                elif parsed_path.path == "/v1/files/delete":
                    message = self.delete_pc_file(request.get("path"))
                else:
                    message = self.uninstall_desktop_app(request)
                self.send_json(200, {"ok": True, "message": message})
            except FileExistsError as error:
                self.send_json(409, {"error": str(error)})
            except (OSError, RuntimeError, ValueError, TypeError,
                    json.JSONDecodeError, subprocess.SubprocessError) as error:
                self.send_json(400, {"error": str(error)})
            return
        if self.path not in (
                "/v1/action", "/v1/apps/launch", "/v1/windows/close",
                "/v1/unlock", "/v1/diagnostics", "/v1/password/change"):
            self.send_error(404)
            return
        if not self.authorized():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_REQUEST:
                self.send_json(413, {"error": "Invalid input request size."})
                return
            request = json.loads(self.rfile.read(size))
            if self.path == "/v1/apps/launch":
                self.send_json(200, {"ok": True, "message": self.launch_desktop_app(request)})
            elif self.path == "/v1/windows/close":
                self.send_json(
                    200, {"ok": True, "message": self.close_desktop_window(request)}
                )
            elif self.path == "/v1/unlock":
                try:
                    status, message = self.perform_unlock(request)
                except (OSError, ValueError, TypeError, subprocess.SubprocessError,
                        RuntimeError) as error:
                    print(f"PC unlock stopped: {error}", flush=True)
                    raise
                self.send_json(
                    status,
                    {"ok": status == 200, "message": message}
                    if status == 200 else {"error": message},
                )
            elif self.path == "/v1/diagnostics":
                self.send_json(
                    200,
                    {"output": self.run_diagnostic(request)},
                )
            elif self.path == "/v1/password/change":
                self.send_json(
                    200,
                    {"ok": True, "message": self.change_account_password(request)},
                )
            else:
                result = self.perform_action(request)
                self.send_json(200, {"ok": True, "message": result})
        except (OSError, ValueError, TypeError, json.JSONDecodeError,
                subprocess.SubprocessError, RuntimeError) as error:
            self.send_json(400, {"error": str(error)})

    def authorized(self):
        supplied = self.headers.get("X-CAMREC-PIN", "")
        address = self.client_address[0]
        now = time.monotonic()
        with self.server.auth_lock:
            failures, locked_until = self.server.auth_failures.get(address, (0, 0))
            if now < locked_until:
                self.send_json(429, {"error": "PC remote access is temporarily locked."})
                return False
            valid = (
                re.fullmatch(r"[0-9]{6}", supplied) is not None
                and secrets.compare_digest(supplied, self.server.pin)
            )
            if not valid:
                failures += 1
                self.server.auth_failures[address] = (
                    0 if failures >= 5 else failures,
                    now + 300 if failures >= 5 else 0,
                )
            else:
                self.server.auth_failures.pop(address, None)
        if not valid:
            self.send_json(401, {"error": "PC pairing PIN was rejected."})
            return False
        return True

    @classmethod
    def resolve_pc_upload_target(cls, relative_directory, name):
        if (not isinstance(name, str) or not name or name in (".", "..")
                or name.startswith(".") or "/" in name or "\\" in name
                or "\x00" in name or len(name.encode("utf-8")) > 255):
            raise ValueError("Invalid PC destination filename.")
        directory = cls.resolve_pc_file_path(relative_directory)
        if not directory.is_dir():
            raise ValueError("The selected PC destination is not a folder.")
        target = directory / name
        if target.exists() or target.is_symlink():
            raise FileExistsError(
                "A file with that name already exists on the PC; rename it first."
            )
        return target

    def receive_pc_file_upload(self, target, size):
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".camrec-upload-", dir=target.parent
        )
        temporary_path = pathlib.Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as output:
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(64 * 1024, remaining))
                    if not chunk:
                        raise ValueError("The phone upload ended before the file was complete.")
                    output.write(chunk)
                    remaining -= len(chunk)
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary_path, target)
            except FileExistsError:
                raise FileExistsError(
                    "A file with that name already exists on the PC; rename it first."
                ) from None
            self.send_json(201, {
                "name": target.name,
                "path": target.relative_to(pathlib.Path.home().resolve()).as_posix(),
                "size": size,
            })
        finally:
            temporary_path.unlink(missing_ok=True)

    @classmethod
    def desktop_app_entries(cls):
        user_root = pathlib.Path.home() / ".local" / "share" / "applications"
        roots = [
            user_root,
            pathlib.Path.home() / ".local" / "share" / "flatpak" / "exports"
            / "share" / "applications",
            pathlib.Path("/usr/local/share/applications"),
            pathlib.Path("/var/lib/flatpak/exports/share/applications"),
            pathlib.Path("/var/lib/snapd/desktop/applications"),
            pathlib.Path("/usr/share/applications"),
        ]
        apps = {}
        seen = set()
        for root in roots:
            if not root.is_dir():
                continue
            for directory, _subdirectories, filenames in os.walk(root, followlinks=False):
                for filename in filenames:
                    if not filename.endswith(".desktop"):
                        continue
                    file_path = pathlib.Path(directory) / filename
                    app_id = file_path.relative_to(root).as_posix().replace("/", "-")
                    if not re.fullmatch(r"[A-Za-z0-9_.-]+", app_id):
                        continue
                    if app_id in seen:
                        continue
                    seen.add(app_id)
                    parser = configparser.ConfigParser(interpolation=None, strict=False)
                    try:
                        with file_path.open(encoding="utf-8", errors="replace") as entry:
                            parser.read_file(entry)
                        desktop = parser["Desktop Entry"]
                        if (desktop.getboolean("Hidden", fallback=False)
                                or desktop.getboolean("NoDisplay", fallback=False)
                                or desktop.get("Type", "Application") != "Application"
                                or not desktop.get("Name", "").strip()
                                or not desktop.get("Exec", "").strip()):
                            continue
                    except (OSError, KeyError, ValueError, configparser.Error):
                        continue
                    apps[app_id] = {
                        "id": app_id,
                        "name": desktop.get("Name", "").strip(),
                        "path": str(file_path),
                        "user": root == user_root,
                    }
        return sorted(
            apps.values(),
            key=lambda item: (not item["user"], item["name"].casefold()),
        )

    @classmethod
    def list_desktop_apps(cls, search_query=""):
        if (not isinstance(search_query, str) or len(search_query) > 128
                or any(ord(char) < 32 for char in search_query)):
            raise ValueError("Invalid desktop app search.")
        normalized_query = search_query.strip().casefold()
        matching_apps = [
            {"id": app["id"], "name": app["name"]}
            for app in cls.desktop_app_entries()
            if not normalized_query
            or normalized_query in app["name"].casefold()
            or normalized_query in app["id"].casefold()
        ]
        return {
            "apps": matching_apps[:500],
            "total": len(matching_apps),
            "truncated": len(matching_apps) > 500,
        }

    @classmethod
    def launch_desktop_app(cls, request):
        if not isinstance(request, dict):
            raise ValueError("Invalid app launch request.")
        app_id = request.get("id")
        if not isinstance(app_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", app_id):
            raise ValueError("Invalid desktop app selection.")
        matching = next(
            (app for app in cls.desktop_app_entries() if app["id"] == app_id),
            None,
        )
        if matching is None:
            raise ValueError("That app is no longer installed or available.")
        gio = shutil.which("gio")
        if gio is None:
            raise RuntimeError("The PC's gio app launcher is not installed.")
        subprocess.Popen(
            [gio, "launch", matching["path"]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return f"Opened {matching['name']} on the PC."

    @staticmethod
    def run_privileged_desktop_command(arguments, operation):
        pkexec = shutil.which("pkexec")
        if pkexec is None:
            raise RuntimeError(
                f"Cannot {operation}: the PC's pkexec authorization tool is unavailable."
            )
        try:
            result = subprocess.run(
                [pkexec, *arguments],
                check=False,
                capture_output=True,
                text=True,
                timeout=180,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(
                f"PC authorization or {operation} timed out."
            ) from error
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise RuntimeError(
                message or f"PC authorization was cancelled or could not {operation}."
            )

    @classmethod
    def uninstall_desktop_app(cls, request):
        if not isinstance(request, dict):
            raise ValueError("Invalid app uninstall request.")
        app_id = request.get("id")
        if not isinstance(app_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_.-]+", app_id):
            raise ValueError("Invalid desktop app selection.")
        app = next(
            (entry for entry in cls.desktop_app_entries() if entry["id"] == app_id),
            None,
        )
        if app is None:
            raise ValueError("That app is no longer installed or available.")

        app_path = pathlib.Path(app["path"])
        flatpak_roots = (
            pathlib.Path.home() / ".local" / "share" / "flatpak" / "exports"
            / "share" / "applications",
            pathlib.Path("/var/lib/flatpak/exports/share/applications"),
        )
        for root in flatpak_roots:
            try:
                app_path.relative_to(root)
            except ValueError:
                continue
            flatpak = shutil.which("flatpak")
            if flatpak is None:
                raise RuntimeError("The PC's Flatpak uninstall tool is unavailable.")
            reference = app_path.stem
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", reference):
                raise ValueError("The Flatpak application ID is invalid.")
            scope = "--user" if root == flatpak_roots[0] else "--system"
            arguments = [
                flatpak, "uninstall", scope, "--noninteractive",
                "--delete-data", "--", reference,
            ]
            if scope == "--system":
                cls.run_privileged_desktop_command(
                    arguments, "uninstall the system Flatpak"
                )
            else:
                result = subprocess.run(
                    arguments, check=False, capture_output=True, text=True, timeout=180
                )
                if result.returncode != 0:
                    raise RuntimeError(
                        (result.stderr or result.stdout).strip()
                        or "Could not uninstall the user Flatpak."
                    )
            return f"Uninstalled {app['name']} from the PC."

        snap_root = pathlib.Path("/var/lib/snapd/desktop/applications")
        try:
            app_path.relative_to(snap_root)
        except ValueError:
            pass
        else:
            snap = shutil.which("snap")
            if snap is None:
                raise RuntimeError("The PC's Snap uninstall tool is unavailable.")
            result = subprocess.run(
                [snap, "list"], check=False, capture_output=True, text=True, timeout=15
            )
            if result.returncode != 0:
                raise RuntimeError(
                    result.stderr.strip() or "Could not inspect installed Snap apps."
                )
            installed_snaps = {
                line.split()[0]
                for line in result.stdout.splitlines()[1:]
                if line.split()
            }
            stem = app_path.stem
            candidates = [
                name for name in installed_snaps if stem.startswith(name + "_")
            ]
            if not candidates:
                raise ValueError("The Snap package for this desktop entry was not found.")
            package = max(candidates, key=len)
            cls.run_privileged_desktop_command(
                [snap, "remove", "--purge", "--", package],
                "uninstall the Snap",
            )
            return f"Uninstalled {app['name']} from the PC."

        dpkg_query = shutil.which("dpkg-query")
        apt_get = shutil.which("apt-get")
        if dpkg_query is not None and apt_get is not None:
            package_paths = [app_path]
            try:
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                with app_path.open(encoding="utf-8", errors="replace") as entry:
                    parser.read_file(entry)
                command = shlex.split(parser["Desktop Entry"].get("Exec", ""))
                executable = next(
                    (part for part in command if not part.startswith("%")), ""
                )
                if executable.startswith("/"):
                    package_paths.append(pathlib.Path(executable))
            except (OSError, KeyError, ValueError, configparser.Error):
                pass

            for package_path in package_paths:
                owner = subprocess.run(
                    [dpkg_query, "-S", "--", str(package_path)],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                for line in owner.stdout.splitlines():
                    package = line.split(": ", 1)[0]
                    if not re.fullmatch(
                            r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9][a-z0-9-]*)?",
                            package):
                        continue
                    installed = subprocess.run(
                        [
                            dpkg_query, "-W", "-f=${db:Status-Status}", "--", package,
                        ],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    if installed.returncode != 0 or installed.stdout.strip() != "installed":
                        continue
                    cls.run_privileged_desktop_command(
                        [apt_get, "remove", "--assume-yes", "--", package],
                        "uninstall the Debian package",
                    )
                    return f"Uninstalled {app['name']} from the PC."

        raise ValueError(
            f"{app['name']} was not installed through a supported package manager."
        )

    @staticmethod
    def list_desktop_windows():
        xdotool = shutil.which("xdotool")
        if xdotool is None:
            raise RuntimeError("The PC's xdotool window control tool is not installed.")
        result = subprocess.run(
            [xdotool, "search", "--onlyvisible", "--name", "."],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
            return []
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "Could not list open PC windows.")
        windows = []
        for window_id in result.stdout.splitlines():
            if not window_id.isdigit():
                continue
            process_result = subprocess.run(
                [xdotool, "getwindowpid", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            title_result = subprocess.run(
                [xdotool, "getwindowname", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            process_id = process_result.stdout.strip()
            title = title_result.stdout.strip()
            if (process_result.returncode != 0 or title_result.returncode != 0
                    or not process_id.isdigit() or int(process_id) <= 0 or not title):
                continue
            windows.append({"id": window_id, "title": title})
        return windows

    @classmethod
    def close_desktop_window(cls, request):
        if not isinstance(request, dict):
            raise ValueError("Invalid window close request.")
        window_id = request.get("id")
        if not isinstance(window_id, str) or not window_id.isdigit():
            raise ValueError("Invalid desktop window selection.")
        window = next(
            (item for item in cls.list_desktop_windows() if item["id"] == window_id),
            None,
        )
        if window is None:
            raise ValueError("That window is no longer open.")
        xdotool = shutil.which("xdotool")
        if xdotool is None:
            raise RuntimeError("The PC's xdotool window control tool is not installed.")
        subprocess.run(
            [xdotool, "windowclose", window_id],
            check=True,
            timeout=5,
        )
        return f"Close requested for {window['title']}."

    @staticmethod
    def active_desktop_session():
        session = os.environ.get("XDG_SESSION_ID", "")
        if not re.fullmatch(r"[0-9]+", session):
            result = subprocess.run(
                ["loginctl", "list-sessions", "--no-legend", "--no-pager"],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
            session = next(
                (
                    fields[0] for line in result.stdout.splitlines()
                    if len(fields := line.split()) >= 4
                    and fields[1] == str(os.getuid())
                    and fields[3] == "seat0"
                ),
                "",
            )
        if not re.fullmatch(r"[0-9]+", session):
            raise RuntimeError("Could not identify the active Linux desktop session.")
        return session

    @staticmethod
    def session_property(session, property_name):
        result = subprocess.run(
            [
                "loginctl", "show-session", session,
                f"--property={property_name}", "--value",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.stdout.strip()

    def session_is_locked(self, session):
        return PcRemoteHandler.session_is_locked_for_session(
            session, self.session_property
        )

    @staticmethod
    def get_wake_on_lan_config():
        ip = shutil.which("ip")
        if ip is None:
            raise RuntimeError("The Linux ip network tool is not installed.")
        routes = subprocess.run(
            [ip, "-j", "-4", "route", "show", "default"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        for route in json.loads(routes.stdout):
            interface = route.get("dev", "")
            if (not isinstance(interface, str) or not interface
                    or not pathlib.Path("/sys/class/net", interface, "wireless").exists()):
                continue
            link = subprocess.run(
                [ip, "-j", "link", "show", "dev", interface],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
            links = json.loads(link.stdout)
            if len(links) != 1:
                continue
            mac = links[0].get("address", "").lower()
            if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                continue
            addresses = subprocess.run(
                [ip, "-j", "-4", "address", "show", "dev", interface],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            )
            for item in json.loads(addresses.stdout):
                for address in item.get("addr_info", []):
                    broadcast = address.get("broadcast", "")
                    if re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", broadcast):
                        nmcli = shutil.which("nmcli")
                        if nmcli is not None:
                            profile_result = subprocess.run(
                                [nmcli, "-g", "GENERAL.CONNECTION", "device", "show",
                                 interface],
                                check=True,
                                capture_output=True,
                                text=True,
                                timeout=5,
                            )
                            profile = profile_result.stdout.strip()
                            if not profile or profile == "--":
                                raise RuntimeError(
                                    "The active Wi-Fi connection has no NetworkManager "
                                    "profile to configure for wake."
                                )
                            wake_result = subprocess.run(
                                [nmcli, "-g", "802-11-wireless.wake-on-wlan",
                                 "connection", "show", profile],
                                check=True,
                                capture_output=True,
                                text=True,
                                timeout=5,
                            )
                            try:
                                wake_flags = int(wake_result.stdout.strip(), 0)
                            except ValueError as error:
                                raise RuntimeError(
                                    "Could not verify the Wi-Fi magic-packet setting."
                                ) from error
                            if not wake_flags & 0x8:
                                raise RuntimeError(
                                    "Enable magic-packet Wake-on-WLAN for the active "
                                    "NetworkManager Wi-Fi profile before using Sleep."
                                )
                        return {
                            "interface": interface,
                            "mac": mac,
                            "broadcast": broadcast,
                        }
        raise RuntimeError(
            "Could not find an active Wi-Fi interface and IPv4 broadcast address "
            "for same-network wake."
        )

    @staticmethod
    def session_is_locked_for_session(session, property_reader=None):
        if property_reader is None:
            property_reader = PcRemoteHandler.session_property
        if property_reader(session, "LockedHint").lower() == "yes":
            return True

        screensaver = shutil.which("xfce4-screensaver-command")
        if screensaver is None:
            return False
        result = subprocess.run(
            [screensaver, "--query"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "the screensaver is active" in result.stdout.lower()

    @staticmethod
    def focus_xfce_screensaver(xdotool):
        screensaver = shutil.which("xfce4-screensaver")
        if screensaver is None:
            raise RuntimeError("The XFCE screen-lock process could not be located.")
        search = subprocess.run(
            [xdotool, "search", "--onlyvisible", "--name", "xfce4-screensaver"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if search.returncode != 0:
            raise RuntimeError("Could not find the visible XFCE lock-screen window.")

        candidates = []
        for window_id in search.stdout.splitlines():
            window_id = window_id.strip()
            if not window_id.isdigit():
                continue
            owner = subprocess.run(
                [xdotool, "getwindowpid", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if owner.returncode != 0 or not owner.stdout.strip().isdigit():
                continue
            process_id = owner.stdout.strip()
            try:
                executable = os.readlink(f"/proc/{process_id}/exe")
            except OSError:
                continue
            if os.path.realpath(executable) != os.path.realpath(screensaver):
                continue
            geometry = subprocess.run(
                [xdotool, "getwindowgeometry", "--shell", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if geometry.returncode != 0:
                continue
            dimensions = {}
            for line in geometry.stdout.splitlines():
                match = re.fullmatch(r"(X|Y|WIDTH|HEIGHT)=(-?[0-9]+)", line.strip())
                if match:
                    dimensions[match.group(1)] = int(match.group(2))
            width = dimensions.get("WIDTH", 0)
            height = dimensions.get("HEIGHT", 0)
            area = width * height
            if area > 100:
                candidates.append((area, window_id, process_id))

        if not candidates:
            raise RuntimeError("Could not identify the visible XFCE lock-screen surface.")
        _area, window_id, process_id = max(candidates)
        subprocess.run(
            [xdotool, "windowfocus", window_id],
            check=True,
            capture_output=True,
            timeout=5,
        )
        focused = subprocess.run(
            [xdotool, "getwindowfocus"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.splitlines()
        if not focused or not focused[0].strip().isdigit():
            raise RuntimeError("Could not verify the focused XFCE lock-screen window.")
        if focused[0].strip() != window_id:
            raise RuntimeError("The XFCE lock-screen surface does not own keyboard focus.")
        return window_id, process_id

    @staticmethod
    def focus_xfce_auth_dialog(xdotool, timeout=5):
        helper_paths = (
            shutil.which("xfce4-screensaver-dialog"),
            "/usr/libexec/xfce4-screensaver-dialog",
            "/usr/lib/xfce4/xfce4-screensaver/xfce4-screensaver-dialog",
        )
        helper_paths = {
            os.path.realpath(path) for path in helper_paths
            if path and os.path.isfile(path)
        }
        if not helper_paths:
            raise RuntimeError("The XFCE password-dialog process could not be located.")

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            candidates = {}
            with os.scandir("/proc") as processes:
                for process in processes:
                    if not process.name.isdigit():
                        continue
                    try:
                        executable = os.path.realpath(os.readlink(
                            f"/proc/{process.name}/exe"
                        ))
                    except OSError:
                        continue
                    if executable not in helper_paths:
                        continue

                    search = subprocess.run(
                        [xdotool, "search", "--onlyvisible", "--pid", process.name],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    if search.returncode != 0:
                        continue
                    for window_id in search.stdout.splitlines():
                        window_id = window_id.strip()
                        if not window_id.isdigit():
                            continue
                        owner = subprocess.run(
                            [xdotool, "getwindowpid", window_id],
                            check=False,
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                        if (owner.returncode != 0
                                or owner.stdout.strip() != process.name):
                            continue
                        geometry = subprocess.run(
                            [xdotool, "getwindowgeometry", "--shell", window_id],
                            check=False,
                            capture_output=True,
                            text=True,
                            timeout=5,
                        )
                        if geometry.returncode != 0:
                            continue
                        dimensions = {}
                        for line in geometry.stdout.splitlines():
                            match = re.fullmatch(
                                r"(WIDTH|HEIGHT)=([0-9]+)", line.strip()
                            )
                            if match:
                                dimensions[match.group(1)] = int(match.group(2))
                        area = dimensions.get("WIDTH", 0) * dimensions.get("HEIGHT", 0)
                        if area > 0:
                            candidates.setdefault(process.name, []).append(
                                (area, window_id)
                            )

            if len(candidates) > 1:
                raise RuntimeError(
                    "Multiple XFCE password dialogs are visible; refusing to send input."
                )
            if candidates:
                process_id, windows = next(iter(candidates.items()))
                _area, window_id = max(windows)
                subprocess.run(
                    [xdotool, "windowfocus", window_id],
                    check=True,
                    capture_output=True,
                    timeout=5,
                )
                focused = subprocess.run(
                    [xdotool, "getwindowfocus"],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
                if not focused.isdigit():
                    raise RuntimeError(
                        "Could not verify keyboard focus on XFCE's password dialog."
                    )
                focused_owner = subprocess.run(
                    [xdotool, "getwindowpid", focused],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
                if focused_owner != process_id:
                    raise RuntimeError(
                        "The XFCE password dialog does not own keyboard focus."
                    )
                return window_id, process_id
            time.sleep(0.1)
        raise RuntimeError("Could not focus XFCE's visible password-entry dialog.")

    def perform_unlock(self, request):
        if not isinstance(request, dict):
            raise ValueError("Invalid PC unlock request.")
        password = request.pop("password", None)
        if (not isinstance(password, str) or not password or len(password) > 256
                or any(ord(char) < 32 or ord(char) == 127 for char in password)):
            raise ValueError("Enter a valid PC password of up to 256 characters.")
        print("PC unlock request received.", flush=True)

        address = self.client_address[0]
        now = time.monotonic()
        with self.server.unlock_lock:
            failures, locked_until = self.server.unlock_failures.get(address, (0, 0))
            if now < locked_until:
                return 429, "Unlock is temporarily limited after failed attempts."

        session = self.active_desktop_session()
        if self.session_property(session, "Type").lower() != "x11":
            raise RuntimeError("Phone unlock currently requires an X11 desktop session.")
        if not self.session_is_locked(session):
            print("PC unlock stopped: desktop session is not locked.", flush=True)
            raise RuntimeError("Lock the PC first. The password is sent only to a locked screen.")
        print("PC unlock: locked desktop confirmed.", flush=True)
        xdotool = shutil.which("xdotool")
        xset = shutil.which("xset")
        if xdotool is None or xset is None:
            raise RuntimeError("PC unlock requires xdotool and xset on the PC.")

        subprocess.run(
            [xset, "dpms", "force", "on"],
            check=True,
            capture_output=True,
            timeout=5,
        )
        print("PC unlock: display wake requested.", flush=True)
        time.sleep(1)
        if not self.session_is_locked(session):
            raise RuntimeError("The PC lock screen is no longer active; no password was sent.")

        try:
            window_id, process_id = PcRemoteHandler.focus_xfce_screensaver(xdotool)
            print(
                f"PC unlock: verified XFCE lock surface {window_id} "
                f"(process {process_id}).",
                flush=True,
            )
            subprocess.run(
                [xdotool, "key", "--clearmodifiers", "space"],
                check=True,
                capture_output=True,
                timeout=5,
            )
            window_id, process_id = PcRemoteHandler.focus_xfce_auth_dialog(xdotool)
            print(
                f"PC unlock: focused XFCE password dialog {window_id} "
                f"(process {process_id}).",
                flush=True,
            )
            if not self.session_is_locked(session):
                raise RuntimeError(
                    "The PC lock screen is no longer active; no password was sent."
                )
            subprocess.run(
                [xdotool, "key", "--clearmodifiers", "ctrl+a", "BackSpace"],
                check=True,
                capture_output=True,
                timeout=5,
            )
            subprocess.run(
                [
                    xdotool, "type", "--clearmodifiers", "--delay", "25",
                    "--file", "-",
                ],
                input=password.encode("utf-8"),
                check=True,
                capture_output=True,
                timeout=15,
            )
            print("PC unlock: password submitted to locked screen.", flush=True)
        finally:
            request["password"] = ""
            password = ""
        subprocess.run(
            [xdotool, "key", "--clearmodifiers", "Return"],
            check=True,
            capture_output=True,
            timeout=5,
        )

        for _attempt in range(10):
            time.sleep(0.5)
            if not self.session_is_locked(session):
                with self.server.unlock_lock:
                    self.server.unlock_failures.pop(address, None)
                print("PC unlock succeeded.", flush=True)
                return 200, "Linux unlocked the PC. The password was not saved."
        with self.server.unlock_lock:
            failures, _locked_until = self.server.unlock_failures.get(address, (0, 0))
            failures += 1
            locked_until = time.monotonic() + 300 if failures >= 5 else 0
            self.server.unlock_failures[address] = (failures, locked_until)
        if failures >= 5:
            print("PC unlock failed: lock screen remained active.", flush=True)
            return 429, "Five unlock attempts failed. Try again in five minutes."
        print("PC unlock failed: lock screen remained active.", flush=True)
        return 401, "Linux kept the PC locked. Check the password and keyboard layout."

    @staticmethod
    def perform_action(request):
        if not isinstance(request, dict):
            raise ValueError("Invalid PC action.")
        action = request.get("action")
        if action in ("volume_up", "volume_down"):
            return PcRemoteHandler.adjust_pc_volume(action == "volume_up")
        if action in ("brightness_up", "brightness_down"):
            return PcRemoteHandler.adjust_pc_brightness(action == "brightness_up")
        if action == "wake":
            xset = shutil.which("xset")
            xdotool = shutil.which("xdotool")
            if xset is None or xdotool is None:
                raise RuntimeError(
                    "Waking the PC display requires xset and xdotool on the PC."
                )
            subprocess.run(
                [xset, "dpms", "force", "on"],
                check=True,
                timeout=5,
            )
            subprocess.run(
                [xdotool, "key", "--clearmodifiers", "Shift_L"],
                check=True,
                capture_output=True,
                timeout=5,
            )
            return "PC display awakened. Enter the Linux password at the PC to unlock."
        if action == "lock":
            session = PcRemoteHandler.active_desktop_session()
            subprocess.run(
                ["loginctl", "lock-session", session],
                check=True, timeout=5,
            )
            return "The PC lock screen was requested. Unlock remains controlled by Linux."
        if action == "password-settings":
            terminals = (
                ("xfce4-terminal", ["--disable-server", "--hold", "--command=passwd"]),
                ("x-terminal-emulator", ["-e", "passwd"]),
                ("gnome-terminal", ["--wait", "--", "passwd"]),
            )
            for command, arguments in terminals:
                executable = shutil.which(command)
                if executable:
                    subprocess.Popen(
                        [executable, *arguments],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return (
                        "Opened passwd in a PC terminal. Enter the current and new "
                        "passwords there; they are not sent from the phone."
                    )
            raise RuntimeError(
                "No supported terminal is installed to run passwd on the PC."
            )
        if action in ("suspend", "hibernate", "reboot", "poweroff"):
            subprocess.run(
                ["systemctl", "--no-block", action],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            return f"PC {action} was queued with systemd."
        raise ValueError("Unsupported PC action.")

    @staticmethod
    def adjust_pc_volume(increase):
        pactl = shutil.which("pactl")
        if pactl is None:
            raise RuntimeError(
                "PC volume controls require PulseAudio or PipeWire's pactl utility."
            )
        current = subprocess.run(
            [pactl, "get-sink-volume", "@DEFAULT_SINK@"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        channel_volumes = [
            int(value) for value in re.findall(r"/\s*(\d+)%\s*/", current)
        ]
        if not channel_volumes:
            raise RuntimeError("Could not read the PC's current output volume.")
        delta = 5 if increase else -5
        adjusted = [max(0, min(100, volume + delta)) for volume in channel_volumes]
        if adjusted == channel_volumes:
            limit = "maximum (100%)" if increase else "minimum (0%)"
            return f"PC output volume is already at its {limit}."
        subprocess.run(
            [pactl, "set-sink-volume", "@DEFAULT_SINK@",
             *(f"{volume}%" for volume in adjusted)],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        output_level = round(sum(adjusted) / len(adjusted))
        return f"PC output volume set to {output_level}%."

    @staticmethod
    def adjust_pc_brightness(increase):
        xrandr = shutil.which("xrandr")
        if xrandr is None:
            raise RuntimeError(
                "PC brightness controls require an X11 session with xrandr."
            )
        output = subprocess.run(
            [xrandr, "--verbose"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        connected_outputs = []
        current_output = None
        for line in output.splitlines():
            header = re.match(r"^(\S+)\s+connected\b(.*)$", line)
            if header:
                current_output = {
                    "name": header.group(1),
                    "primary": " primary " in f" {header.group(2)} ",
                    "brightness": None,
                }
                connected_outputs.append(current_output)
                continue
            if current_output is not None:
                brightness = re.match(r"^\s+Brightness:\s*([0-9]+(?:\.[0-9]+)?)\s*$", line)
                if brightness:
                    current_output["brightness"] = float(brightness.group(1))
        usable_outputs = [
            item for item in connected_outputs if item["brightness"] is not None
        ]
        if not usable_outputs:
            raise RuntimeError(
                "Could not read screen brightness from any connected X11 display."
            )
        selected = next(
            (item for item in usable_outputs if item["primary"]),
            usable_outputs[0],
        )
        delta = 0.1 if increase else -0.1
        adjusted = max(0.1, min(1.0, selected["brightness"] + delta))
        if adjusted == selected["brightness"]:
            limit = "maximum (100%)" if increase else "minimum (10%)"
            return f"PC screen brightness is already at its {limit}."
        subprocess.run(
            [xrandr, "--output", selected["name"], "--brightness", f"{adjusted:.2f}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        percent = round(adjusted * 100)
        return f"PC screen brightness set to {percent}% on {selected['name']}."

    @staticmethod
    def poll_passwd_process(child_pid, child_state):
        if child_state[0] is not None:
            return child_state[0]
        try:
            waited_pid, status = os.waitpid(child_pid, os.WNOHANG)
        except ChildProcessError:
            return child_state[0]
        if waited_pid:
            child_state[0] = status
        return child_state[0]

    @staticmethod
    def read_passwd_prompt(
            master_fd, child_pid, child_state, prompts, stage, timeout=15):
        output = bytearray()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            lowered = bytes(output).lower()
            for prompt in prompts:
                if prompt in lowered:
                    return prompt
            if PcRemoteHandler.poll_passwd_process(child_pid, child_state) is not None:
                return None
            readable, _, _ = select.select(
                [master_fd], [], [], min(0.25, deadline - time.monotonic())
            )
            if not readable:
                continue
            try:
                chunk = os.read(master_fd, 4096)
            except OSError:
                return None
            if not chunk:
                return None
            output.extend(chunk)
            if len(output) > 8192:
                del output[:-4096]
        raise RuntimeError(f"Linux password change timed out {stage}.")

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
            if not secrets.compare_digest(new_password, confirmation):
                raise ValueError("The new password entries do not match.")

            passwd = shutil.which("passwd")
            if passwd is None:
                raise RuntimeError("The Linux passwd utility is not installed.")
            print("PC password change: starting Linux passwd.", flush=True)
            child_pid = None
            master_fd = None
            child_state = [None]
            try:
                child_pid, master_fd = pty.fork()
                if child_pid == 0:
                    try:
                        environment = os.environ.copy()
                        environment["LC_ALL"] = "C"
                        environment["LANG"] = "C"
                        os.execve(passwd, [passwd], environment)
                    except OSError:
                        os._exit(127)
                prompt = PcRemoteHandler.read_passwd_prompt(
                    master_fd,
                    child_pid,
                    child_state,
                    (b"current password:", b"new password:"),
                    "waiting for the current-password prompt",
                )
                if prompt == b"current password:":
                    print("PC password change: current-password prompt received.", flush=True)
                    os.write(master_fd, current_password.encode("utf-8") + b"\n")
                    prompt = PcRemoteHandler.read_passwd_prompt(
                        master_fd,
                        child_pid,
                        child_state,
                        (
                            b"new password:",
                            b"current password:",
                            b"authentication failure",
                            b"authentication token manipulation error",
                        ),
                        "checking the current password",
                    )
                    if prompt == b"current password:":
                        raise RuntimeError("Linux rejected the current password.")
                    if prompt in (
                            b"authentication failure",
                            b"authentication token manipulation error"):
                        raise RuntimeError(
                            "Linux rejected the current password. Check it and try again."
                        )
                if prompt != b"new password:":
                    raise RuntimeError(
                        "Linux could not start the password change. Check the current "
                        "password and try again."
                    )

                print("PC password change: new-password prompt received.", flush=True)
                os.write(master_fd, new_password.encode("utf-8") + b"\n")
                prompt = PcRemoteHandler.read_passwd_prompt(
                    master_fd,
                    child_pid,
                    child_state,
                    (
                        b"retype new password:",
                        b"new password:",
                        b"authentication token manipulation error",
                    ),
                    "waiting for the new-password confirmation prompt",
                )
                if prompt == b"new password:":
                    raise RuntimeError(
                        "Linux password policy rejected that password. Choose a stronger one."
                    )
                if prompt != b"retype new password:":
                    raise RuntimeError("Linux could not continue the password change.")

                print("PC password change: confirmation prompt received.", flush=True)
                os.write(master_fd, confirmation.encode("utf-8") + b"\n")
                deadline = time.monotonic() + 60
                completion_output = bytearray()
                while (PcRemoteHandler.poll_passwd_process(child_pid, child_state) is None
                        and time.monotonic() < deadline):
                    readable, _, _ = select.select(
                        [master_fd], [], [], min(0.25, deadline - time.monotonic())
                    )
                    if readable:
                        try:
                            completion_output.extend(os.read(master_fd, 4096))
                        except OSError:
                            if PcRemoteHandler.poll_passwd_process(
                                    child_pid, child_state) is not None:
                                break
                            time.sleep(0.05)
                            continue
                        final_output = bytes(completion_output).lower()
                        if b"retype new password:" in final_output:
                            raise RuntimeError(
                                "Linux asked to confirm the new password again. "
                                "Check that both new-password entries match."
                            )
                        if b"new password:" in final_output:
                            raise RuntimeError(
                                "Linux password policy rejected that password. "
                                "Choose a stronger one."
                            )
                        if (b"authentication token manipulation error" in final_output
                                or b"password unchanged" in final_output):
                            raise RuntimeError(
                                "Linux could not apply the new password. Check the "
                                "current password and Linux password policy."
                            )
                PcRemoteHandler.poll_passwd_process(child_pid, child_state)
                if child_state[0] is None:
                    print(
                        "PC password change: passwd did not finish after confirmation.",
                        flush=True,
                    )
                    raise RuntimeError(
                        "Linux password change timed out while checking the confirmation."
                    )
                final_output = bytes(completion_output).lower()
                if b"retype new password:" in final_output:
                    raise RuntimeError(
                        "Linux asked to confirm the new password again. "
                        "Check that both new-password entries match."
                    )
                if (b"authentication token manipulation error" in final_output
                        or b"password unchanged" in final_output):
                    raise RuntimeError(
                        "Linux could not apply the new password. Check the current "
                        "password and Linux password policy."
                    )
                exit_code = os.waitstatus_to_exitcode(child_state[0])
                if exit_code != 0:
                    print(
                        "PC password change: passwd exited unsuccessfully after confirmation.",
                        flush=True,
                    )
                    raise RuntimeError(
                        "Linux did not change the password. Check the current password "
                        "and your account's password policy."
                    )
                print("PC password change: Linux passwd completed successfully.", flush=True)
                return "Linux changed the account password."
            finally:
                if master_fd is not None:
                    os.close(master_fd)
                if child_pid is not None and child_pid > 0 and child_state[0] is None:
                    try:
                        os.kill(child_pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    deadline = time.monotonic() + 2
                    while (PcRemoteHandler.poll_passwd_process(
                            child_pid, child_state) is None
                            and time.monotonic() < deadline):
                        time.sleep(0.05)
                    if child_state[0] is None:
                        try:
                            os.kill(child_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        try:
                            _waited_pid, child_state[0] = os.waitpid(child_pid, 0)
                        except ChildProcessError:
                            pass
        finally:
            for key in ("current_password", "new_password", "confirm_password"):
                request[key] = ""
            current_password = ""
            new_password = ""
            confirmation = ""

    @staticmethod
    def run_diagnostic(request):
        if not isinstance(request, dict):
            raise ValueError("Invalid diagnostics request.")
        action = request.get("action")
        if action == "system_info":
            details = platform.uname()
            return (
                f"System: {details.system}\n"
                f"Release: {details.release}\n"
                f"Architecture: {details.machine}\n"
                f"Python: {platform.python_version()}"
            )
        if action == "disk_space":
            usage = shutil.disk_usage(pathlib.Path.home())
            gib = 1024 ** 3
            return (
                f"Disk: {pathlib.Path.home()}\n"
                f"Total: {usage.total / gib:.1f} GiB\n"
                f"Used: {usage.used / gib:.1f} GiB\n"
                f"Free: {usage.free / gib:.1f} GiB"
            )
        if action == "network_status":
            ip = shutil.which("ip")
            if ip is None:
                raise RuntimeError("The PC's ip network tool is not installed.")
            addresses = subprocess.run(
                [ip, "-brief", "address"],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
            routes = subprocess.run(
                [ip, "route"],
                check=True,
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
            return f"Interfaces:\n{addresses[:3000]}\n\nRoutes:\n{routes[:2000]}"
        if action == "camrec_status":
            systemctl = shutil.which("systemctl")
            if systemctl is None:
                raise RuntimeError("The systemd service manager is not installed.")
            result = subprocess.run(
                [systemctl, "--user", "is-active", "cam-rec-mirror.service"],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode not in (0, 3):
                raise RuntimeError(
                    result.stderr.strip() or "Could not read AL-LINK service status."
                )
            return f"AL-LINK phone receiver: {result.stdout.strip() or 'inactive'}"
        raise ValueError("That diagnostic action is not available.")


def start_server(pin):
    server = PcRemoteServer(pin)
    threading.Thread(
        target=server.serve_forever,
        name="camrec-pc-remote",
        daemon=True,
    ).start()
    return server
