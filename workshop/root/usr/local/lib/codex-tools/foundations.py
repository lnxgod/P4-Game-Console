"""Small native foundations shared by immutable demos and owned game scaffolds."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / 'share/codex-desktop/tutorials/foundations'
IDS = ('side-scroller', 'arcade-shooter', 'falling-blocks', 'paddle-ball', 'track-racer')


def catalog():
    items = json.loads((ROOT / 'catalog.json').read_text())['games']
    if tuple(item['id'] for item in items) != IDS:
        raise ValueError('The foundation catalog needs attention.')
    return items


def foundation(identity):
    if not isinstance(identity, str) or identity not in IDS:
        raise ValueError('Choose a game from the Remix Arcade.')
    return next(item for item in catalog() if item['id'] == identity)


def unlocked(state):
    chapters = (state.get('course') or {}).get('guidedChapters') or []
    return all(any(ch.get('id') == number and ch.get('completed') is True for ch in chapters)
               for number in (1, 2, 3))


def remix_chapters_complete(state):
    chapters = state.get('guidedChapters')
    return isinstance(chapters, dict) and all(
        isinstance(record := chapters.get(str(number)), dict) and bool(record.get('completedAt'))
        for number in (1, 2, 3)
    )


def write_source(game, identity):
    """Caller creates the owned folder under its existing build/selection lock."""
    item = foundation(identity)
    for source, target in (('starter.c', 'src/' + game.name + '.c'),
                           ('rules_test.c', 'tests/rules_test.c')):
        destination = game / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / identity / source).read_bytes().replace(b'@SLUG@', game.name.encode()))
    manifest = json.loads((game / 'game.json').read_text())
    files = ROOT / identity / 'files'
    if files.is_dir():
        shutil.copytree(files, game, dirs_exist_ok=True)
    manifest['assets'] = item.get('assets', 'Original native primitive foundation art; Arimo OFL presentation font')
    for field in ('subtitle', 'accent_rgb565'):
        if field in item:
            manifest[field] = item[field]
    if (game / 'assets/launcher.p4i').is_file():
        manifest['launcher_icon'] = 'assets/launcher.p4i'
    (game / 'game.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (game / 'src/choices.h').write_text('\n'.join([
        '/* Change gameplay tuning constants in the game source. */',
        '#define GAME_TITLE ' + json.dumps(manifest['title']),
        '#define GAME_ID ' + json.dumps(manifest['id']),
        '#define LAUNCHER_ID ' + str(manifest['launcher_id']) + 'U',
        '#define THEME_COLOR 0x0189U', '']))
    (game / 'FOUNDATION.md').write_text('# ' + item['title'] + '\n\n' + item['description'] +
        '\n\n' + item['controls'] + '\n\nTry changing one thing: ' + item['experiment'] +
        '\n\nThis is your copy. Keep its tests, adapt its actual rules to your idea, then run '
        '`workshop-mission check` and play. Never replace an existing game with the original template.\n')
