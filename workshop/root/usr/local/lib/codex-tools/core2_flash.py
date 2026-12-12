"""Identify native Core2 USB candidates and freeze the current checked learner firmware."""
import hashlib
import json
from pathlib import Path
import re
import stat
import unicodedata

from core2_mission import snapshot_root
from device_send import read_bounded, require

SYS_TTY = Path('/sys/class/tty')
BRIDGES = {('10c4', 'ea60'), ('1a86', '55d4')}
NAME = 'core2-firmware.bin'
LIMIT = 0x110000  # End of the pinned 1 MiB factory application partition.
PARTITION_SHA = 'b9118aa3840f7c042a4dea8dae339d07a6e69f3716102174cc87b18046276295'


def port_identity(port):
    require(isinstance(port, str) and re.fullmatch(r'/dev/tty(?:USB|ACM)\d+', port),
            'Choose a connected little handheld.')
    path = Path(port)
    target = (SYS_TTY/path.name).resolve(strict=True)
    info = path.stat()
    require(stat.S_ISCHR(info.st_mode), 'Reconnect the handheld with its USB data cable.')
    for device in target.parents:
        if not (device/'idVendor').is_file():
            continue
        vendor, product, bus, number = [(device/key).read_text().strip().lower()
                                        for key in ('idVendor', 'idProduct', 'busnum', 'devnum')]
        require((vendor, product) in BRIDGES and bus.isdigit() and number.isdigit(),
                'Choose a supported Core2 USB connection.')
        serial = (device/'serial').read_text().strip() if (device/'serial').is_file() else ''
        identity = [str(target), info.st_rdev, device.stat().st_ino, vendor, product, bus, number, serial]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    raise ValueError('The USB connection could not be identified. Reconnect the handheld.')


def ports():
    result = []
    for tty in sorted(SYS_TTY.glob('tty*')):
        if not re.fullmatch(r'tty(?:USB|ACM)\d+', tty.name):
            continue
        path = '/dev/'+tty.name
        try:
            identity = port_identity(path)
        except (OSError, ValueError):
            continue
        result.append({'port':path, 'label':'USB connection · '+tty.name, 'portIdentity':identity})
    return result


def regions(data):
    require(0x10000+112 < len(data) <= LIMIT, 'Rebuild the little handheld game before flashing it.')
    for start in (0x1000, 0x10000):
        require(data[start] == 0xe9 and data[start+12:start+14] == b'\x00\x00',
                'The game needs a checked original-ESP32 image.')
    require(data[0x10020:0x10024] == bytes.fromhex('3254cdab')
            and (data[0x10050:0x10070].rstrip(b'\0') == b'core2_game' or switcher_app(data))
            and hashlib.sha256(data[0x8000:0x9000]).hexdigest() == PARTITION_SHA,
            'The firmware layout differs from the checked Core2 Workshop recipe.')
    # Preserve the user's NVS/PHY regions at 0x9000..0xffff and storage after the game.
    return ((0x1000,data[0x1000:0x8000]), (0x8000,data[0x8000:0x9000]), (0x10000,data[0x10000:]))


def switcher_app(data):
    return (data[0x10050:0x10070].rstrip(b'\0') == b'core2_switcher_game'
            and data[0x10030:0x10050].rstrip(b'\0') == b'c2sw-v1')


def menu_title(title, *, workshop=False):
    """Fit a display label without changing the checked game, ID or full name."""
    require(isinstance(title, str) and title.strip(), 'This game has no saved title. Check its game file again.')
    # Workshop uses a smaller shared shelf. Preserve exact legacy library
    # labels, including dots and underscores, for installed-version checks.
    limit = 15 if workshop else 31
    if (len(title) <= limit and re.fullmatch(r'[A-Za-z0-9 ._-]+', title)
            and re.search(r'[A-Za-z0-9]', title) and (not workshop or title[0].isalnum())):
        return title
    # Old voice sessions sometimes saved a transcribed hesitation as a
    # comma-separated prefix. A valid installed label has already returned
    # above. Keep names like "Hmm" and words like "Umbrella" intact.
    spoken = re.sub(r'^(?:\s*(?:u+h+m*|u+m+|e+r+m*|h+m+|m{2,}|a+h+|e+h+)\s*,\s*)+',
                    '', title, flags=re.I)
    text = unicodedata.normalize('NFKD', spoken if re.search(r'\w', spoken) else title)
    text = ''.join(c for c in text if not unicodedata.combining(c) and c not in "'’")
    label = re.sub(r'[^A-Za-z0-9._-]+', ' ', text).strip().lstrip('._- ')
    if not label:
        return 'Game ' + hashlib.sha256(title.encode('utf-8', 'replace')).hexdigest()[:6]
    if len(label) > limit:
        # The writer normally supplies a short title. Older games may still
        # have only the full name. Prefer complete words at the USB boundary.
        shorter = re.sub(r'^(?:the|an|a) +', '', label, flags=re.I).lstrip('._- ')
        label = shorter or label
        if len(label) > limit:
            label = label[:limit+1].rpartition(' ')[0] or label[:limit]
    return label


def checked_artifacts(progress):
    state = progress.status()
    progress._require_requested_version(state)
    require(state.get('targetDevice') == 'core2-faces' and state.get('testsCurrent') is True,
            'Build and check this little handheld game before flashing it.')
    build = state.get('build') or {}
    source_hash = build.get('sourceHash')
    require(isinstance(source_hash,str) and re.fullmatch(r'[0-9a-f]{64}', source_hash),
            'Check the game again to save its current version.')
    game = progress.game_dir(state)
    if state.get('weekendEvent'):
        from weekend_native_game import require_authored
        require_authored(game, state)
    output = progress.project/'build-host'/('mission-'+game.name)/NAME
    snapshot = snapshot_root(progress.directory/'mission-builds', build)/source_hash
    require(build.get('targetDevice') == 'core2-faces' and build.get('firmware') == str(output)
            and build.get('snapshot') == str(snapshot), 'The checked firmware belongs to another game.')
    require(output.resolve(strict=True).is_relative_to(progress.project.resolve(strict=True))
            and (snapshot/NAME).resolve(strict=True).is_relative_to(progress.directory.resolve(strict=True)),
            'A checked game file points outside its project.')
    data = read_bounded(output, LIMIT)
    sha = hashlib.sha256(data).hexdigest()
    require(sha == build.get('firmwareSha256') and read_bounded(snapshot/NAME,LIMIT) == data,
            'Your game changed after its check. Check it again before flashing.')
    regions(data)
    record = {'name':NAME,'kind':'core2','data':data,'sha256':sha,'bytes':len(data)}
    if switcher_app(data):
        # game.json is included in sourceHash. Bind this creation's stable ID
        # and title while the same checked source revision is still selected.
        game_info = read_bounded(game/'game.json', 4096)
        require(game_info == read_bounded(snapshot/'game/game.json', 4096),
                'The saved game title changed. Check this little handheld game again.')
        info = json.loads(game_info)
        require(isinstance(info, dict), 'Check this little handheld game again to save its title.')
        record['switcherGame'] = {'id':info.get('id'), 'title':menu_title(info.get('title'))}
    current = progress.read()
    progress.assert_current()
    require(state.get('revision') == current.get('revision') and progress.source_hash(current) == source_hash,
            'The selected game changed. Choose Test game on device again.')
    return state, [record]
