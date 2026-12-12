"""Serve operator-installed Tab5 OTA packages over the existing paired HTTPS API."""
import hashlib
import os
from pathlib import Path
import re
import stat
import struct

TARGET = 'esp32p4-tab5'
MAX_SIZE = 0x7f0000 + 256
DIGEST = re.compile(r'[a-f0-9]{64}')
VERSION = re.compile(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}')


def directory():
    return Path(os.environ.get('P4_TAB5_UPDATE_DIR', '/opt/p4-os-updates'))


def field(data):
    value, sep, padding = data.partition(b'\0')
    if not sep or not value or any(padding) or not all(32 <= n < 127 for n in value):
        raise ValueError('Invalid package metadata.')
    return value.decode('ascii')


def describe(data):
    size = len(data)
    if not 256 < size <= MAX_SIZE or data[:8] != b'P4OSUP1\0':
        raise ValueError('Invalid OTA package.')
    if struct.unpack_from('<6I', data, 8) != (256, size, 256, size-256, 1, 0):
        raise ValueError('Invalid OTA layout.')
    if any(data[176:256]) or data[256] != 0xe9 or field(data[160:176]) != TARGET:
        raise ValueError('Expected a Tab5 firmware image.')
    version = field(data[64:96])
    if not VERSION.fullmatch(version) or hashlib.sha256(memoryview(data)[256:]).digest() != data[32:64]:
        raise ValueError('Invalid firmware version or payload digest.')
    return {'version': version, 'build': field(data[96:160]), 'target': TARGET, 'bytes': size,
            'payload_sha256': data[32:64].hex(), 'sha256': hashlib.sha256(data).hexdigest()}


def read_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('Invalid release file.')
        data = f.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError('Incomplete release file.')
        return data


def device_prefix(owner):
    if owner is None:
        return ''
    if not DIGEST.fullmatch(owner):
        raise ValueError('Invalid paired device identifier.')
    tag = hashlib.sha256(('tab5-os-offer:' + owner).encode('ascii')).hexdigest()
    return 'device-' + tag + '-'


def package(digest, prefix=''):
    if not DIGEST.fullmatch(digest):
        raise ValueError('Invalid release identifier.')
    data = read_file(directory()/(prefix+digest+'.p4u'), MAX_SIZE)
    info = describe(data)
    if info['sha256'] != digest:
        raise ValueError('Package checksum mismatch.')
    return data, info


def current_package(prefix):
    try:
        pointer = read_file(directory()/(prefix+'current'), 65)
    except FileNotFoundError:
        return None
    _, info = package(pointer.decode('ascii').strip(), prefix)
    return info


def version_order(info):
    parts = tuple(int(part) for part in info['version'].split('.'))
    return parts + (0,) * (4-len(parts))


def serve(h, route, *, owner=None):
    prefix = device_prefix(owner)
    if route == 'os/tab5/latest':
        try:
            public = current_package('')
            assigned = current_package(prefix) if prefix else None
            offers = [info for info in (public, assigned) if info is not None]
        except (OSError, ValueError):
            return h.reply(503, {'error': 'The workshop OS release needs repair.'})
        return h.reply(200, {'release': max(offers, key=version_order, default=None)})
    match = re.fullmatch(r'os/tab5/([0-9a-f]{64})\.p4u', route)
    if not match:
        return h.reply(404, {'error': 'Unknown OS release.'})
    try:
        try:
            data, _ = package(match[1])
        except FileNotFoundError:
            if not prefix:
                raise
            data, _ = package(match[1], prefix)
    except FileNotFoundError:
        return h.reply(404, {'error': 'This OS release is unavailable. Check for updates again.'})
    except (OSError, ValueError):
        return h.reply(503, {'error': 'The workshop OS release needs repair.'})
    start = 0
    partial = 'Range' in h.headers
    if partial:
        requested = re.fullmatch(r'bytes=([0-9]{1,8})-', h.headers['Range'])
        if not requested or int(requested[1]) >= len(data):
            return h.reply(416, {'error': 'Invalid release offset.'})
        start = int(requested[1])
    h.send_response(206 if partial else 200)
    h.send_header('Content-Type', 'application/octet-stream')
    h.send_header('Content-Length', str(len(data)-start))
    h.send_header('Accept-Ranges', 'bytes')
    h.send_header('ETag', '"'+match[1]+'"')
    if partial:
        h.send_header('Content-Range', f'bytes {start}-{len(data)-1}/{len(data)}')
    h.end_headers()
    h.wfile.write(memoryview(data)[start:])
