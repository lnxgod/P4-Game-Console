"""Install one opt-in host-presentation change only on the pinned unedited source."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile

BASE_SHA256='749d0439cc5ed0cbb88194202406236558b7ac9fd816f128ca09568b71aeeba2'
OLD='SDL_LOGICAL_PRESENTATION_INTEGER_SCALE))'
NEW='''/* Desktop preview only: preserve the native surface and input units. */
            (SDL_getenv("P4_PREVIEW_FIT_TO_WINDOW") != NULL &&
             SDL_strcmp(SDL_getenv("P4_PREVIEW_FIT_TO_WINDOW"), "1") == 0)
                ? SDL_LOGICAL_PRESENTATION_LETTERBOX
                : SDL_LOGICAL_PRESENTATION_INTEGER_SCALE))'''

def install(project, expected=BASE_SHA256):
    path=Path(project)/'tools/p4-game-host/play_game.c'
    if path.is_symlink(): return 'preserved-user-source'
    if not path.is_file():return 'no-host-source'
    source=path.read_bytes()
    if NEW.encode() in source:return 'already-installed'
    if hashlib.sha256(source).hexdigest()!=expected or source.count(OLD.encode())!=1:
        return 'preserved-user-source'
    updated=source.replace(OLD.encode(),NEW.encode(),1)
    fd,name=tempfile.mkstemp(prefix='.preview-fit-',dir=path.parent)
    temporary=Path(name)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(updated);out.flush();os.fsync(out.fileno())
        metadata=path.stat()
        os.chmod(temporary,metadata.st_mode&0o777)
        if os.geteuid()==0:os.chown(temporary,metadata.st_uid,metadata.st_gid)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return 'installed'
if __name__=='__main__':
    if os.environ.get('CODEX_WORKSHOP_LAB')=='true':
        print('Workshop preview fit: '+install(Path(sys.argv[1]) if len(sys.argv)>1 else Path('/workspace/P4-Game-Console')))
