#!/usr/bin/env python3
"""Add the local five-minute activity to the native Workshop's navigation."""
import argparse
import os
from pathlib import Path
import stat
import tempfile

PAGE = Path('usr/share/codex-desktop/flash/kid/index.html')
ANCHOR = '<span id="kid-user"'
LINK = ('<a id="kid-weekend-arcade" class="kid-brand" href="http://127.0.0.1:3018/" '
        'title="Make a game in five minutes">Weekend Arcade</a>')


def install(root, remove=False):
    page = root / PAGE
    if not page.is_file():
        if remove:
            return
        raise FileNotFoundError(page)
    if page.is_symlink():
        raise ValueError('Expected a regular Workshop home page')
    original = page.read_bytes()
    existing = LINK.encode()
    marker = b'id="kid-weekend-arcade"'
    if original.count(marker) != original.count(existing) or original.count(marker) > 1:
        raise ValueError('Unrecognized Weekend Arcade link in Workshop navigation')
    if remove:
        updated = original.replace(existing, b'')
    else:
        if existing in original:
            return
        if original.count(ANCHOR.encode()) != 1 or b'id="kid-bar"' not in original:
            raise ValueError('Cannot locate native Workshop navigation')
        updated = original.replace(ANCHOR.encode(), existing + ANCHOR.encode(), 1)
    if original == updated:
        return
    metadata = page.stat()
    with tempfile.NamedTemporaryFile(dir=page.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(updated)
            out.flush()
            if os.geteuid() == 0:
                os.fchown(out.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(out.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(out.fileno())
            os.replace(temp, page)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--remove', action='store_true')
    args = parser.parse_args()
    install(args.root, args.remove)
