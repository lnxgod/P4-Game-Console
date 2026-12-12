"""Play packaged native demos without selecting or editing a learner's game."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

from foundations import catalog, foundation, remix_chapters_complete
from workshop_preview import Preview, identity

BUNDLES = Path('/usr/lib/gamechangers/arcade')


class Arcade(Preview):
    # Reuse Preview's lock and exact-process close operation. One display slot
    # is shared, but demo bookkeeping never enters mission progress or play credit.
    def __init__(self, progress):
        super().__init__(progress)
        self.record = progress.directory / 'arcade-process.json'

    def binary(self, game_id):
        foundation(game_id)
        return BUNDLES / game_id / 'p4_game_host'

    def current(self):
        try:
            saved = json.loads(self.record.read_text())
            if not isinstance(saved, dict):
                return None
            pid = saved.get('pid')
            if type(pid) is not int or pid <= 1:
                return None
            actual = identity(pid)
            if not actual or any(actual[k] != saved.get(k) for k in ('pid', 'start', 'executable')):
                return None
            if actual['executable'] != str(self.binary(saved.get('gameId')).resolve()):
                return None
            return actual
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _manifest(self):
        try:
            value = json.loads((BUNDLES / 'manifest.json').read_text())
            if not isinstance(value, dict) or value.get('schemaVersion') != 1:
                return {}
            return value['games'] if isinstance(value.get('games'), dict) else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def status(self):
        manifest = self._manifest()
        with self.locked():
            opened = self.current() is not None
            game_id = json.loads(self.record.read_text())['gameId'] if opened else None
        with self.progress.connect() as con:
            remix_unlocked = remix_chapters_complete(self.progress._record(con, 1))
        return {'games': [{**item, 'available': item['id'] in manifest and (BUNDLES/item['id']/'p4_game_host').is_file()}
                          for item in catalog()], 'open': opened, 'gameId': game_id,
                # Demo polling needs earned chapters, not a source rehash or
                # mission-build recovery. Keep this read path free of mutations.
                'remixUnlocked': remix_unlocked}

    def open(self, game_id):
        binary = self.binary(game_id)
        with self.locked():
            from weekend_preview import other_preview
            preview = Preview(self.progress)
            if preview.current() or other_preview(preview):
                raise ValueError('Close your own game before playing an arcade game.')
            entry = self._manifest().get(game_id, {})
            if not isinstance(entry, dict) or not binary.is_file() or hashlib.sha256(binary.read_bytes()).hexdigest() != entry.get('sha256'):
                raise ValueError('This arcade game is not installed or needs repair. Your game is saved.')
            actual = self.current()
            if actual:
                if json.loads(self.record.read_text())['gameId'] == game_id:
                    return {'opened': True, 'alreadyOpen': True}
                self._close_locked(actual)
            from quick_build import environment
            working = self.progress.directory / 'arcade-play'
            working.mkdir(exist_ok=True)
            with (working / 'play.log').open('a') as log:
                process = subprocess.Popen([str(binary)], cwd=working,
                    env={**environment(), 'SDL_VIDEODRIVER': 'x11', 'SDL_AUDIODRIVER': 'pulseaudio',
                         'SDL_SHUTDOWN_DBUS_ON_QUIT': '1', 'P4_PREVIEW_FIT_TO_WINDOW': '1'},
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            try:
                process.wait(timeout=.7)
            except subprocess.TimeoutExpired:
                actual = identity(process.pid)
                if actual:
                    temporary = self.record.with_suffix('.new')
                    temporary.write_text(json.dumps({**actual, 'gameId': game_id}))
                    os.chmod(temporary, 0o600)
                    temporary.replace(self.record)
                    return {'opened': True}
            raise ValueError('The arcade game could not open. Your own game is still saved.')
