#!/usr/bin/env python3
"""Build and display a local-only AL-LINK pairing QR code."""

import re
import sys
from urllib.parse import urlencode


PAIRING_SCHEME = "allink"


def pairing_uri(host, mirror_port, pairing_pin, remote_pin, fingerprint):
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise ValueError("Invalid PC address for pairing QR.")
    if not isinstance(mirror_port, int) or not 1 <= mirror_port <= 65535:
        raise ValueError("Invalid PC mirror port for pairing QR.")
    if not re.fullmatch(r"[0-9]{6}", pairing_pin):
        raise ValueError("Invalid PC pairing PIN for pairing QR.")
    if not re.fullmatch(r"[0-9]{6}", remote_pin):
        raise ValueError("Invalid PC remote PIN for pairing QR.")
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("Invalid PC TLS fingerprint for pairing QR.")

    query = urlencode({
        "v": "1",
        "host": host,
        "port": str(mirror_port),
        "pairing_pin": pairing_pin,
        "remote_pin": remote_pin,
        "fingerprint": fingerprint,
    })
    return f"{PAIRING_SCHEME}://pair?{query}"


def pairing_qr_image(host, mirror_port, pairing_pin, remote_pin, fingerprint):
    import qrcode

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=4,
    )
    qr.add_data(pairing_uri(
        host, mirror_port, pairing_pin, remote_pin, fingerprint
    ))
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").get_image()


def print_pairing_qr(
        host, mirror_port, pairing_pin, remote_pin, fingerprint,
        label=None, output=None):
    import qrcode

    if output is None:
        output = sys.stdout
    if label:
        print(label, file=output)
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=4,
    )
    qr.add_data(pairing_uri(
        host, mirror_port, pairing_pin, remote_pin, fingerprint
    ))
    qr.make(fit=True)
    if output.isatty():
        qr.print_ascii(out=output, tty=True)
    else:
        qr.print_ascii(out=output, invert=True)
