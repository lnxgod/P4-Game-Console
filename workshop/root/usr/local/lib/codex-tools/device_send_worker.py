#!/usr/bin/env python3
"""Send bounded native game bytes, never firmware, over one reserved connection."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import signal
import sys

import device_send
from device_setup_worker import fresh_request, open_exclusive_port, take_request

TRANSPORT = Path('/usr/share/codex-desktop/repo-support/files/scripts/p4-transfer.py')


def transport():
    spec = importlib.util.spec_from_file_location('workshop_trusted_transfer', TRANSPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_records(records, api=None):
    api = api or transport()
    device_send.require(isinstance(records, list) and [r.get('kind') for r in records] in (['p4g'], ['p4r', 'p4g']),
                        'Send requires one checked cartridge and, if used, its checked resource file.')
    for record in records:
        name, data, kind = record['name'], record['data'], record['kind']
        api.checked_remote_name(name, api.UPLOAD_FILE_CLASSES[kind])
        (api.validate_p4g_host if kind == 'p4g' else api.validate_resource_host)(data)
        device_send.require(len(data) == record['bytes'] and hashlib.sha256(data).hexdigest() == record['sha256'],
                            'The checked game bytes changed. Run its checks again.')
    if len(records) == 2:
        # The formats store the game identifier at different fixed header offsets.
        resource, cartridge = records
        device_send.require(Path(resource['name']).stem == Path(cartridge['name']).stem
                            and resource['data'][64:112].split(b'\0', 1)[0] == cartridge['data'][80:128].split(b'\0', 1)[0],
                            'The resource file belongs to a different game.')
    return api


def send_bytes(record, connection, api):
    """Reuse the reviewed framing and checks; bytes stay immutable after validation."""
    data, kind = record['data'], api.UPLOAD_FILE_CLASSES[record['kind']]
    size, digest = len(data), hashlib.sha256(data).digest()
    request = api.make_request(api.DIRECTION_UPLOAD, kind, record['name'], size, digest, replace=True)
    reader = api.WireReader(connection)
    status, accepted_size, accepted_digest, chunk_bytes = api.negotiate(
        connection, reader, request, api.DIRECTION_UPLOAD, kind, timeout=90.0)
    device_send.require(accepted_size == size and accepted_digest == digest,
                        'The console did not verify the exact selected game. No successful transfer was recorded.')
    if status == api.STATUS_ALREADY_PRESENT:
        return
    device_send.require(status == api.STATUS_OK and 1 <= chunk_bytes <= api.CHUNK_BYTES,
                        'The console rejected the game transfer.')
    import struct
    for sequence, offset in enumerate(range(0, size, chunk_bytes)):
        api.write_all(connection, api.make_chunk(sequence, data[offset:offset+chunk_bytes]))
        acknowledgement = reader.frame(api.ACK_MAGIC, 9, 30.0)
        device_send.require(struct.unpack_from('<I', acknowledgement, 4)[0] == sequence
                            and acknowledgement[8] == api.STATUS_OK, 'The console could not verify a game block. The transfer stopped.')
    api.verify_done(reader.frame(api.DONE_MAGIC, 41, 180.0), size, digest)


def operate(request, emit, serial, api=None):
    fresh_request(request)
    device_send.require(request.get('action') == 'send', 'Unknown game transfer operation.')
    folder = Path(request['folder'])
    device_send.require(folder == device_send.STATE/request['operationId'] and not folder.is_symlink(),
                        'The private game transfer path changed.')
    device_send.require(isinstance(request.get('files'), list) and 1 <= len(request['files']) <= 2,
                        'Send accepts one checked game and its optional resource file.')
    records = []
    for item in request['files']:
        device_send.require(isinstance(item.get('name'), str) and re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,31}\.P4[GR]', item['name']),
                            'The game transfer filename is invalid.')
        data = device_send.read_bounded(folder/item['name'], 512*1024 if item.get('kind') == 'p4g' else 8*1024*1024)
        records.append({**item, 'data': data})
    api = validate_records(records, api)
    device_send.require(device_send.port_identity(request['port']) == request['portIdentity'],
                        'The selected USB console changed. Choose Send my game again for the connected console.')
    emit(phase='sending', percent=5, message='Sending your checked game. Keep the USB cable connected…')
    connection = open_exclusive_port(request['port'], serial, content_only=True)
    try:
        fresh_request(request)
        device_send.require(device_send.port_identity(request['port']) == request['portIdentity'],
                            'The selected USB console changed before transfer. Nothing was sent.')
        connection.write_timeout = 15
        connection.timeout = .02
        connection.reset_input_buffer()
        for index, record in enumerate(records):
            # Transport logs contain diagnostics, not an authenticated success receipt.
            with contextlib.redirect_stdout(io.StringIO()):
                send_bytes(record, connection, api)
            emit(phase='sending', percent=90 if index == len(records)-1 else 50,
                 message='The console verified your game files…')
        emit(phase='complete', percent=100, checksumVerified=True, game=records[-1]['name'], sha256=records[-1]['sha256'],
             message='Your game is on the console and its checksum passed. Open it on the console to play!')
    finally:
        connection.close()


def main():
    request = take_request(sys.argv[1])
    result = Path(request['result'])
    device_send.require(result == device_send.STATE/(request['operationId']+'.json'), 'The game transfer result path changed.')
    def emit(**value):
        temporary = result.with_suffix('.tmp')
        temporary.write_text(json.dumps(value))
        temporary.chmod(0o600)
        temporary.replace(result)
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError('The game transfer timed out. Check its SD card and cable.')))
    signal.alarm(600)
    try:
        import serial
        operate(request, emit, serial)
    except Exception as error:
        emit(phase='failed', message=str(error)[:500] if isinstance(error, (ValueError, TimeoutError)) else
             'The console did not finish the transfer. Check its SD card and USB cable, then choose Send my game again.')
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
