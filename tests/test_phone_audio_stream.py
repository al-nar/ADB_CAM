import importlib.util
import os
import pathlib
import socket
import threading
import unittest


MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "phone-audio.py"
SPEC = importlib.util.spec_from_file_location("phone_audio", MODULE_PATH)
phone_audio = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(phone_audio)


class FakeSocket:
    def __init__(self, data):
        self.data = bytearray(data)

    def recv(self, size):
        chunk = self.data[:size]
        del self.data[:size]
        return bytes(chunk)


class PhoneAudioStreamTest(unittest.TestCase):
    def test_accepts_correct_pairing_pin(self):
        connection = FakeSocket(b"CAMREC-AUDIO/1 012345\n")
        self.assertTrue(phone_audio.read_audio_handshake(connection, "012345"))

    def test_rejects_wrong_pairing_pin(self):
        connection = FakeSocket(b"CAMREC-AUDIO/1 999999\n")
        self.assertFalse(phone_audio.read_audio_handshake(connection, "012345"))

    def test_rejects_oversized_handshake(self):
        connection = FakeSocket(b"x" * 66)
        self.assertFalse(phone_audio.read_audio_handshake(connection, "012345"))

    def test_receives_pcm_after_pairing(self):
        fifo = MODULE_PATH.parent / f"tests/.phone-audio-{os.getpid()}.fifo"
        connected_file = fifo.with_suffix(".connected")
        payload = bytes(range(256)) * 4
        received = bytearray()
        errors = []
        os.mkfifo(fifo, 0o600)
        server_socket, client_socket = socket.socketpair()

        def read_fifo():
            try:
                with open(fifo, "rb") as source:
                    received.extend(source.read())
            except OSError as error:
                errors.append(error)

        reader = threading.Thread(target=read_fifo)
        receiver = threading.Thread(
            target=phone_audio.receive_audio,
            args=(server_socket, "012345", str(fifo), str(connected_file)),
        )
        try:
            reader.start()
            receiver.start()
            client_socket.sendall(b"CAMREC-AUDIO/1 012345\n")
            self.assertEqual(client_socket.recv(16), b"OK\n")
            self.assertEqual(client_socket.recv(16), b"START\n")
            client_socket.sendall(payload)
            client_socket.shutdown(socket.SHUT_WR)
            receiver.join(timeout=3)
            reader.join(timeout=3)
            self.assertFalse(receiver.is_alive())
            self.assertFalse(reader.is_alive())
            self.assertFalse(errors)
            self.assertEqual(received, payload)
            self.assertFalse(connected_file.exists())
        finally:
            client_socket.close()
            server_socket.close()
            fifo.unlink(missing_ok=True)
            connected_file.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
