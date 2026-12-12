#!/usr/bin/python3
"""Advertise native laptop readiness as a short-lived shared mDNS TXT record."""
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import sys
import threading
import urllib.request

NAME = '_gc-weekend-ready.local.'
GROUP = ('224.0.0.251', 5353)
TTL = 18
INTERVAL = 5


def seat_code():
    # The kernel boot UUID changes on every boot. It never leaves the machine.
    boot = Path('/proc/sys/kernel/random/boot_id')
    nonce = boot.read_bytes().strip() if boot.is_file() else secrets.token_bytes(16)
    return hashlib.sha256(b'weekend-seat-v1\0' + nonce).hexdigest()[:6].upper()


def packet(code, ttl):
    labels = [part.encode('ascii') for part in NAME.rstrip('.').split('.')]
    owner = b''.join(bytes([len(part)])+part for part in labels) + b'\0'
    text = ('gcwk1-'+code).encode('ascii')
    body = bytes([len(text)])+text
    # Authoritative multicast answer; the shared IN record keeps cache-flush clear.
    return (struct.pack('!6H', 0, 0x8400, 0, 1, 0, 0) + owner +
            struct.pack('!HHIH', 16, 1, ttl, len(body)) + body)


def interfaces():
    ips = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for _, name in socket.if_nameindex():
            # Exclude VPNs, bridges and virtual links: only physically connected stations.
            if not (Path('/sys/class/net')/name/'device').exists():
                continue
            arg = struct.pack('256s', os.fsencode(name)[:15])
            try:
                flags = struct.unpack_from('H', fcntl.ioctl(sock, 0x8913, arg), 16)[0]
                if flags & 0x1001 != 0x1001:  # IFF_UP and IFF_MULTICAST
                    continue
                raw = fcntl.ioctl(sock, 0x8915, arg)[20:24]  # SIOCGIFADDR
            except OSError:
                continue
            ip = ipaddress.IPv4Address(raw)
            if not ip.is_loopback and (ip.is_private or ip.is_link_local):
                ips.append(str(ip))
    return ips


def send(address, code, ttl):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind((address, GROUP[1]))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sock.sendto(packet(code, ttl), GROUP)


def ready():
    try:
        # Build/image status never leaves loopback.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open('http://127.0.0.1:3018/health',timeout=1) as response:
            value = json.loads(response.read(1024))
        return value.get('service') == 'weekend-arcade' and value.get('ready') is True
    except (OSError, ValueError, AttributeError):
        return False


def main():
    code = seat_code()
    if sys.argv[1:]==['--code']:
        print(code); return
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    sent=set()
    while True:
        active = set(interfaces()) if not stop.is_set() and ready() else set()
        for address in sent | active:
            try:
                send(address, code, TTL if address in active else 0)
            except OSError:
                pass  # Wi-Fi can disappear while the interface is being checked.
        sent=active
        if stop.is_set():
            break
        stop.wait(INTERVAL)


if __name__=='__main__':
    main()
