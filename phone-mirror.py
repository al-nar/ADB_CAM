#!/usr/bin/env python3
import argparse
import base64
import http.server
import ipaddress
import pathlib
import secrets
import socket
import subprocess
import sys
import threading


DEFAULT_PORT = 28743
APK_PORT = 28744
PRESENCE_PORT = 28745
TAILSCALE_NETWORK = ipaddress.ip_network("100.64.0.0/10")
APP_NAME = "CAM_REC phone mirror"
APK_NAME = "direct-mirror.apk"


def open_mirror_window(connection, reconnect_acceptor=None):
    from mirror_viewer import show_mirror

    show_mirror(connection, reconnect_acceptor)


def pair_connection(connection, address, pin):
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
            response = b"ERR PIN\n" if handshake.startswith(b"CAMREC/1 ") else b"ERR PROTOCOL\n"
            connection.sendall(response)
            print(f"Rejected an unpaired connection from {address[0]}.")
            return False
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
    try:
        connection.settimeout(10)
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
            connection.sendall(b"ERR PAIRING\n")
            return
        model = base64.b64decode(parts[2], validate=True).decode("utf-8").strip()
        if not model or any(ord(char) < 32 for char in model):
            connection.sendall(b"ERR DEVICE\n")
            return
        connection.sendall(b"OK\n")
        connection.settimeout(20)
        authenticated = True
        print(
            f"Phone connected in standby ({model}) from {address[0]}; "
            "screen sharing is off.",
            flush=True,
        )
        reader = connection.makefile("rb")
        while True:
            if reader.readline(32) != b"PING\n":
                break
            connection.sendall(b"PONG\n")
    except (OSError, UnicodeDecodeError, ValueError) as error:
        if authenticated:
            print(f"Standby connection from {address[0]} ended: {error}", file=sys.stderr)
    finally:
        connection.close()
        if authenticated:
            print(f"Phone disconnected from standby ({address[0]}).", flush=True)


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
    parser = argparse.ArgumentParser(description="Receive a CAM_REC Android screen mirror.")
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

    pin = f"{secrets.randbelow(1_000_000):06d}"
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

    print("CAM_REC direct phone mirror is waiting.")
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
    print(f"Pairing PIN: {pin}")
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
        if apk_server:
            apk_server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())