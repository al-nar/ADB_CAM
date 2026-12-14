#!/usr/bin/env python3
import argparse
import hmac
import os
import pathlib
import socket
import socketserver
import sys
import threading
import time


PORT = 28750
AUTH_LOCK = threading.Lock()
AUTH_FAILURES = {}


def audio_attempt_allowed(address):
    with AUTH_LOCK:
        failures, locked_until = AUTH_FAILURES.get(address, (0, 0.0))
        return time.monotonic() >= locked_until


def record_audio_failure(address):
    now = time.monotonic()
    with AUTH_LOCK:
        failures, locked_until = AUTH_FAILURES.get(address, (0, 0.0))
        failures += 1
        AUTH_FAILURES[address] = (
            0 if failures >= 5 else failures,
            now + 300 if failures >= 5 else locked_until,
        )


def read_audio_handshake(connection, pin):
    line = bytearray()
    while len(line) <= 64:
        char = connection.recv(1)
        if not char:
            return False
        line.extend(char)
        if char == b"\n":
            expected = f"CAMREC-AUDIO/1 {pin}\n".encode("ascii")
            return hmac.compare_digest(bytes(line), expected)
    return False


def receive_audio(connection, pin, fifo, connected_file):
    connection.settimeout(10)
    if not read_audio_handshake(connection, pin):
        connection.sendall(b"ERR AUTH\n")
        return False
    connection.sendall(b"OK\n")
    connection.settimeout(None)
    pathlib.Path(connected_file).write_text("connected\n", encoding="ascii")
    try:
        with open(fifo, "wb", buffering=0) as audio_pipe:
            connection.sendall(b"START\n")
            while True:
                chunk = connection.recv(16_384)
                if not chunk:
                    return True
                audio_pipe.write(chunk)
    except (BrokenPipeError, OSError):
        return True
    finally:
        pathlib.Path(connected_file).unlink(missing_ok=True)


def serve(fifo, connected_file, port):
    try:
        from pc_remote import get_or_create_pin

        pin = get_or_create_pin("phone-pairing.pin")
    except (ImportError, OSError, RuntimeError) as error:
        print(f"Could not load the AL-LINK pairing PIN: {error}", file=sys.stderr)
        return 1

    class AudioServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True
        active_lock = threading.Lock()
        active = False

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            address = self.client_address[0]
            if not audio_attempt_allowed(address):
                return
            with self.server.active_lock:
                if self.server.active:
                    return
                self.server.active = True
            try:
                if receive_audio(self.request, pin, fifo, connected_file):
                    with AUTH_LOCK:
                        AUTH_FAILURES.pop(address, None)
                else:
                    record_audio_failure(address)
            except OSError as error:
                print(f"Phone microphone connection failed: {error}", file=sys.stderr)
            finally:
                with self.server.active_lock:
                    self.server.active = False

    try:
        server = AudioServer(("0.0.0.0", port), Handler)
    except OSError as error:
        print(f"Could not listen for phone microphone audio on TCP {port}: {error}",
              file=sys.stderr)
        return 1
    print(f"Phone microphone listener ready on TCP {port}.", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        pathlib.Path(connected_file).unlink(missing_ok=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Receive AL-LINK phone microphone audio.")
    parser.add_argument("--fifo", required=True, help="FIFO receiving signed 16-bit PCM audio")
    parser.add_argument("--connected-file", required=True)
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if not os.path.exists(args.fifo):
        parser.error("audio FIFO does not exist")
    return serve(args.fifo, args.connected_file, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
