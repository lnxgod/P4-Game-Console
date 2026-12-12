"""Allocate the Tab5 launcher identity when a Workshop project is first created."""
import hashlib
import json


# Leave the SDK's small sequential IDs, the GC starter IDs (0x4743....),
# and the Tab5 Maker's assigned slots (0x60000000–0x6fffffff) independent.
BASE = 0x20000000
SLOTS = 0x20000000


def name_handheld_files(records):
    """Use the same FAT 8.3 basename for cable installs and Store downloads."""
    cartridge = records[-1]['data']
    if cartridge[:8] != b'P4GAME1\0':
        return
    slot = int.from_bytes(cartridge[32:36], 'little')
    if BASE <= slot < BASE + SLOTS:
        for record in records:
            record['name'] = f"{slot:08X}.{record['kind'].upper()}"


def launcher_id(game, learner_id):
    """Choose a repeatable slot for this project, including offline classrooms."""
    occupied = set()
    for manifest in game.parent.glob('*/game.json'):
        occupied.add(json.loads(manifest.read_text()).get('launcher_id'))
    retired = game.parent / 'retired.json'
    if retired.is_file():
        occupied.update(row['launcher_id'] for row in json.loads(retired.read_text())['games'])

    identity = f'workshop-tab5-v1/{learner_id}/{game.name}'.encode('utf-8')
    first = int.from_bytes(hashlib.sha256(identity).digest()[:4], 'big') % SLOTS
    for distance in range(min(len(occupied) + 1, SLOTS)):
        candidate = BASE + (first + distance) % SLOTS
        if candidate not in occupied:
            return candidate
    raise ValueError('No Workshop launcher IDs remain in this project.')
