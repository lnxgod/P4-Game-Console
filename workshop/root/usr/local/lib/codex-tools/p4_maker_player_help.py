"""Bounded player-facing prose from one recorded, verified source snapshot.

Never reads a caller-selected document. Source bytes are hashed for provenance;
only normalized root README control prose can leave this module as inert data.
"""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

MAX_README = 16384
MAX_HELP = 2048
_CONTROL = re.compile(r'\b(?:controls?|steer|D-pad|arrow keys|on-screen|touch(?:screen)?|press|tap|button|keyboard|START|EXIT|DASH)\b', re.I)


def _plain_controls(raw):
    text = raw.decode('utf-8', errors='strict')
    if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
        return None
    paragraphs = []
    current = []
    fenced = False
    def flush():
        if current:
            line = ' '.join(current)
            if _CONTROL.search(line):
                paragraphs.append(line)
            current.clear()
    for original in text.splitlines():
        line = original.strip()
        if line.startswith(('```','~~~')):
            flush(); fenced = not fenced; continue
        if not line:
            flush(); continue
        if (fenced or original.startswith(('    ','\t')) or line.startswith(('#','>','!['))
                or re.search(r'https?://|www\.|<[^>]*>|\]\(', line, re.I)):
            flush(); continue
        line = re.sub(r'^(?:[-*+] |\d+[.)] )', '', line)
        line = line.replace('**','').replace('__','').replace('`','')
        line = ' '.join(unicodedata.normalize('NFKC', line).split())
        if line:
            current.append(line)
    flush()
    result = '\n'.join(paragraphs)
    return result if result and len(result.encode('utf-8')) <= MAX_HELP else None


def load(store, job, source_digest, cartridge_digest, inspect_source):
    """Return bound data or None. Selection/ownership is the caller's domain job."""
    if (not re.fullmatch(r'[a-f0-9]{32}', str(job)) or
            not re.fullmatch(r'[a-f0-9]{64}', str(source_digest)) or
            not re.fullmatch(r'[a-f0-9]{64}', str(cartridge_digest))):
        return None
    try:
        with contextlib.ExitStack() as stack:
            fd = os.open(store, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            for part in ('jobs', job, 'verified-source'):
                fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                stack.callback(os.close, fd)
            game = Path(store)/'jobs'/job/'verified-source'
            manifest = inspect_source(game)
            actual = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            if actual != source_digest or 'README.md' not in manifest:
                return None
            readme_fd = os.open('README.md', os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
            with os.fdopen(readme_fd, 'rb') as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_README:
                    return None
                raw = file.read(MAX_README+1)
            readme_digest = hashlib.sha256(raw).hexdigest()
            if len(raw) > MAX_README or readme_digest != manifest['README.md']:
                return None
            text = _plain_controls(raw)
            if text is None:
                return None
            return {'job':job, 'source_sha256':source_digest,
                    'cartridge_sha256':cartridge_digest, 'readme_sha256':readme_digest,
                    'text':text}
    except (OSError, ValueError, UnicodeError, TypeError):
        return None
