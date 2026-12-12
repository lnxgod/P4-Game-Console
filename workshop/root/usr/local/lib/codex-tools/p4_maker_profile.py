"""Read the existing workshop's explicit remix helper choice without creating state.

This is a local selection gate, not a claim of provider entitlement. The normal
signed-in Codex request still determines whether that account can use the model.
It has no dependency on the optional classroom application or its migrations.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

STATE_DIR = Path('/workspace/P4-Game-Console/.gamechangers')
SMARTER = {'model': 'gpt-6.2-sol', 'effort': 'xhigh'}
ASTRA = {'model': 'gpt-6.2-astra', 'effort': 'high'}


def tab5_astra_settings():
    """Return Astra only for the saved, unlocked, actively selected Studio."""
    path = STATE_DIR / 'missions.sqlite'
    if path.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            rows = db.execute('''SELECT first_game.data, current_game.data, saved_game.data
                FROM progress AS first_game
                JOIN course ON course.id=1 AND course.active=5
                JOIN tutorial_progress AS current_game ON current_game.id=5
                JOIN studio_selection AS selection ON selection.id=1
                JOIN studio_creations AS saved_game ON saved_game.id=selection.active
                WHERE first_game.id=1''').fetchone()
        if not rows or rows[1] != rows[2] or any(not isinstance(x, str) or len(x)>131072 for x in rows):
            return None
        first_game, selected = json.loads(rows[0]), json.loads(rows[1])
        if not isinstance(first_game, dict) or not isinstance(selected, dict) or selected.get('helperMode') != 'astra':
            return None
        chapters = first_game.get('guidedChapters', {})
        if not isinstance(chapters, dict):
            return None
        # Preserve the official read-only legacy chapter-one migration.
        if first_game.get('curriculumVersion') != 2 and first_game.get('playedHash') and first_game.get('missionCompletedAt'):
            chapters.setdefault('1', {'completedAt': first_game['missionCompletedAt']})
        if all(isinstance(chapters.get(str(n)), dict) and bool(chapters[str(n)].get('completedAt')) for n in (1, 2, 3)):
            return dict(ASTRA)
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        pass
    return None
