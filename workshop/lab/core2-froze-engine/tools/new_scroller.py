#!/usr/bin/env python3
"""Create a self-contained local Core2 side-scroller source kit. Never replace a game."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
EMBEDDED = {}


def sources():
    # sync_workshop.py embeds these files for stations without the lab checkout.
    if EMBEDDED:
        return EMBEDDED
    return {name: (ROOT / folder / name).read_text(encoding='utf-8') for folder, names in (
        ('engine', ('graphics.h', 'scroller.h', 'workshop.h')),
        ('src', ('game.h', 'sprite.h')),
        ('starter', ('course.h', 'art.h', 'font.h', 'game.cpp'))
    ) for name in names}


def create(dest, slug, title):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', slug):
        raise ValueError('Choose a lowercase game ID up to 48 characters using letters, digits and hyphens.')
    if slug == 'gamechangers-super-froze-brothers':
        raise ValueError('Use an ID distinct from the reference game.')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ]{0,14}', title) or title.endswith(' '):
        raise ValueError('Use a launcher title with 1 to 15 letters, digits and spaces.')
    files = sources()
    token = 'cartTitle="Sky Courier"'
    if files['game.cpp'].count(token) != 1:
        raise ValueError('Review the starter title before generating a new game.')
    dest.mkdir(parents=True, exist_ok=False)
    main = dest / 'core2' / 'main'
    main.mkdir(parents=True)
    for name, text in files.items():
        if name == 'game.cpp':
            text = text.replace(token, 'cartTitle=' + json.dumps(title))
        (main / name).write_text(text, encoding='utf-8')
    meta = dict(format='core2-faces-esp32', id=slug, title=title)
    (dest / 'game.json').write_text(json.dumps(meta, indent=2) + '\n')
    print(main / 'game.cpp')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--id', required=True)
    parser.add_argument('--title', required=True)
    args = parser.parse_args()
    try:
        create(args.destination, args.id, args.title)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
