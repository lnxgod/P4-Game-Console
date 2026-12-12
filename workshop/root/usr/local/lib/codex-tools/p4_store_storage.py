"""Trusted community broker storage. Public release and source bytes commit together."""
import base64
import binascii
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import secrets
import sqlite3

PUBLIC = 'share,game,title,description,version,sha256,bytes,name,package_id,launcher_id'
# Publisher withdrawal remains independent of the instructor's family-wide hold.
LISTED_FAMILY = 'game NOT IN (SELECT game FROM instructor_hidden_games)'
MAX_SOURCE = 16*1024*1024
MAX_CART = 512*1024
ID = re.compile(r'[0-9a-f]{32}')
CARTRIDGE_NAME = re.compile(r'[A-Z0-9_-]{1,40}\.P4G')
PACKAGE_ID = re.compile(r'org\.p4console\.[a-z0-9_-]{1,32}')


class Conflict(Exception):
    pass


def ident(value):
    if not isinstance(value,str) or not ID.fullmatch(value):
        raise ValueError('Invalid identifier.')
    return value


def ascii_text(value, limit, *, allow_empty=False):
    if (not isinstance(value,str) or len(value)>limit or (not value and not allow_empty)
            or any(not 32<=ord(c)<127 for c in value)):
        raise ValueError('Invalid public text.')
    return value


def digest(value):
    return hashlib.sha256(value).hexdigest()


def decode(value, maximum):
    if not isinstance(value,str) or len(value) > ((maximum+2)//3)*4:
        raise ValueError('Invalid bundle size.')
    try:
        raw=base64.b64decode(value,validate=True)
    except (ValueError,binascii.Error):
        raise ValueError('Invalid bundle encoding.') from None
    if len(raw)>maximum:
        raise ValueError('Invalid bundle size.')
    return raw


def cartridge_identity(data):
    """Read the identity of a byte-for-byte Workshop cartridge."""
    if (not 256 < len(data) <= MAX_CART or data[:8] != b'P4GAME1\0'
            or int.from_bytes(data[12:16], 'little') != len(data)
            or data[48:80] != hashlib.sha256(data[256:]).digest()):
        raise Conflict('The release cartridge did not verify.')
    try:
        package_id = data[80:128].split(b'\0', 1)[0].decode('ascii')
        title = ascii_text(data[128:144].split(b'\0', 1)[0].decode('ascii'), 15)
    except ValueError:
        raise Conflict('The cartridge title or package ID is invalid.') from None
    launcher_id = int.from_bytes(data[32:36], 'little')
    if not PACKAGE_ID.fullmatch(package_id) or not launcher_id:
        raise Conflict('The cartridge package ID or launcher ID is invalid.')
    return title, package_id, launcher_id


def check_bundle(p):
    title=ascii_text(p.get('title'),15)
    slug=p.get('source_slug')
    if not isinstance(slug,str) or not re.fullmatch('m[0-9a-f]{7}',slug):
        raise ValueError('Invalid game identity.')
    launcher=0x60000000 + int(slug[1:],16)
    package_id='org.p4console.'+slug
    if p.get('launcher_id')!=launcher or p.get('name')!=slug.upper()+'.P4G':
        raise ValueError('Invalid cartridge identity.')
    data=decode(p.get('cartridge'),MAX_CART)
    if (len(data)<=256 or data[:8]!=b'P4GAME1\0' or int.from_bytes(data[12:16],'little')!=len(data)
        or int.from_bytes(data[32:36],'little')!=launcher or data[48:80]!=hashlib.sha256(data[256:]).digest()
        or data[80:128].split(b'\0',1)[0]!=package_id.encode() or data[128:144].split(b'\0',1)[0]!=title.encode()
        or digest(data)!=p.get('sha256')):
        raise Conflict('The release cartridge did not verify.')
    encoded=p.get('files')
    if not isinstance(encoded,dict) or not 1<=len(encoded)<=512:
        raise ValueError('Invalid source file list.')
    files={}
    total=0
    for name,value in encoded.items():
        if not isinstance(name,str) or not 0<len(name)<=512 or '\\' in name:
            raise ValueError('Invalid source path.')
        parts=name.split('/')
        if any(not part or part.startswith('.') or not part.isprintable() or ':' in part for part in parts):
            raise ValueError('Invalid source path.')
        raw=decode(value,MAX_SOURCE-total)
        total+=len(raw)
        files[name]=raw
    for name in files:
        if any(str(parent) in files for parent in PurePosixPath(name).parents):
            raise ValueError('Overlapping source paths.')
    file_hashes={name:digest(raw) for name,raw in files.items()}
    source_digest=digest(json.dumps(file_hashes,sort_keys=True,separators=(',',':')).encode())
    if source_digest!=p.get('source_digest'):
        raise Conflict('The release source did not verify.')
    manifest=json.loads(files.get('game.json',b'{}'))
    if not isinstance(manifest,dict) or any(manifest.get(k)!=v for k,v in {
            'title':title,'component':slug,'entry_symbol':'p4_'+slug+'_game',
            'package_file':p['name'],'id':package_id,'launcher_id':launcher}.items()):
        raise Conflict('The release source identity differs from its cartridge.')
    version=p.get('version')
    if type(version) is not int or version<1 or version>2147483647:
        raise ValueError('Invalid release version.')
    return data,files


@contextmanager
def db_at(root):
    with closing(sqlite3.connect(Path(root)/'catalog.sqlite3',timeout=15)) as db, db:
        db.row_factory=sqlite3.Row
        yield db


def initialize(root):
    with db_at(root) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS families(game TEXT PRIMARY KEY,owner TEXT NOT NULL,project TEXT NOT NULL,UNIQUE(owner,project));
        CREATE TABLE IF NOT EXISTS instructor_hidden_games(game TEXT PRIMARY KEY NOT NULL);
        CREATE TABLE IF NOT EXISTS withdrawn_projects(owner TEXT NOT NULL,project TEXT NOT NULL,PRIMARY KEY(owner,project));
        CREATE TABLE IF NOT EXISTS releases(share TEXT PRIMARY KEY,game TEXT NOT NULL,owner TEXT NOT NULL,job TEXT NOT NULL,
        title TEXT NOT NULL, description TEXT NOT NULL,version INTEGER NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,
        name TEXT NOT NULL,package_id TEXT NOT NULL,launcher_id INTEGER NOT NULL,source_slug TEXT NOT NULL,source_digest TEXT NOT NULL,
        removed INTEGER NOT NULL DEFAULT 0,cartridge BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS catalog_game ON releases(game);
        CREATE TABLE IF NOT EXISTS release_icons (share TEXT PRIMARY KEY, sha256 TEXT NOT NULL, version INTEGER NOT NULL, icon BLOB);
        CREATE TABLE IF NOT EXISTS sources(share TEXT NOT NULL,path TEXT NOT NULL,data BLOB NOT NULL,PRIMARY KEY(share,path));
        """)
        # Existing P4 clients read releases directly. Browser recipes have their own
        # table and never appear in a cartridge query, including on older software.
        db.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS browser_releases(
            share TEXT PRIMARY KEY,game TEXT NOT NULL,owner TEXT NOT NULL,title TEXT NOT NULL,
            description TEXT NOT NULL,version INTEGER NOT NULL,sha256 TEXT NOT NULL,bytes INTEGER NOT NULL,
            removed INTEGER NOT NULL DEFAULT 0,recipe BLOB NOT NULL,UNIQUE(game,version));
        CREATE TABLE IF NOT EXISTS workshop_release_order(share TEXT NOT NULL UNIQUE);
        INSERT OR IGNORE INTO workshop_release_order SELECT share FROM releases ORDER BY rowid;
        CREATE TRIGGER IF NOT EXISTS workshop_order_cartridge AFTER INSERT ON releases
            BEGIN INSERT INTO workshop_release_order VALUES (new.share); END;
        CREATE TRIGGER IF NOT EXISTS workshop_order_browser AFTER INSERT ON browser_releases
            BEGIN INSERT INTO workshop_release_order VALUES (new.share); END;
        CREATE VIEW IF NOT EXISTS workshop_releases AS
            SELECT o.rowid AS position,r.share,r.game,r.owner,r.title,r.description,r.version,
                   r.sha256,r.bytes,r.name,r.package_id,r.launcher_id,r.removed,'tab5' AS platform
            FROM releases r JOIN workshop_release_order o USING(share)
            UNION ALL
            SELECT o.rowid,r.share,r.game,r.owner,r.title,r.description,r.version,r.sha256,r.bytes,
                   'arcade.json','',0,r.removed,'browser'
            FROM browser_releases r JOIN workshop_release_order o USING(share);
        COMMIT;
        """)
        import p4_store_community
        p4_store_community.initialize(db)


def publish(db,owner,p,*,cartridge_only=False):
    share,project,job=(ident(p.get(k)) for k in ('share','project','job'))
    description=ascii_text(p.get('description'),160,allow_empty=True)
    if cartridge_only:
        if set(p) != {'share','project','job','description','cartridge','sha256','name'}:
            raise ValueError('Only the checked cartridge can be shared here.')
        data=decode(p.get('cartridge'),MAX_CART)
        title,package_id,launcher_id=cartridge_identity(data)
        if (int.from_bytes(data[8:12], 'little') != 256 or int.from_bytes(data[16:20], 'little') != 256
                or int.from_bytes(data[20:24], 'little') != len(data)-256 or data[256:263] != b'\x7fELF\x01\x01\x01'):
            raise Conflict('Use a checked Tab5 game with a standalone ELF cartridge.')
        if not isinstance(p['name'],str) or not CARTRIDGE_NAME.fullmatch(p['name']) or digest(data)!=p['sha256']:
            raise Conflict('The checked cartridge name or checksum did not verify.')
        files,source_slug,source_digest={},'',''
    else:
        data,files=check_bundle(p)
        title,source_slug,source_digest=p['title'],p['source_slug'],p['source_digest']
        package_id,launcher_id='org.p4console.'+source_slug,p['launcher_id']
    db.execute('BEGIN IMMEDIATE')
    # Serialize with project withdrawal, including a project with no shares yet.
    # A client may already have encoded a release before its private removal.
    if db.execute('SELECT 1 FROM withdrawn_projects WHERE owner=? AND project=?',(owner,project)).fetchone():
        raise Conflict('This project has been withdrawn from the community store.')
    if db.execute('SELECT 1 FROM browser_releases WHERE share=? OR game IN (SELECT game FROM families WHERE owner=? AND project=?)',
                  (share,owner,project)).fetchone():
        raise Conflict('This project or share ID already belongs to a browser game.')
    prior=db.execute('SELECT releases.*,families.project FROM releases JOIN families USING(game) WHERE share=?',(share,)).fetchone()
    if prior:
        if prior['owner']!=owner:
            raise Conflict('This share ID is already in use.')
        fields=('project','job','description','sha256','name') + (() if cartridge_only else ('version',))
        if prior['removed'] or prior['source_digest']!=source_digest or any(prior[k]!=p[k] for k in fields):
            raise Conflict('This share ID has already been used.')
    else:
        family=db.execute('SELECT game FROM families WHERE owner=? AND project=?',(owner,project)).fetchone()
        game=family[0] if family else secrets.token_hex(16)
        if not family:
            db.execute('INSERT INTO families VALUES (?,?,?)',(game,owner,project))
        version = (db.execute('SELECT coalesce(max(version),0)+1 FROM releases WHERE game=?',(game,)).fetchone()[0]
                   if cartridge_only else p['version'])
        db.execute('INSERT INTO releases VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)',
                   (share,game,owner,job,title,description,version,p['sha256'],len(data),p['name'],
                    package_id,launcher_id,source_slug,source_digest,data))
        db.executemany('INSERT INTO sources VALUES (?,?,?)',((share,k,v) for k,v in files.items()))
    # Cache the optional artwork at publication; NULL also caches absence.
    icon_preview(db, share, p['sha256'], data)
    if not cartridge_only:
        import p4_store_community
        p4_store_community.on_publish(db,owner,project,p.get('actor'),p.get('display_title'))
    return dict(db.execute('SELECT '+PUBLIC+' FROM releases WHERE share=?',(share,)).fetchone())


def publish_browser(db, owner, p):
    from workshop_browser_game import checked_bytes
    if set(p) != {'share','project','description','recipe'}:
        raise ValueError('Choose a saved Workshop arcade game.')
    share,project = ident(p['share']),ident(p['project'])
    description = ascii_text(p['description'],160,allow_empty=True)
    raw = checked_bytes(p['recipe'])
    checksum = digest(raw)
    db.execute('BEGIN IMMEDIATE')
    if db.execute('SELECT 1 FROM withdrawn_projects WHERE owner=? AND project=?',(owner,project)).fetchone():
        raise Conflict('This project has been withdrawn from the community store.')
    prior = db.execute('SELECT r.*, f.project FROM workshop_releases r JOIN families f USING(game) WHERE share=?',
                       (share,)).fetchone()
    if prior:
        if (prior['platform']!='browser' or prior['owner']!=owner or prior['project']!=project or
                prior['removed'] or prior['sha256']!=checksum or prior['description']!=description):
            raise Conflict('This share ID has already been used.')
    else:
        family = db.execute('SELECT game FROM families WHERE owner=? AND project=?',(owner,project)).fetchone()
        game = family[0] if family else secrets.token_hex(16)
        if family:
            if db.execute('SELECT 1 FROM releases WHERE game=? LIMIT 1',(game,)).fetchone():
                raise Conflict('That project belongs to a cartridge game.')
        else:
            db.execute('INSERT INTO families VALUES (?,?,?)',(game,owner,project))
        version = db.execute('SELECT coalesce(max(version),0)+1 FROM browser_releases WHERE game=?',(game,)).fetchone()[0]
        db.execute('INSERT INTO browser_releases VALUES (?,?,?,?,?,?,?,?,0,?)',
                   (share,game,owner,p['recipe']['title'],description,version,checksum,len(raw),raw))
    return dict(db.execute('SELECT '+PUBLIC+',platform FROM workshop_releases WHERE share=?',(share,)).fetchone())


def browser_recipe(db, share):
    from workshop_browser_game import checked_bytes
    row = db.execute('SELECT recipe,bytes,sha256 FROM browser_releases WHERE share=? AND removed=0 AND '+LISTED_FAMILY,
                     (ident(share),)).fetchone()
    if not row:
        raise KeyError(share)
    raw = row['recipe']
    if len(raw)!=row['bytes'] or digest(raw)!=row['sha256']:
        raise Conflict('The shared game failed verification.')
    recipe = json.loads(raw)
    if checked_bytes(recipe)!=raw:
        raise Conflict('The shared game failed verification.')
    return {'recipe':recipe,'sha256':row['sha256']}


def icon_preview(db, share, sha256, data=None):
    """Lazy cache for old releases; never select their whole cart on a cache hit."""
    import p4_store_icons
    cached=db.execute('SELECT sha256,version,icon FROM release_icons WHERE share=?',(share,)).fetchone()
    if cached and cached['sha256']==sha256 and cached['version']==p4_store_icons.VERSION:
        raw=cached['icon']
        return base64.b64encode(raw).decode('ascii') if raw is not None and len(raw)==p4_store_icons.ICON_BYTES else None
    if data is None:
        found=db.execute('SELECT cartridge FROM releases WHERE share=? AND sha256=?',(share,sha256)).fetchone()
        data=found[0] if found else None
    raw=p4_store_icons.compact_icon(data) if isinstance(data,bytes) and digest(data)==sha256 else None
    db.execute('INSERT INTO release_icons VALUES (?,?,?,?) ON CONFLICT(share) DO UPDATE SET '
               'sha256=excluded.sha256,version=excluded.version,icon=excluded.icon',
               (share,sha256,p4_store_icons.VERSION,raw))
    return base64.b64encode(raw).decode('ascii') if raw else None


def page(db,owner,project,before,*,classroom=False):
    table = 'workshop_releases' if classroom else 'releases'
    position = 'position' if classroom else 'rowid'
    condition='1=1' if classroom else "source_slug<>''"
    args=[]
    if project is not None:
        condition+=' AND game IN (SELECT game FROM families WHERE owner=? AND project=?)'
        args.extend([owner,ident(project)])
    db.execute('BEGIN')
    if before is not None:
        anchor=db.execute(f'SELECT {position} FROM {table} WHERE share=? AND '+condition,[ident(before),*args]).fetchone()
        if not anchor:
            raise KeyError(before)
        condition+=f' AND {position}<?'
        args.append(anchor[0])
    columns=PUBLIC
    if classroom:
        columns+=(',platform,owner=? AS owned,(SELECT p.display_title FROM families f JOIN game_profiles p '
                  'ON p.owner=f.owner AND p.project=f.project WHERE f.game=workshop_releases.game) AS display_title')
        args.insert(0,owner)
    if project is None:
        # Filter after resolving the cursor. A hide between pages must not break pagination.
        condition+=' AND '+LISTED_FAMILY
    rows=db.execute('SELECT '+columns+f' FROM {table} WHERE removed=0 AND '+condition+f' ORDER BY {position} DESC LIMIT 5',args).fetchall()
    games=[dict(r) for r in rows[:4]]
    if classroom:
        for game in games:
            if game['platform']=='tab5':
                del game['platform']  # Keep the original cartridge catalog wire format.
            display_title=game.pop('display_title')
            if display_title and display_title!=game['title']:
                game['cartridge_title'],game['title']=game['title'],display_title
    return {'games':games,'next_before':rows[3]['share'] if len(rows)>4 else None}


def request(root, owner, action, p):
    if not isinstance(p,dict): raise ValueError('Expected an object.')
    with db_at(root) as db:
        import p4_store_community
        if action in p4_store_community.ACTIONS:
            return p4_store_community.request(db,owner,action,p)
        if action=='publish': return publish(db,owner,p)
        if action=='publish_browser_game': return publish_browser(db,owner,p)
        if action=='browser_recipe' and set(p)=={'share'}: return browser_recipe(db,p['share'])
        if action=='publish_cartridge': return publish(db,owner,p,cartridge_only=True)
        if action=='workshop_catalog': return page(db,owner,None,p.get('before'),classroom=True)
        if action in ('catalog','own'):
            return page(db,owner,ident(p.get('project')) if action=='own' else None,p.get('before'))
        if action=='withdraw_project':
            project=ident(p.get('project'))
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR IGNORE INTO withdrawn_projects VALUES (?,?)',(owner,project))
            db.execute('UPDATE releases SET removed=1 WHERE game IN (SELECT game FROM families WHERE owner=? AND project=?)',(owner,project))
            db.execute('UPDATE browser_releases SET removed=1 WHERE game IN (SELECT game FROM families WHERE owner=? AND project=?)',(owner,project))
            return {'project':project,'removed':True}
        if action not in ('unpublish','artifact','release','source','workshop_artifact'): raise KeyError(action)
        share=ident(p.get('share'))
        db.execute('BEGIN IMMEDIATE' if action=='unpublish' else 'BEGIN')
        if action=='unpublish':
            browser = db.execute('SELECT owner FROM browser_releases WHERE share=?',(share,)).fetchone()
            if browser:
                if browser['owner']!=owner:
                    raise PermissionError('Only the publisher can withdraw this game.')
                db.execute('UPDATE browser_releases SET removed=1 WHERE share=?',(share,))
                return {'share':share,'removed':True}
        condition='' if action=='unpublish' else ' AND '+LISTED_FAMILY
        row=db.execute('SELECT '+PUBLIC+',owner,removed,source_digest,source_slug FROM releases WHERE share=?'+condition,(share,)).fetchone()
        if row is None: raise KeyError(share)
        if action=='unpublish':
            if row['owner']!=owner: raise PermissionError('Only the publisher can withdraw this game.')
            db.execute('UPDATE releases SET removed=1 WHERE share=?',(share,))
            return {'share':share,'removed':True}
        if row['removed'] or (not row['source_slug'] and action!='workshop_artifact'):
            raise KeyError(share)
        if action=='release': return {k:row[k] for k in PUBLIC.split(',')}
        data=db.execute('SELECT cartridge FROM releases WHERE share=?',(share,)).fetchone()[0]
        if len(data)!=row['bytes'] or digest(data)!=row['sha256']: raise Conflict('The stored cartridge failed verification.')
        if action=='artifact': return {'cartridge':base64.b64encode(data).decode()}
        if action=='workshop_artifact':
            return {'game':{k:row[k] for k in PUBLIC.split(',')},'cartridge':base64.b64encode(data).decode()}
        files=dict(db.execute('SELECT path,data FROM sources WHERE share=?',(share,)))
        hashes={k:digest(v) for k,v in files.items()}
        if digest(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode())!=row['source_digest']:
            raise Conflict('The stored source failed verification.')
        return {**{k:row[k] for k in ('source_digest','source_slug','launcher_id','sha256','bytes','name')},
                'files':{k:base64.b64encode(v).decode() for k,v in files.items()}}
