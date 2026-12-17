import io
import unittest
from urllib.parse import parse_qs, urlsplit

from pc_pairing_qr import pairing_qr_image, pairing_uri, print_pairing_qr


class PcPairingQrTest(unittest.TestCase):
    def setUp(self):
        self.host = "cam-rec.example.ts.net"
        self.port = 28743
        self.pairing_pin = "012345"
        self.remote_pin = "987654"
        self.fingerprint = "a" * 64

    def test_pairing_uri_contains_version_and_all_connection_details(self):
        uri = pairing_uri(
            self.host, self.port, self.pairing_pin, self.remote_pin, self.fingerprint
        )
        parsed = urlsplit(uri)

        self.assertEqual((parsed.scheme, parsed.netloc, parsed.path), ("allink", "pair", ""))
        self.assertEqual(parse_qs(parsed.query), {
            "v": ["1"],
            "host": [self.host],
            "port": [str(self.port)],
            "pairing_pin": [self.pairing_pin],
            "remote_pin": [self.remote_pin],
            "fingerprint": [self.fingerprint],
        })

    def test_pairing_uri_rejects_invalid_port_pins_and_fingerprint(self):
        invalid_values = (
            (self.host, 0, self.pairing_pin, self.remote_pin, self.fingerprint),
            (self.host, 28743, "12345", self.remote_pin, self.fingerprint),
            (self.host, 28743, self.pairing_pin, "12345", self.fingerprint),
            (self.host, 28743, self.pairing_pin, self.remote_pin, "not-a-fingerprint"),
            ("invalid host", 28743, self.pairing_pin, self.remote_pin, self.fingerprint),
        )
        for values in invalid_values:
            with self.subTest(values=values), self.assertRaises(ValueError):
                pairing_uri(*values)

    def test_pairing_qr_image_is_rendered(self):
        image = pairing_qr_image(
            self.host, self.port, self.pairing_pin,
            self.remote_pin, self.fingerprint,
        )

        self.assertGreater(image.width, 100)
        self.assertEqual(image.width, image.height)
        self.assertEqual(image.convert("L").getextrema(), (0, 255))

    def test_print_pairing_qr_renders_code_without_printing_secrets(self):
        output = io.StringIO()

        print_pairing_qr(
            self.host, self.port, self.pairing_pin, self.remote_pin,
            self.fingerprint, output=output,
        )

        rendered = output.getvalue()
        self.assertGreater(len(rendered.splitlines()), 20)
        self.assertNotIn(self.pairing_pin, rendered)
        self.assertNotIn(self.remote_pin, rendered)
        self.assertNotIn(self.fingerprint, rendered)

    def test_print_pairing_qr_uses_black_background_on_dark_terminals(self):
        class TerminalBuffer(io.StringIO):
            def isatty(self):
                return True

        output = TerminalBuffer()
        print_pairing_qr(
            self.host, self.port, self.pairing_pin, self.remote_pin,
            self.fingerprint, output=output,
        )

        rendered = output.getvalue()
        self.assertIn("\x1b[48;5;232m", rendered)
        self.assertIn("\x1b[38;5;255m", rendered)


if __name__ == "__main__":
    unittest.main()
