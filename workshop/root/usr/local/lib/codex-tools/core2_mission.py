"""Core2 FACES games use original ESP32 firmware and a preview of the same game."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

import owned_commands

HELPER = '/usr/local/bin/workshop-core2'


def target_device(state):
    # Records made before the device picker produced Tab5 cartridges.
    if 'gameDevice' not in state:
        return 'tab5'
    return state['gameDevice'] or 'core2-faces'


def scaffold(game, state, log):
    if game.exists():
        if game.is_symlink() or not (game/'.mission-one').is_file() or (game/'.mission-one').read_text() != state['learnerId']:
            raise ValueError('This game folder belongs to a different creation.')
        return game
    game.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=game.parent, prefix='.core2-') as temp:
        staging = Path(temp)/'game'
        staging.mkdir()
        if state.get('weekendEvent'):
            from weekend_native_game import CORE2_STUB
            main = staging/'core2/main'
            main.mkdir(parents=True)
            (main/'game.cpp').write_text(CORE2_STUB)
        else:
            command = [HELPER, 'init', str(staging/'core2')]
            if state['choices'].get('title'):
                command.extend(['--title', state['choices']['title']])
            owned_commands.run(command, check=True, timeout=60, stdout=log, stderr=log)
        manifest = {'id': game.name, 'title':state['choices'].get('title') or 'My game', 'format':'core2-faces-esp32'}
        (staging/'game.json').write_text(json.dumps(manifest, indent=2)+'\n')
        (staging/'.mission-one').write_text(state['learnerId'])
        staging.rename(game)
    return game


def source_hash(game):
    digest = hashlib.sha256(b'core2-faces-esp32\0')
    for path in sorted(game.rglob('*')):
        if path.is_symlink():
            raise ValueError('Game source must use ordinary files.')
        if path.is_file() and path.name not in ('.mission-one', 'design-plan.md', 'README.md'):
            digest.update(path.relative_to(game).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def snapshot_root(directory, build):
    # Rechecking an old Core2 project can produce a new runtime binary from
    # identical source. Both checked binaries must keep their original snapshots.
    if build.get('targetDevice') == 'core2-faces' and build.get('snapshotFormat') == 'firmware-sha256':
        digest = build.get('firmwareSha256')
        if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
            raise ValueError('Check this Core2 game again to save its current firmware.')
        return directory/'firmware'/digest
    return directory


def check(game, build, log, deadline):
    # A cold Xtensa/IDF build may also compile display and board libraries on eMMC.
    remaining = 1800 if deadline is None else min(1800, deadline - time.monotonic())
    if remaining <= 0:
        raise ValueError('The game check timed out.')
    owned_commands.run([HELPER, 'check', str(game/'core2'), '--output', str(build)],
                       cwd=game.parent.parent, stdout=log, stderr=log, check=True, timeout=remaining)
    exe = build/'core2_game_host'
    firmware = build/'core2-firmware.bin'
    if exe.is_symlink() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError('The Core2 game preview is missing.')
    if firmware.is_symlink() or not firmware.is_file() or not firmware.stat().st_size:
        raise ValueError('The Core2 firmware file is missing.')
    return firmware, {
        'firmware':str(firmware), 'firmwareSha256':hashlib.sha256(firmware.read_bytes()).hexdigest(),
        'snapshotFormat':'firmware-sha256',
        'executable':str(exe), 'targetDevice':'core2-faces',
        'captureInputs':{exe.name:hashlib.sha256(exe.read_bytes()).hexdigest()},
        'checks':['native-host-compile','gameplay-rules','FACES-gamepad-input','320x240-framebuffer','original-ESP32-firmware'],
    }
