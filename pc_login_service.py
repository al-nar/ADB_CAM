#!/usr/bin/env python3
import argparse
import hashlib
import http.server
import json
import os
import pathlib
import pwd
import re
import secrets
import ssl
import stat
import subprocess
import threading
import time


PORT = 28749
MAX_REQUEST = 4096
LOGIN_ATTEMPTS = 3
LOCKOUT_SECONDS = 300


def read_root_file(directory, name, private=False):
    path = directory / name
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0:
            raise OSError(f"Login service file is not a trusted regular file: {name}")
        if private and metadata.st_mode & 0o077:
            raise OSError(f"Login service file permissions are too broad: {name}")
        with os.fdopen(descriptor, "rb") as source:
            descriptor = -1
            return source.read(16 * 1024 + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def read_login_credentials(directory):
    certificate = read_root_file(directory, "server.crt")
    private_key = read_root_file(directory, "server.key", private=True)
    pin_bytes = read_root_file(directory, "pc-remote.pin", private=True)
    alias_bytes = read_root_file(directory, "pc-remote.alias", private=True)
    if len(certificate) > 16 * 1024 or len(private_key) > 16 * 1024:
        raise OSError("The login service TLS certificate files are oversized.")

    pin = pin_bytes.decode("ascii").strip()
    if not re.fullmatch(r"[0-9]{6}", pin):
        raise ValueError("The PC remote PIN is invalid.")

    alias_parts = alias_bytes.decode("ascii").strip().split()
    if (len(alias_parts) != 2 or not re.fullmatch(r"[a-z]{5}", alias_parts[0])
            or not re.fullmatch(r"[0-9a-f]{64}", alias_parts[1])):
        raise ValueError("The PC fingerprint alias file is invalid.")

    certificate_pem = certificate.decode("ascii")
    certificate_der = ssl.PEM_cert_to_DER_cert(certificate_pem)
    fingerprint = hashlib.sha256(certificate_der).hexdigest()
    alias, alias_fingerprint = alias_parts
    if not secrets.compare_digest(fingerprint, alias_fingerprint):
        raise ValueError("The PC fingerprint alias does not match the TLS certificate.")
    return pin, fingerprint, alias


def trusted_system_program(program):
    paths = {
        "lightdm": ("/usr/sbin/lightdm", "/usr/bin/lightdm"),
        "xdotool": ("/usr/bin/xdotool",),
    }
    for candidate in paths.get(program, ()):
        try:
            path = pathlib.Path(candidate).resolve(strict=True)
            metadata = path.stat()
        except OSError:
            continue
        if (stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
                and not metadata.st_mode & 0o022 and os.access(path, os.X_OK)):
            return str(path)
    return None


class LoginServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, config_dir, host="0.0.0.0"):
        config_dir = pathlib.Path(config_dir)
        if config_dir.is_symlink() or not config_dir.is_dir():
            raise OSError("The startup-login credential folder is unavailable.")
        if config_dir.stat().st_uid != 0 or config_dir.stat().st_mode & 0o077:
            raise OSError("The startup-login credential folder must be root-only.")

        self.pin, self.fingerprint, self.fingerprint_alias = read_login_credentials(
            config_dir
        )
        self.auth_lock = threading.Lock()
        self.auth_failures = {}
        self.login_lock = threading.Lock()
        self.login_attempts = {}
        super().__init__((host, PORT), LoginHandler)

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(
            str(config_dir / "server.crt"), str(config_dir / "server.key")
        )
        self.socket = context.wrap_socket(self.socket, server_side=True)


class LoginHandler(http.server.BaseHTTPRequestHandler):
    server: LoginServer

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
        match = re.fullmatch(r"/v1/fingerprint/([a-z]{5})", self.path)
        if match is None:
            self.send_error(404)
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

    def do_POST(self):
        if self.path != "/v1/login":
            self.send_error(404)
            return
        if not self.authorized():
            return
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() \
                != "application/json":
            self.send_json(415, {"error": "Invalid startup-login request."})
            return
        size_header = self.headers.get("Content-Length", "")
        if not size_header.isdigit() or len(size_header) > 5:
            self.send_json(400, {"error": "Invalid startup-login request size."})
            return
        size = int(size_header)
        if not 0 < size <= MAX_REQUEST:
            self.send_json(413, {"error": "Startup-login request is too large."})
            return
        try:
            body = bytearray(self.rfile.read(size))
            try:
                request = json.loads(body)
            finally:
                body[:] = b"\0" * len(body)
            username = request.get("username") if isinstance(request, dict) else None
            password = request.get("password") if isinstance(request, dict) else None
            username, password_bytes = self.validate_login(username, password)
            try:
                status, message = self.perform_login(username, password_bytes)
            finally:
                password_bytes[:] = b"\0" * len(password_bytes)
                request["password"] = None
                password = None
        except (UnicodeError, json.JSONDecodeError, OSError, TypeError, ValueError,
                subprocess.SubprocessError, RuntimeError) as error:
            self.send_json(400, {"error": str(error)})
            return
        self.send_json(status, {"message": message} if status == 200 else {
            "error": message
        })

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
            if valid:
                self.server.auth_failures.pop(address, None)
            else:
                failures += 1
                self.server.auth_failures[address] = (
                    0 if failures >= 5 else failures,
                    now + LOCKOUT_SECONDS if failures >= 5 else 0,
                )
        if not valid:
            self.send_json(401, {"error": "PC pairing PIN was rejected."})
            return False
        return True

    @staticmethod
    def validate_login(username, password):
        if (not isinstance(username, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", username)):
            raise ValueError("Enter a valid Linux username.")
        try:
            account = pwd.getpwnam(username)
        except KeyError as error:
            raise ValueError("That Linux user account was not found.") from error
        if account.pw_uid == 0:
            raise ValueError("Remote startup login is not available for the root account.")
        if (not isinstance(password, str) or not password
                or len(password.encode("utf-8")) > 256
                or any(ord(char) < 32 or ord(char) == 127 for char in password)):
            raise ValueError("Enter a valid Linux password of up to 256 characters.")
        return username, bytearray(password.encode("utf-8"))

    @staticmethod
    def seat_session():
        active = subprocess.run(
            ["/usr/bin/loginctl", "show-seat", "seat0",
             "--property=ActiveSession", "--value"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if not active:
            return None, None
        details = subprocess.run(
            [
                "/usr/bin/loginctl", "show-session", active,
                "--property=Class", "--property=Name",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.splitlines()
        properties = {}
        for line in details:
            name, separator, value = line.partition("=")
            if separator:
                properties[name] = value
        return properties.get("Class", ""), properties.get("Name", "")

    @staticmethod
    def lightdm_is_active():
        result = subprocess.run(
            ["/usr/bin/systemctl", "is-active", "--quiet", "lightdm.service"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return result.returncode == 0

    @staticmethod
    def run_xdotool(executable, arguments, input_bytes=None, timeout=10):
        environment = os.environ.copy()
        environment["DISPLAY"] = ":0"
        environment["XAUTHORITY"] = "/var/run/lightdm/root/:0"
        return subprocess.run(
            [executable, *arguments],
            input=input_bytes,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            timeout=timeout,
        )

    def allow_login_attempt(self):
        address = self.client_address[0]
        now = time.monotonic()
        with self.server.login_lock:
            failures, locked_until = self.server.login_attempts.get(address, (0, 0))
            if now < locked_until:
                return False
            if locked_until:
                failures = 0
            failures += 1
            self.server.login_attempts[address] = (
                failures,
                now + LOCKOUT_SECONDS if failures >= LOGIN_ATTEMPTS else 0,
            )
        return True

    def perform_login(self, username, password_bytes):
        if not self.allow_login_attempt():
            return 429, "Three startup-login attempts are allowed every five minutes."
        lightdm = trusted_system_program("lightdm")
        xdotool = trusted_system_program("xdotool")
        if lightdm is None or xdotool is None:
            return 503, "Startup login requires LightDM and xdotool on the PC."
        if not self.lightdm_is_active():
            return 503, "LightDM is not active on the PC."

        with self.server.login_lock:
            session_class, _session_name = self.seat_session()
            if session_class != "greeter":
                return 409, "The PC is not waiting at the LightDM login screen."
            self.run_xdotool(xdotool, ["key", "ctrl+a"])
            self.run_xdotool(
                xdotool,
                ["type", "--clearmodifiers", "--delay", "25", "--file", "-"],
                username.encode("utf-8"),
            )
            self.run_xdotool(xdotool, ["key", "Return"])
            time.sleep(0.75)
            session_class, _session_name = self.seat_session()
            if session_class != "greeter":
                return 409, "The LightDM login screen changed before the password was sent."
            self.run_xdotool(
                xdotool,
                ["type", "--clearmodifiers", "--delay", "25", "--file", "-"],
                password_bytes,
                timeout=15,
            )
            self.run_xdotool(xdotool, ["key", "Return"])

            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                session_class, session_name = self.seat_session()
                if session_class == "user":
                    if session_name != username:
                        return 401, "Linux did not accept those login credentials."
                    self.server.login_attempts.pop(self.client_address[0], None)
                    return 200, (
                        "login successful. Wait a moment."
                    )
                if session_class != "greeter":
                    return 503, "Could not verify Login"
                time.sleep(0.5)
            return 401, "Login failed."


def main():
    parser = argparse.ArgumentParser(description="AL-LINK LightDM startup-login service")
    parser.add_argument("--config-dir", required=True)
    args = parser.parse_args()
    server = LoginServer(args.config_dir)
    print(
        f"AL-LINK LightDM startup-login service listening on TCP {PORT}; "
        f"TLS SHA-256 {server.fingerprint}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
