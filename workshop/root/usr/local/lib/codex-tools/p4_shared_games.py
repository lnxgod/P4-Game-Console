"""Paired workshop client for the isolated shared-game store broker.

The learner container receives only its own Unix socket directory. It never
mounts the community storage or another publisher's write directory.
"""
from contextlib import contextmanager
import base64
import binascii
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import socket
import tempfile

import p4_maker_jobs as maker
import arcade

MAX_FILES = 512
MAX_SOURCE = 16 * 1024 * 1024
MAX_JSON = 24 * 1024 * 1024
_FIELDS = ('share', 'game', 'title', 'description', 'version', 'sha256', 'bytes',
           'name', 'package_id', 'launcher_id')


class NotOwner(Exception):
    pass


class Unavailable(Exception):
    pass


def enabled():
    return bool(os.environ.get('P4_STORE_SOCKET', '').strip())


class _Connection(http.client.HTTPConnection):
    def connect(self):
        path = os.environ.get('P4_STORE_SOCKET', '').strip()
        if not path or not Path(path).is_absolute():
            raise Unavailable('Shared games are not configured for this workshop.')
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        try:
            self.sock.connect(path)
        except BaseException:
            self.sock.close()
            raise


def _request(action, body):
    if not enabled():
        raise KeyError('Shared games are not enabled.')
    raw = json.dumps(body, separators=(',', ':')).encode()
    if len(raw) > MAX_JSON:
        raise ValueError('The shared game exceeds the source size limit.')
    connection = _Connection('store-broker', timeout=15)
    try:
        connection.request('POST', '/v1/'+action, raw, {'Content-Type':'application/json'})
        response = connection.getresponse()
        payload = response.read(MAX_JSON+1)
        if len(payload) > MAX_JSON:
            raise Unavailable('The shared store returned an oversized response.')
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise Unavailable('The shared store returned an invalid response.')
        if response.status != 200:
            message = result.get('error', 'The shared store could not complete this request.')
            if not isinstance(message, str):
                message = 'The shared store could not complete this request.'
            message = message[:240]
            if response.status == 400: raise ValueError(message)
            if response.status == 403: raise NotOwner(message)
            if response.status == 404: raise KeyError(message)
            if response.status == 409: raise maker.Conflict(message)
            raise Unavailable('Shared games are unavailable. Try again shortly.')
        return result
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        raise Unavailable('Shared games are unavailable. Try again shortly.') from error
    finally:
        connection.close()


def _public(data):
    try:
        result = {key:data[key] for key in _FIELDS}
        maker._id(result['share']); maker._id(result['game'])
        if not (isinstance(result['title'],str) and 1 <= len(result['title']) <= 15): raise ValueError("Invalid shared metadata")
        if not (result['title'].isascii() and result['title'].isprintable()): raise ValueError("Invalid shared metadata")
        _description(result['description'])
        if not (type(result['version']) is int and result['version'] >= 1): raise ValueError("Invalid shared metadata")
        if not (type(result['bytes']) is int and 256 < result['bytes'] <= 512*1024): raise ValueError("Invalid shared metadata")
        if not (isinstance(result['sha256'],str) and re.fullmatch('[0-9a-f]{64}',result['sha256'])): raise ValueError("Invalid shared metadata")
        if not (isinstance(result['name'],str) and re.fullmatch('M[0-9A-F]{7}\\.P4G',result['name'])): raise ValueError("Invalid shared metadata")
        slug = result['name'][:8].lower()
        if not (result['package_id'] == 'org.p4console.'+slug): raise ValueError("Invalid shared metadata")
        if not (type(result['launcher_id']) is int and result['launcher_id'] == 0x60000000+int(slug[1:],16)): raise ValueError("Invalid shared metadata")
        return result
    except (KeyError, TypeError, ValueError, AssertionError):
        raise Unavailable('The shared store returned invalid cartridge metadata.') from None


def _page(action, body):
    reply = _request(action, body)
    if not isinstance(reply.get('games'),list) or len(reply['games']) > 4:
        raise Unavailable('The shared store returned an invalid catalog page.')
    cursor=reply.get('next_before')
    if cursor is not None:
        try: maker._id(cursor)
        except ValueError: raise Unavailable('The shared store returned an invalid page cursor.') from None
    return {'games':[_public(row) for row in reply['games']], 'next_before':cursor}


def _encode_source(source, digest):
    inspected=maker._inspect(source)
    files={}
    for name,expected in inspected.items():
        data=(source/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=expected:
            raise maker.Conflict('The source changed while preparing this share.')
        files[name]=base64.b64encode(data).decode('ascii')
    if maker._source_digest(source)!=digest:
        raise maker.Conflict('The source changed while preparing this share.')
    return files


def _decode_source(files, target):
    if not isinstance(files,dict) or not 1 <= len(files) <= MAX_FILES:
        raise maker.Conflict('This shared source has an invalid file list.')
    total=0
    for name,encoded in files.items():
        if (not isinstance(name,str) or not 1 <= len(name) <= 512 or '\\' in name or '\0' in name
                or str(PurePosixPath(name)) != name or PurePosixPath(name).is_absolute()
                or any(part.startswith('.') or ':' in part or not part.isprintable() for part in PurePosixPath(name).parts)
                or not isinstance(encoded,str)):
            raise maker.Conflict('This shared source contains an unsafe file path.')
        try: data=base64.b64decode(encoded,validate=True)
        except (ValueError,TypeError): raise maker.Conflict('This shared source has an invalid file.') from None
        total+=len(data)
        if total>MAX_SOURCE:
            raise maker.Conflict('This shared source exceeds the source size limit.')
        path=target/name
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as file: file.write(data)
def _description(value):
    if not isinstance(value, str) or len(value) > 160 or not value.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('Use a public description of up to 160 printable ASCII characters.')
    return value.strip()


def _source_release(project, job):
    info = maker.status(job)
    if info['project'] != project or info['state'] != 'ready':
        raise maker.Conflict('Share only a completed release from this game.')
    data = maker.artifact(job)
    with maker._db() as db:
        slot = db.execute('SELECT slot FROM projects WHERE project=?', (project,)).fetchone()[0]
        expected = db.execute('SELECT digest FROM source_snapshots WHERE job=?', (job,)).fetchone()
    if expected is None:
        raise maker.Conflict('This release has no verified source receipt. Build a new revision before sharing.')
    slug = f'm{slot:07x}'
    source = maker.STORE/'jobs'/job/'verified-source'
    try:
        digest = maker._source_digest(source)
        manifest = maker._check_manifest(source, slug, 0x60000000 + slot)
    except (OSError, ValueError):
        raise maker.Conflict('The verified source for this release is unavailable.') from None
    if digest != expected[0]:
        raise maker.Conflict('The source changed after this release was verified.')
    package_id = 'org.p4console.'+slug
    if (not 256 < len(data) <= 512*1024 or data[:8] != b'P4GAME1\0'
            or int.from_bytes(data[12:16], 'little') != len(data)
            or int.from_bytes(data[32:36], 'little') != 0x60000000 + slot
            or data[48:80] != hashlib.sha256(data[256:]).digest()
            or data[80:128].split(b'\0')[0] != package_id.encode()
            or not info['title'] or len(info['title']) > 15 or not info['title'].isascii()
            or not info['title'].isprintable() or info['name'] != slug.upper()+'.P4G'
            or manifest.get('title') != info['title']):
        raise maker.Conflict('The verified cartridge identity is inconsistent.')
    return info, data, source, digest, slug, 0x60000000 + slot


def publish(project, job, share, description, *, actor=None):
    for value in (project,job,share): maker._id(value)
    description=_description(description)
    maker.require_visible_project(project)
    info,data,source,digest,slug,launcher=_source_release(project,job)
    return _public(_request('publish',{'project':project,'job':job,'share':share,'description':description,
        'version':info['version'],'sha256':info['sha256'],'name':info['name'],'source_slug':slug,
        'launcher_id':launcher,'title':info['title'],'cartridge':base64.b64encode(data).decode('ascii'),
        'files':_encode_source(source,digest),'source_digest':digest,
        **({'actor':actor} if actor else {}), **({'display_title':info['display_title']} if info.get('display_title') else {})}))


def catalog(before=None):
    return _page('catalog',{'before':maker._id(before)} if before is not None else {})


def own_shares(project,before=None):
    # Archived projects must still allow their owner to inspect/withdraw shares.
    maker._id(project)
    return _page('own',{'project':project,**({'before':maker._id(before)} if before is not None else {})})


def release(share):
    return _public(_request('release',{'share':maker._id(share)}))


def artifact(share):
    info=release(share)
    reply=_request('artifact',{'share':share})
    try: data=base64.b64decode(reply['cartridge'],validate=True)
    except (KeyError,ValueError,TypeError): raise maker.Conflict('This shared cartridge is invalid.') from None
    if len(data)!=info['bytes'] or hashlib.sha256(data).hexdigest()!=info['sha256']:
        raise maker.Conflict('This shared cartridge failed its checksum.')
    return data


def _curated_companion(release):
    """The installed teacher bundle pairs exact public cart bytes with frozen editable files."""
    try:
        manifest = json.loads((arcade.BUNDLES / 'manifest.json').read_text())
        if manifest.get('schemaVersion') != 1:
            return None
        for game_id in ('arcade-shooter', 'side-scroller', 'track-racer'):
            entry = manifest['games'].get(game_id, {})
            digest = entry.get('editableSourceSha256', '')
            source = arcade.BUNDLES / game_id / 'verified-source'
            if (re.fullmatch('[0-9a-f]{64}', digest) and entry.get('cartridgeSha256') == release['sha256']
                    and entry.get('tab5Name') == release['name'] and source.is_dir() and not source.is_symlink()):
                return digest, source
    except (AttributeError, KeyError, OSError, TypeError, ValueError):
        pass
    return None


def _curated_remix(share):
    # This action observes server withdrawal just like installing a teacher cart.
    reply = _request('workshop_artifact', {'share':share})
    release = reply['game']
    companion = _curated_companion(release)
    if not companion:
        raise KeyError('This release has no editable classroom source.')
    digest, source = companion
    try:
        data = base64.b64decode(reply['cartridge'], validate=True)
        manifest = json.loads((source/'game.json').read_text())
        if (release['share'] != share or len(data) != release['bytes']
                or hashlib.sha256(data).hexdigest() != release['sha256']
                or maker._source_digest(source) != digest
                or manifest.get('id') != release['package_id']
                or manifest.get('launcher_id') != release['launcher_id']
                or manifest.get('package_file') != release['name']):
            raise ValueError('Mismatched companion')
    except (KeyError, OSError, TypeError, ValueError) as error:
        raise maker.Conflict('This starter and its editable files did not match.') from error
    return {**release, 'source_digest':digest}, source


@contextmanager
def remix_source(share):
    maker._id(share)
    try:
        row = _request('source', {'share':share})
    except KeyError:
        yield _curated_remix(share)
        return
    try:
        if not (isinstance(row['source_digest'],str) and re.fullmatch('[0-9a-f]{64}',row['source_digest'])): raise ValueError("Invalid shared metadata")
        if not (isinstance(row['sha256'],str) and re.fullmatch('[0-9a-f]{64}',row['sha256'])): raise ValueError("Invalid shared metadata")
        if not (isinstance(row['source_slug'],str) and re.fullmatch('m[0-9a-f]{7}',row['source_slug'])): raise ValueError("Invalid shared metadata")
        if not (type(row['launcher_id']) is int and row['launcher_id']==0x60000000+int(row['source_slug'][1:],16)): raise ValueError("Invalid shared metadata")
        maker.STORE.mkdir(parents=True,exist_ok=True,mode=0o700)
        with tempfile.TemporaryDirectory(dir=maker.STORE,prefix='shared-source-') as temporary:
            source=Path(temporary)/'source';source.mkdir()
            _decode_source(row['files'],source)
            if maker._source_digest(source)!=row['source_digest']:
                raise ValueError('Changed source')
            maker._check_manifest(source,row['source_slug'],row['launcher_id'])
            yield row,source
    except (KeyError,TypeError,ValueError,AssertionError,OSError):
        raise maker.Conflict('This shared source failed its verification.') from None



def rename_project(project, title):
    result = _request('rename_project', {'project': maker._id(project), 'title': title})
    if result != {'project': project, 'title': title}:
        raise Unavailable('The Store could not confirm the new title.')
    return result


def _listing(data):
    """Validate both native Maker releases and checked, cartridge-only classroom games."""
    if not isinstance(data, dict):
        raise Unavailable('Invalid Store listing.')
    remixable = data.get('remixable')
    if type(remixable) is not bool:
        raise Unavailable('Missing Store release type.')
    if remixable:
        info = _public(data)
    else:
        try:
            info = {k: data[k] for k in _FIELDS}
            maker._id(info['share']); maker._id(info['game'])
            _description(info['description'])
            if (not isinstance(info['title'], str) or not 1 <= len(info['title']) <= 15
                    or not info['title'].isascii() or not info['title'].isprintable()
                    or not re.fullmatch(r'[A-Z0-9_-]{1,8}\.P4G',info['name'])
                    or not re.fullmatch(r'org\.p4console\.[a-z0-9_-]{1,32}',info['package_id'])
                    or not re.fullmatch(r'[a-f0-9]{64}',info['sha256'])
                    or type(info['version']) is not int or info['version'] < 1
                    or type(info['launcher_id']) is not int or not 0 < info['launcher_id'] <= 0xffffffff
                    or type(info['bytes']) is not int or not 256 < info['bytes'] <= 512*1024):
                raise ValueError()
        except (KeyError, ValueError, TypeError):
            raise Unavailable('The Store returned invalid cartridge metadata.') from None
    for key in ('display_title','author'):
        value = data.get(key)
        if not isinstance(value, str) or not 1 <= len(value) <= 32 or not value.isascii() or not value.isprintable():
            raise Unavailable('Invalid Store credit or title.')
    for key in ('likes','comment_count'):
        if type(data.get(key)) is not int or not 0 <= data[key] <= 2147483647:
            raise Unavailable('Invalid Store feedback count.')
    if type(data.get('liked')) is not bool:
        raise Unavailable('Invalid Store like.')
    icon = data.get('icon')
    preview = {}
    if icon is not None:
        try:
            if not isinstance(icon, str) or len(icon) != 1068 or len(base64.b64decode(icon, validate=True)) != 800:
                raise ValueError()
        except (ValueError, binascii.Error):
            raise Unavailable('Invalid Store icon.') from None
        preview['icon'] = icon
    # Installed Tab5 firmware treats remixable as the Maker cartridge identity
    # and validates its slot, filename and launcher together. A teacher bundle
    # can supply editable source for a cartridge with a different identity.
    companion = {'curated_remixable': True} if not remixable and _curated_companion(info) else {}
    return {**info, **preview, **{k: data[k] for k in ('author','display_title','liked','likes','comment_count')},
            'remixable': remixable, **companion}


def browse(actor, before=None):
    result = _request('browse_games', {'actor': actor, 'before': before})
    entries, cursor = result.get('games'), result.get('next_before')
    if not isinstance(entries, list) or len(entries)>4 or (cursor is not None and not re.fullmatch('[0-9a-f]{32}', str(cursor))):
        raise Unavailable('Invalid Discover page.')
    return {'games': [_listing(e) for e in entries], 'next_before': cursor}


def listing(share, actor):
    return _listing(_request('listing', {'share':share, 'actor':actor}))


def like(share, actor, liked):
    return _listing(_request('like', {'share': share, 'actor': actor, 'liked': liked}))


def _comment(data):
    if not isinstance(data, dict):
        raise Unavailable('Invalid Store comment.')
    try:
        maker._id(data['id'])
        for key, limit in (('author',32), ('text',120)):
            value=data[key]
            if not isinstance(value,str) or not 1 <= len(value) <= limit or not value.isascii() or not value.isprintable():
                raise ValueError()
        if type(data['can_remove']) is not bool:
            raise ValueError()
        return {k:data[k] for k in ('id','author','text','can_remove')}
    except (ValueError,KeyError,TypeError):
        raise Unavailable('Invalid Store comment.') from None


def comments(share, actor, before=None):
    result = _request('comments', {'share':share,'actor':actor,'before':before})
    entries, cursor = result.get('comments'), result.get('next_before')
    if not isinstance(entries,list) or len(entries)>4 or (cursor is not None and not re.fullmatch('[a-f0-9]{32}', str(cursor))):
        raise Unavailable('Invalid Store comment page.')
    return {'comments': [_comment(c) for c in entries], 'next_before':cursor}


def add_comment(share, actor, comment_id, text):
    return _comment(_request('comment', {'share': share, 'actor':actor, 'id':comment_id, 'text':text}))


def remove_comment(share, actor, comment_id):
    result = _request('remove_comment', {'share':share,'actor':actor,'id':comment_id})
    if result != {'id':comment_id,'removed':True}:
        raise Unavailable('The Store could not confirm comment removal.')
    return result


def download(share, actor):
    info = listing(share, actor)
    # The broker verifies the immutable release again, including withdrawal.
    reply = _request('workshop_artifact', {'share':share})
    try:
        data = base64.b64decode(reply['cartridge'], validate=True)
    except (ValueError, TypeError, KeyError):
        raise maker.Conflict('Invalid shared cartridge.') from None
    if len(data) != info['bytes'] or hashlib.sha256(data).hexdigest() != info['sha256']:
        raise maker.Conflict('The shared cartridge failed its checksum.')
    return data


def unpublish(share):
    reply=_request('unpublish',{'share':maker._id(share)})
    if reply!={'share':share,'removed':True}:
        raise Unavailable('The shared store could not confirm removal.')
    return reply


def withdraw_project(project):
    return _request('withdraw_project',{'project':maker._id(project)})
