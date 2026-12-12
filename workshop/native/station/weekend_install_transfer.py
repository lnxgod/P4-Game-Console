"""Verify and transfer one checked handheld game in the running console's content protocol."""
from contextlib import closing, redirect_stdout
import hashlib
import io
from pathlib import Path
import secrets
import struct

import core2_flash
import core2_switcher_usb as switcher
import device_send
from device_setup_worker import open_exclusive_port

require = device_send.require


def connection(port):
    return closing(open_exclusive_port(port, switcher.serial_module(), content_only=True))


def core2_inventory(board):
    board.baudrate = 460800
    board.timeout = .1
    board.write_timeout = 2
    switcher.send(board, 'HELLO')
    fields = switcher.response(board, 1).split()
    require(len(fields) == 4 and fields[:2] == ['READY', '1'], 'Open the Core2 Games menu and check the cable.')
    slots, maximum = map(int, fields[2:])
    require(1 <= slots <= 16 and 288 <= maximum <= switcher.MAX_IMAGE, 'This is not a supported Core2 library.')
    games = switcher.installed_games(board)
    require(len(games) <= slots, 'The Core2 library reported inconsistent slots.')
    return slots, maximum, games


def p4_status(board, api):
    board.baudrate = api.IDLE_BAUD
    board.timeout = .05
    board.write_timeout = 2
    session = secrets.randbelow(2**32 - 1) + 1
    api.write_all(board, api.make_usb_drive_request(api.USB_DRIVE_COMMAND_STATUS, False, session, 0))
    answer = api.read_usb_drive_response(api.WireReader(board), timeout=1)
    require((answer['session'], answer['sequence'], answer['command'], answer['result']) ==
            (session, 0, api.USB_DRIVE_COMMAND_STATUS, 0), 'This USB port has not identified a Game Changers Tab5.')
    require(answer['mode'] == 0, 'Leave USB Drive mode on the Tab5 before installing your game.')


def probe(target, port):
    import device_send_worker
    with connection(port) as board:
        if target == 'core2-faces':
            count, _, games = core2_inventory(board)
            return {'freeSlots':count-len(games), 'capacity':count, 'autoEligible':True}
        p4_status(board, device_send_worker.transport())
        return {'autoEligible':True}


def read_p4(board, api, item):
    """Read and verify the current file before authorizing replacement of any bytes."""
    kind = api.UPLOAD_FILE_CLASSES[item['kind']]
    reader = api.WireReader(board)
    wire = api.make_request(api.DIRECTION_DOWNLOAD, kind, item['name'])
    board.baudrate = api.IDLE_BAUD
    try:
        with redirect_stdout(io.StringIO()):
            status, size, digest, chunk = api.negotiate(board, reader, wire, api.DIRECTION_DOWNLOAD, kind, timeout=12)
    except api.TransferError as exc:
        if str(exc) == 'badge rejected request: not-found':
            return None
        raise
    size_limit = 512*1024 if item['kind'] == 'p4g' else 8*1024*1024
    require(status == api.STATUS_OK and 0 < size <= size_limit and 0 < chunk <= api.CHUNK_BYTES,
            'The existing file could not be verified. It was left on the Tab5.')
    data = bytearray()
    sequence = 0
    while len(data) < size:
        frame = reader.frame(api.CHUNK_MAGIC, 16, 15)
        number, length, reserved, crc = struct.unpack_from('<IHHI', frame, 4)
        require(number == sequence and reserved == 0 and 0 < length <= min(chunk, size-len(data)),
                'The Tab5 sent an incomplete game. Its files were preserved.')
        block = reader.exact(length, 15)
        require(api.crc32(block) == crc, 'USB data was interrupted. Reconnect and try again.')
        data.extend(block)
        api.write_all(board, api.make_ack(sequence, api.STATUS_OK))
        sequence += 1
    api.verify_done(reader.frame(api.DONE_MAGIC,41,20),size,digest)
    require(hashlib.sha256(data).digest() == digest,'The game on the Tab5 failed its checksum.')
    (api.validate_p4g_host if item['kind'] == 'p4g' else api.validate_resource_host)(data)
    return bytes(data)


def send_p4(board, api, record, replace):
    # The existing transfer worker verifies every ACK and the remote final SHA. Constrain
    # its packet builder so brand-new names may only be created with no-overwrite semantics.
    import device_send_worker
    from types import SimpleNamespace
    transport = SimpleNamespace(**vars(api))
    def packet(direction, kind, name, size, digest, **options):
        return api.make_request(direction, kind, name, size, digest, replace=replace)
    transport.make_request = packet
    board.baudrate = api.IDLE_BAUD
    with redirect_stdout(io.StringIO()):
        device_send_worker.send_bytes(record, board, transport)


def install_p4(board, records, known, emit, guard):
    import device_send_worker
    api = device_send_worker.validate_records(records)
    p4_status(board, api)
    # Read both before changing either, including the launch cartridge which binds its sidecar.
    previous = [read_p4(board, api, record) for record in records]
    for record, data in zip(records, previous):
        if data is None or data == record['data']:
            continue
        old = hashlib.sha256(data).hexdigest()
        require(known(record['name'], old), 'A different or unrecognized version occupies this Tab5 slot. Its files were preserved.')
        start = 80 if record['kind'] == 'p4g' else 64
        require(data[start:start+48] == record['data'][start:start+48] and
                (record['kind'] != 'p4g' or data[32:36] == record['data'][32:36]),
                'That slot belongs to a different game. Its files were preserved.')
    wrote = False
    for i, (record, data) in enumerate(zip(records,previous)):
        if data == record['data']:
            continue
        guard()
        emit('writing', 20+i*35, 'Sending your checked game to the Tab5…')
        send_p4(board,api,record,replace=data is not None)
        wrote = True
    return records[-1]['sha256'], wrote


def install_core2(board, record, known, emit, guard):
    slots, maximum, games = core2_inventory(board)
    # Only a standalone, signed-SDK switcher app payload can enter this protocol.
    data=record['data']
    require(core2_flash.switcher_app(data),'Rebuild your game for the Core2 Games library.')
    app=core2_flash.regions(data)[-1][1]
    info=record['switcherGame']
    # Older jobs may have staged the unmodified game.json title.
    manifest=switcher.manifest_for(app,info['id'],core2_flash.menu_title(info['title']))
    game_id=manifest['id']
    require(len(app)<=maximum,'This game is too large for the Core2 library.')
    old=games.get(game_id)
    require(old is not None or len(games)<slots,'The Core2 library is full. Remove a game on the handheld, then try again.')
    same = old == (manifest['sha256'],manifest['title'])
    if old and not same:
        require(known(game_id,old[0],old[1]),'A different version occupies this Core2 slot. Its other games were preserved.')
    guard()
    emit('checking' if same else 'writing', 65 if same else 25,
         'Verifying the installed Core2 game…' if same else 'Adding your game to the Core2 library…')
    # BEGIN checks the on-device flash hash before OK EXISTS. When it matches,
    # the switcher sends no DATA or flash writes. END + LIST verify a new version.
    switcher.upload(board,manifest,app)
    return manifest['sha256'], not same
