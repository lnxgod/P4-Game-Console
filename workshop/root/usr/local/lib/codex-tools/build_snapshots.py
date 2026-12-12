"""Publish complete game snapshots and preserve originals during restore."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import stat
import uuid


def inventory(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('The saved game folder is missing or linked. Your current game was preserved.')
    result = {}
    for path in sorted(root.rglob('*')):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError('Saved games must contain ordinary files, not linked or special files.')
        data = path.read_bytes()
        result[str(path.relative_to(root))] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return result


def validate(snapshot, learner_id, source_hash, package_name=None):
    """Keep complete legacy snapshots usable; validate new content manifests."""
    snapshot = Path(snapshot)
    if snapshot.is_symlink() or not snapshot.is_dir():
        raise ValueError('The saved version is incomplete. Your current game was preserved.')
    files = inventory(snapshot)
    game = snapshot/'game'
    if not (game/'game.json').is_file() or (game/'.mission-one').read_text() != learner_id:
        raise ValueError('The saved version is incomplete or belongs to another game.')
    if package_name and package_name not in files:
        raise ValueError('The saved version is missing its checked cartridge.')
    manifest = snapshot/'snapshot.json'
    if manifest.exists():
        record = json.loads(manifest.read_text())
        files.pop('snapshot.json', None)
        if (not isinstance(record, dict) or record.get('schema') != 1 or record.get('learnerId') != learner_id
                or record.get('sourceHash') != source_hash or record.get('files') != files):
            raise ValueError('The saved version failed its content check. Your current game was preserved.')
    return game


def publish(directory, game, package, source_hash, learner_id):
    """Final names become visible only after a complete, stable copy validates."""
    directory, game, package = Path(directory), Path(game), Path(package)
    directory.mkdir(parents=True, exist_ok=True)
    snapshot = directory/source_hash
    try:
        validate(snapshot, learner_id, source_hash, package.name)
        return snapshot
    except (OSError, ValueError):
        pass
    temporary = directory/('.'+source_hash+'-'+uuid.uuid4().hex+'.pending')
    temporary.mkdir(mode=0o700)
    try:
        before = inventory(game)
        package_before = hashlib.sha256(package.read_bytes()).hexdigest()
        shutil.copytree(game, temporary/'game')
        shutil.copy2(package, temporary/package.name)
        if inventory(temporary/'game') != before or inventory(game) != before:
            raise ValueError('The game changed while saving its checked version. Run check again.')
        if (hashlib.sha256((temporary/package.name).read_bytes()).hexdigest() != package_before
                or hashlib.sha256(package.read_bytes()).hexdigest() != package_before):
            raise ValueError('The cartridge changed while saving its checked version. Run check again.')
        files = inventory(temporary)
        record = {'schema': 1, 'learnerId': learner_id, 'sourceHash': source_hash, 'files': files}
        (temporary/'snapshot.json').write_text(json.dumps(record, sort_keys=True)+'\n')
        validate(temporary, learner_id, source_hash, package.name)
        if snapshot.exists() or snapshot.is_symlink():
            # Preserve old incomplete bytes for diagnosis; never trust them on retry.
            snapshot.rename(directory/('.'+source_hash+'-'+uuid.uuid4().hex+'.incomplete'))
        temporary.rename(snapshot)
        return snapshot
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


@contextmanager
def replace_game(game, source, backup):
    """Copy before touching live work, and roll back even if live path is absent."""
    game, source, backup = Path(game), Path(source), Path(backup)
    backup.mkdir(parents=True, mode=0o700)
    temporary = backup/'restored-game'
    moved = installed = False
    try:
        expected = inventory(source)
        shutil.copytree(source, temporary)
        if inventory(temporary) != expected or inventory(source) != expected:
            raise ValueError('The saved version changed while restoring. Your current game was preserved.')
        if game.is_symlink():
            raise ValueError('The current game is linked elsewhere; it was preserved.')
        if game.exists():
            game.rename(backup/'game')
            moved = True
        temporary.rename(game)
        installed = True
        yield
    except BaseException:
        if installed and game.exists():
            game.rename(backup/'unsaved-restored-copy')
        if moved and (backup/'game').exists() and not game.exists():
            (backup/'game').rename(game)
        raise
    finally:
        # This UUID directory belongs only to this attempt. Old .restoring files
        # and all original/unsaved copies are retained, never overwritten.
        if temporary.exists():
            shutil.rmtree(temporary)
