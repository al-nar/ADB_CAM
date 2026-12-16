#!/usr/bin/env python3
"""Print this PC's existing CAM_REC connection details to the local terminal."""

import ipaddress
import json
import subprocess
import sys

from pc_pairing_qr import print_pairing_qr
from pc_remote import (
    certificate_files,
    get_or_create_fingerprint_alias,
    get_or_create_pin,
)


MIRROR_PORT = 28743
TAILSCALE_NETWORK = ipaddress.ip_network("100.64.0.0/10")


def local_addresses():
    result = subprocess.run(
        ["ip", "-o", "-4", "addr", "show", "scope", "global"],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    addresses = []
    ignored_interfaces = ("docker", "br-", "veth")
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) < 4 or "inet" not in fields:
            continue
        interface = fields[1].rstrip(":")
        if interface == "lo" or interface.startswith(ignored_interfaces):
            continue
        address = fields[fields.index("inet") + 1].split("/", 1)[0]
        parsed = ipaddress.ip_address(address)
        if not parsed.is_loopback and not parsed.is_link_local:
            addresses.append((interface, address))
    return addresses


def tailscale_names():
    try:
        result = subprocess.run(
            ["tailscale", "status", "--json"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    try:
        self_status = json.loads(result.stdout).get("Self", {})
    except json.JSONDecodeError:
        return None, None
    short_name = self_status.get("HostName")
    dns_name = self_status.get("DNSName", "").rstrip(".")
    if not isinstance(short_name, str) or not short_name:
        short_name = None
    if not isinstance(dns_name, str) or not dns_name:
        dns_name = None
    return short_name, dns_name


def main():
    try:
        addresses = local_addresses()
        short_name, dns_name = tailscale_names()
        phone_pin = get_or_create_pin("phone-pairing.pin")
        remote_pin = get_or_create_pin("pc-remote.pin")
        _certificate, _private_key, fingerprint = certificate_files()
        fingerprint_alias = get_or_create_fingerprint_alias(fingerprint)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"Could not read CAM_REC connection details: {error}", file=sys.stderr)
        return 1

    print("CAM_REC connection recovery (keep these details private)")
    print("PC address options (use one reachable from your phone):")
    if addresses:
        for interface, address in addresses:
            print(f"  {address}  ({interface})")
    else:
        print("  No non-loopback IPv4 addresses found.")
    if short_name and dns_name:
        print(f"Short name (Tailscale): {short_name}")
        print(f"Full Tailscale name: {dns_name}")
        print("Use the short name if Tailscale is connected on the phone;")
        print("otherwise use a reachable address above.")
    print("Standby port: 28745")
    print(f"Phone pairing PIN: {phone_pin}")
    print(f"PC remote PIN: {remote_pin}")
    print(f"PC TLS fingerprint code (5 letters): {fingerprint_alias}")
    print(f"PC TLS certificate SHA-256 fingerprint: {fingerprint}")
    print("Enter the address, port, and pairing PIN on Home; use the remote PIN")
    print("and 5-letter code in Screen for PC screen, camera, and location.")
    local_hosts = [
        address for _interface, address in addresses
        if ipaddress.ip_address(address) not in TAILSCALE_NETWORK
    ]
    tailnet_hosts = [
        address for _interface, address in addresses
        if ipaddress.ip_address(address) in TAILSCALE_NETWORK
    ]
    if local_hosts:
        print()
        print_pairing_qr(
            local_hosts[0], MIRROR_PORT, phone_pin, remote_pin, fingerprint,
            label=f"Same-network setup QR for {local_hosts[0]} "
                  "(scan in AL-LINK; keep private):",
        )
    tailnet_host = dns_name or (tailnet_hosts[0] if tailnet_hosts else None)
    if tailnet_host:
        print()
        print_pairing_qr(
            tailnet_host, MIRROR_PORT, phone_pin, remote_pin, fingerprint,
            label=f"Tailscale setup QR for {tailnet_host} "
                  "(scan in AL-LINK; keep private):",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
