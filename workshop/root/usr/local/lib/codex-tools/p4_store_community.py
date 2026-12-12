"""Public game listings and feedback for the workshop Unix-socket broker."""
import hashlib
import re

from p4_store_storage import LISTED_FAMILY, PUBLIC, Conflict, ascii_text, ident


ACTIONS = {'browse_games', 'listing', 'like', 'comments', 'comment', 'remove_comment', 'rename_project'}
PAGE_SIZE = 4
PORTABLE = re.compile(r'[A-Z0-9_-]{1,8}\.P4G')
COLORS = ('Amber', 'Coral', 'Golden', 'Jade', 'Lunar', 'Mint', 'Ocean', 'Ruby',
          'Silver', 'Sky', 'Solar', 'Star', 'Storm', 'Sunny', 'Teal', 'Violet')
ANIMALS = ('Badger', 'Bear', 'Fox', 'Gecko', 'Hawk', 'Heron', 'Koala', 'Lynx',
           'Moth', 'Newt', 'Otter', 'Owl', 'Panda', 'Puffin', 'Ray', 'Wren')


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS game_profiles (
            owner TEXT NOT NULL, project TEXT NOT NULL, display_title TEXT, author TEXT,
            PRIMARY KEY(owner, project));
        CREATE TABLE IF NOT EXISTS game_likes (
            game TEXT NOT NULL, peer TEXT NOT NULL, actor TEXT NOT NULL,
            PRIMARY KEY(game, peer, actor));
        CREATE TABLE IF NOT EXISTS game_comments (
            id TEXT PRIMARY KEY, game TEXT NOT NULL, peer TEXT NOT NULL, actor TEXT NOT NULL,
            author TEXT NOT NULL, text TEXT NOT NULL, removed INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS game_comments_by_game ON game_comments(game,removed);
        CREATE INDEX IF NOT EXISTS game_release_versions ON releases(game,removed,version);
    """)


def public_text(text, maximum):
    value = ascii_text(text, maximum).strip()
    if not value:
        raise ValueError('Enter some text.')
    return value


def maker_name(peer, actor):
    if not actor:
        return {'tab5-maker': 'Tab5 Workshop', 'local': 'Game Workshop'}.get(
            peer, 'Workshop ' + hashlib.sha256(peer.encode()).hexdigest()[:4].upper())
    digest = hashlib.sha256((peer + ':' + ident(actor)).encode()).digest()
    return f'{COLORS[digest[0] % len(COLORS)]} {ANIMALS[digest[1] % len(ANIMALS)]} {digest[2:4].hex().upper()}'


def on_publish(db, peer, project, actor=None, display_title=None):
    if actor or display_title:
        title = public_text(display_title, 32) if display_title is not None else None
        author = maker_name(peer, actor) if actor else None
        # A late retry of an old publish must not undo a subsequent rename.
        db.execute("""INSERT INTO game_profiles(owner,project,display_title,author) VALUES (?,?,?,?)
                      ON CONFLICT(owner,project) DO UPDATE SET
                      author=coalesce(game_profiles.author,excluded.author),
                      display_title=coalesce(game_profiles.display_title,excluded.display_title)""",
                   (peer, project, title, author))


def _listing(db, row, peer, actor):
    profile = db.execute("""SELECT p.display_title, p.author FROM families f LEFT JOIN game_profiles p
                            ON p.owner=f.owner AND p.project=f.project WHERE f.game=?""", (row['game'],)).fetchone()
    count, liked = db.execute("""SELECT count(*),coalesce(max(peer=? AND actor=?),0)
                                 FROM game_likes WHERE game=?""", (peer, actor, row['game'])).fetchone()
    comments = db.execute('SELECT count(*) FROM game_comments WHERE game=? AND removed=0', (row['game'],)).fetchone()[0]
    # Older classroom uploads can carry a long desktop filename. Give the Tab5
    # a stable FAT short name across versions, preserving the signed bytes and IDs.
    name = row['name']
    if not PORTABLE.fullmatch(name):
        name = 'S' + hashlib.sha256(row['package_id'].encode()).hexdigest()[:7].upper() + '.P4G'
    from p4_store_storage import icon_preview
    icon=icon_preview(db,row['share'],row['sha256'])
    return {**{k: row[k] for k in PUBLIC.split(',')}, **({'icon':icon} if icon else {}), 'name': name,
            'display_title': profile['display_title'] or row['title'],
            'author': profile['author'] or maker_name(row['owner'], None),
            'remixable': bool(row['source_slug']), 'likes': count, 'liked': bool(liked), 'comment_count': comments}


def _browse(db, peer, actor, before):
    cutoff = 9223372036854775807
    if before is not None:
        anchor = db.execute('SELECT rowid FROM releases WHERE share=?', (ident(before),)).fetchone()
        if not anchor:
            raise KeyError(before)
        cutoff = anchor[0]
    # Choose the newest visible version before paginating families. Sharing an
    # old revision later never offers it as an upgrade to a newer installation.
    rows = db.execute(f"""SELECT {PUBLIC}, owner,source_slug FROM releases r
                          WHERE r.removed=0 AND r.rowid<? AND {LISTED_FAMILY}
                          AND r.rowid=(SELECT s.rowid FROM releases s WHERE s.game=r.game
                              AND s.removed=0
                              ORDER BY s.version DESC,s.rowid DESC LIMIT 1)
                          ORDER BY r.rowid DESC LIMIT ?""", (cutoff, PAGE_SIZE+1)).fetchall()
    return {'games': [_listing(db, row, peer, actor) for row in rows[:PAGE_SIZE]],
            'next_before': rows[PAGE_SIZE-1]['share'] if len(rows)>PAGE_SIZE else None}


def _comment(row, peer, actor, publisher):
    return {'id': row['id'], 'author': row['author'], 'text': row['text'],
            'can_remove': peer == publisher or (row['peer'] == peer and row['actor'] == actor)}


def request(db, peer, action, body):
    # Listing may populate a legacy icon cache. Acquire the writer reservation
    # before reading to avoid competing deferred read→write upgrades.
    read_only = action == 'comments'
    db.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')
    if action == 'rename_project':
        project, title = ident(body.get('project')), public_text(body.get('title'), 32)
        db.execute("""INSERT INTO game_profiles(owner,project,display_title) VALUES (?,?,?)
                      ON CONFLICT(owner,project) DO UPDATE SET display_title=excluded.display_title""",
                   (peer, project, title))
        return {'project': project, 'title': title}
    actor = ident(body.get('actor'))
    if action == 'browse_games':
        return _browse(db, peer, actor, body.get('before'))
    share = ident(body.get('share'))
    row = db.execute(f'SELECT {PUBLIC},owner,source_slug FROM releases WHERE share=? AND removed=0 AND {LISTED_FAMILY}', (share,)).fetchone()
    if not row:
        raise KeyError(share)
    game = row['game']
    if action == 'like':
        if type(body.get('liked')) is not bool:
            raise ValueError('Choose like or unlike.')
        if body['liked']:
            db.execute('INSERT OR IGNORE INTO game_likes VALUES (?,?,?)', (game, peer, actor))
        else:
            db.execute('DELETE FROM game_likes WHERE game=? AND peer=? AND actor=?', (game, peer, actor))
    if action in ('listing', 'like'):
        return _listing(db, row, peer, actor)
    if action == 'comments':
        ceiling = 9223372036854775807
        if body.get('before') is not None:
            anchor = db.execute('SELECT rowid FROM game_comments WHERE id=? AND game=?',
                                (ident(body['before']), game)).fetchone()
            if not anchor:
                raise KeyError(body['before'])
            ceiling = anchor[0]
        rows = db.execute('SELECT * FROM game_comments WHERE game=? AND removed=0 AND rowid<? ORDER BY rowid DESC LIMIT ?',
                          (game, ceiling, PAGE_SIZE+1)).fetchall()
        return {'comments': [_comment(c, peer, actor, row['owner']) for c in rows[:PAGE_SIZE]],
                'next_before': rows[PAGE_SIZE-1]['id'] if len(rows)>PAGE_SIZE else None}
    comment_id = ident(body.get('id'))
    prior = db.execute('SELECT * FROM game_comments WHERE id=?', (comment_id,)).fetchone()
    if action == 'comment':
        text = public_text(body.get('text'), 120)
        if prior:
            if (prior['game'], prior['peer'], prior['actor'], prior['text']) != (game, peer, actor, text):
                raise Conflict('That comment request was already used.')
            if prior['removed']:
                raise KeyError(comment_id)
        else:
            db.execute('INSERT INTO game_comments(id,game,peer,actor,author,text) VALUES (?,?,?,?,?,?)',
                       (comment_id, game, peer, actor, maker_name(peer, actor), text))
            prior = db.execute('SELECT * FROM game_comments WHERE id=?', (comment_id,)).fetchone()
        return _comment(prior, peer, actor, row['owner'])
    if action == 'remove_comment':
        if not prior or prior['game'] != game:
            raise KeyError(comment_id)
        if not _comment(prior, peer, actor, row['owner'])['can_remove']:
            raise PermissionError('Only the commenter or publishing workshop can remove this comment.')
        db.execute('UPDATE game_comments SET removed=1 WHERE id=?', (comment_id,))
        return {'id': comment_id, 'removed': True}
    raise KeyError(action)
