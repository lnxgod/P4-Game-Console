"""Private operator-only Codex usage ledger; never part of device metadata or carts.

Codex exec JSON reports a cumulative thread snapshot, not one charge per event.
Each maker author/repair is a fresh ephemeral thread. Keep its last valid snapshot.
No account cache, prompt, answer, command output or raw event is stored here.
"""
import argparse
from contextlib import closing, contextmanager
from decimal import Decimal
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import threading
import time
import uuid

FIELDS = ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens',
          'output_tokens', 'reasoning_output_tokens')
PRICE = {'version': '2026-11-28', 'source': 'https://developers.openai.com/api/docs/models/gpt-6.2-sol',
         'model': 'gpt-6.2-sol', 'currency': 'USD', 'per_tokens': 1000000,
         'standard': {'input': '2', 'cached_input': '0.10', 'write_30m': '2.50',
                      'write_12h': '5', 'output': '10'},
         'fast_multiplier': 2, 'long_input_threshold': 272000,
         'long_input_multiplier': 2, 'long_output_multiplier': '1.5'}
MAX_EVENT = 1024 * 1024


def speed(value):
    value = value.strip().lower()
    if value not in ('fast', 'standard'):
        raise ValueError('P4_MAKER_SPEED must be fast or standard.')
    return value


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{32}', value):
        raise ValueError('Use a 32-character lowercase project or job ID.')
    return value


def _path(store):
    return Path(store)/'operator'/'usage.sqlite3'


@contextmanager
def _write(store):
    folder = _path(store).parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('Private usage storage is unavailable.')
    os.chmod(folder, 0o700)
    path = _path(store)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Private usage storage must be a regular file.')
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute("""CREATE TABLE IF NOT EXISTS attempts (
            attempt TEXT PRIMARY KEY, job TEXT NOT NULL, project TEXT NOT NULL,
            phase TEXT NOT NULL, started REAL NOT NULL, finished REAL,
            state TEXT NOT NULL, provenance TEXT NOT NULL, usage TEXT,
            snapshot_count INTEGER NOT NULL DEFAULT 0, meter_errors INTEGER NOT NULL DEFAULT 0,
            terminal_seen INTEGER NOT NULL DEFAULT 0, stream_warnings INTEGER NOT NULL DEFAULT 0, thread_id TEXT, exit_code INTEGER)""")
        db.execute('CREATE INDEX IF NOT EXISTS usage_job ON attempts(job)')
        db.execute('CREATE INDEX IF NOT EXISTS usage_project ON attempts(project)')
        yield db


@functools.lru_cache(maxsize=8)
def _binary(path, size, modified):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1024*1024), b''):
            digest.update(block)
    try:
        result = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=5,
                                env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'LANG': 'C.UTF-8'})
        match = re.fullmatch(r'codex-cli ([0-9][a-zA-Z0-9.+-]{0,60})\s*', result.stdout[:128])
        version = match.group(1) if result.returncode == 0 and match else None
    except (OSError, subprocess.TimeoutExpired):
        version = None
    return {'cli_version': version, 'cli_sha256': digest.hexdigest()}


def provenance(cli, model, effort, selected_speed):
    selected_speed = speed(selected_speed)
    result = {'requested_model': model, 'requested_effort': effort, 'speed': selected_speed,
              'requested_service_tier': 'priority' if selected_speed == 'fast' else 'default',
              'fast_mode': selected_speed == 'fast', 'observed_service_tier': None,
              'observed_model': None, 'meter': 'codex-exec-json-cumulative-v1',
              'billing': 'ChatGPT subscription; API-equivalent estimate only', 'prices': PRICE}
    try:
        path = Path(cli).resolve(strict=True);info = path.stat()
        result.update(_binary(str(path), info.st_size, info.st_mtime_ns))
    except OSError:
        result.update(cli_version=None, cli_sha256=None)
    return result


def command_provenance(cli, options):
    models = [options[i+1] for i, value in enumerate(options[:-1]) if value == '--model']
    config = {}
    for i, value in enumerate(options[:-1]):
        if value == '-c':
            key, raw = options[i+1].split('=', 1)
            if key in config:
                raise ValueError('Duplicate author config would make metering ambiguous.')
            config[key] = json.loads(raw)
    tier, enabled = config.get('service_tier'), config.get('features.fast_mode')
    if len(models) != 1 or not isinstance(config.get('model_reasoning_effort'), str):
        raise ValueError('Author model and reasoning effort must be explicit.')
    if tier in ('priority', 'fast') and enabled is True:
        selected = 'fast'
    elif tier == 'default' and enabled is False:
        selected = 'standard'
    else:
        raise ValueError('Author speed and requested tier must agree.')
    result = provenance(cli, models[0], config['model_reasoning_effort'], selected)
    result['requested_service_tier'] = tier
    return result


def normalize(value):
    if not isinstance(value, dict) or any(type(value.get(k)) is not int or not 0 <= value[k] <= 10**15 for k in FIELDS):
        raise ValueError('Missing or invalid usage counters.')
    out = {k: value[k] for k in FIELDS}
    if (out['cached_input_tokens'] + out['cache_write_input_tokens'] > out['input_tokens']
            or out['reasoning_output_tokens'] > out['output_tokens']):
        raise ValueError('Inconsistent usage counters.')
    if not any(out.values()):
        # exec 0.172 fills zeros when the service supplied no telemetry.
        raise ValueError('Zero usage cannot prove a free request.')
    return out


def initial_asset_roles(store, job):
    """Role markers observed on completed spawn/wait pairs in the lead's successful run."""
    with _write(store) as db:
        row = db.execute("SELECT provenance FROM attempts WHERE job=? AND phase='request' "
                         "AND state='completed' AND terminal_seen=1 ORDER BY started DESC LIMIT 1",
                         (identifier(job),)).fetchone()
    if not row:
        return set()
    return {'art', 'audio'}.intersection(json.loads(row[0]).get('completed_asset_roles', []))


def _verified_authors(attempts):
    authors = [row for row in attempts if row[0] not in ('team-review','team-review-final') and row[1]=='completed']
    return bool(authors) and all(row[2] and row[3]==1 for row in authors)


def held_authors_verified(store, project, job):
    path = _path(store)
    if not path.is_file() or path.is_symlink():
        return False
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            rows = db.execute('SELECT phase,state,thread_id,terminal_seen FROM attempts WHERE project=? AND job=?',
                              (identifier(project),identifier(job))).fetchall()
    except sqlite3.Error:
        return False
    return _verified_authors(rows)


class Attempt:
    def __init__(self, store, job, project, phase, metadata):
        self.store, self.id = Path(store), uuid.uuid4().hex
        self.spawned_workers = set()
        self.finished_workers = set()
        self.worker_roles = {}
        # Aggregate only SDK event types/statuses. Worker names, tasks, and responses stay private.
        self.worker_events = {'spawn_started': 0, 'spawn_completed': 0, 'spawn_failed': 0,
                              'wait_completed': 0, 'other_collab': 0}
        self.phase = phase
        self.metadata = dict(metadata)
        if phase not in ('request', 'repair', 'repair-gameplay', 'design-revision', 'asset-art', 'asset-audio', 'team-review', 'team-review-final'):
            raise ValueError('Unknown author pass.')
        with _write(store) as db:
            db.execute('INSERT INTO attempts(attempt,job,project,phase,started,state,provenance) VALUES (?,?,?,?,?,?,?)',
                       (self.id, identifier(job), identifier(project), phase, time.time(), 'running', json.dumps(metadata)))
        self.thread_id = None
        self.turn_completed = False
        self.terminal = False
        self.failed_meter = False

    def event(self, event):
        if not isinstance(event, dict):
            return
        kind = event.get('type')
        if kind in ('item.started', 'item.completed'):
            item = event.get('item')
            if not isinstance(item, dict) or item.get('type') != 'collab_tool_call':
                return
            tool, status = item.get('tool'), item.get('status')
            if tool == 'spawn_agent':
                if kind == 'item.started':
                    self.worker_events['spawn_started'] += 1
                elif status in ('completed', 'failed'):
                    self.worker_events['spawn_' + status] += 1
            elif tool in ('wait', 'wait_agent') and kind == 'item.completed' and status == 'completed':
                self.worker_events['wait_completed'] += 1
            else:
                self.worker_events['other_collab'] += 1
            if kind != 'item.completed' or status != 'completed' or not self.thread_id or self.terminal:
                return
            receivers = item.get('receiver_thread_ids')
            if tool == 'spawn_agent' and isinstance(receivers, list):
                prompt = item.get('prompt')
                label = prompt.splitlines()[0].strip() if isinstance(prompt, str) and prompt.strip() else ''
                role = {'[P4 ART]': 'art', '[P4 AUDIO]': 'audio'}.get(label)
                for identity in receivers:
                    if (not isinstance(identity, str) or identity == self.thread_id or
                            not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', identity)):
                        continue
                    self.spawned_workers.add(identity)
                    if role:
                        self.worker_roles.setdefault(identity, role)
            states = item.get('agents_states')
            if isinstance(states, dict):
                self.finished_workers.update(identity for identity in self.spawned_workers
                    if isinstance(states.get(identity), dict) and states[identity].get('status') == 'completed')
            return
        if kind not in ('thread.started', 'turn.completed', 'turn.failed', 'error'):
            return
        with _write(self.store) as db:
            if kind == 'thread.started':
                thread = event.get('thread_id')
                if not self.thread_id and isinstance(thread, str) and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', thread):
                    self.thread_id = thread
                    db.execute('UPDATE attempts SET thread_id=? WHERE attempt=? AND thread_id IS NULL', (thread, self.id))
            elif kind == 'turn.completed':
                self.turn_completed = True
                self.terminal = True
                try:
                    counters = normalize(event.get('usage'))
                except ValueError:
                    db.execute('UPDATE attempts SET meter_errors=meter_errors+1,terminal_seen=1 WHERE attempt=?', (self.id,))
                else:
                    # Last cumulative snapshot replaces duplicates; NEVER sum.
                    db.execute('UPDATE attempts SET usage=?,snapshot_count=snapshot_count+1,terminal_seen=1,meter_errors=0 WHERE attempt=?',
                               (json.dumps(counters), self.id))
            elif kind == 'turn.failed':
                self.turn_completed = False
                self.terminal = True
                db.execute('UPDATE attempts SET terminal_seen=-1 WHERE attempt=?', (self.id,))

    def completed_asset_roles(self):
        return {self.worker_roles[worker] for worker in self.finished_workers if worker in self.worker_roles}

    def independent_review_finished(self, job, *, inherited_job=None):
        if self.phase not in ('asset-art', 'asset-audio', 'team-review', 'team-review-final') or not self.thread_id or not self.turn_completed:
            return False
        with _write(self.store) as db:
            previous = db.execute('SELECT phase, state, thread_id, terminal_seen FROM attempts '
                                  'WHERE job=? AND attempt!=?', (job, self.id)).fetchall()
            if inherited_job is not None:
                if self.phase not in ('team-review','team-review-final') or inherited_job == job:
                    return False
                # A resumed review must trace back to real metered authors in the
                # same private project. Neither session IDs nor usage are copied.
                current = db.execute('SELECT project FROM attempts WHERE attempt=? AND job=?', (self.id,job)).fetchone()
                if not current:
                    return False
                inherited = db.execute('SELECT phase,state,thread_id,terminal_seen FROM attempts '
                                       'WHERE project=? AND job=?', (current[0],identifier(inherited_job))).fetchall()
                if not _verified_authors(inherited):
                    return False
                if db.execute('SELECT 1 FROM attempts WHERE project=? AND thread_id=? AND attempt!=? LIMIT 1',
                              (current[0],self.thread_id,self.id)).fetchone():
                    return False
                previous.extend(inherited)
        # A successful CLI exit without a terminal event and identifiable author cannot prove independence.
        return _verified_authors(previous) and all(row[2] != self.thread_id for row in previous)

    def malformed(self):
        with _write(self.store) as db:
            db.execute('UPDATE attempts SET stream_warnings=stream_warnings+1 WHERE attempt=?', (self.id,))

    def finish(self, state, exit_code=None):
        # Keep counts of trusted CLI dispatch/completion events only. Worker
        # prompts, IDs and messages never enter the operator usage report.
        self.metadata['worker_events'] = dict(self.worker_events)
        if self.worker_roles:
            self.metadata['completed_asset_roles'] = sorted(self.completed_asset_roles())
        self.metadata['workers_observed'] = {
            'spawned': len(self.spawned_workers), 'completed': len(self.finished_workers)}
        with _write(self.store) as db:
            db.execute('UPDATE attempts SET finished=?,state=?,exit_code=?,provenance=?,meter_errors=meter_errors+? WHERE attempt=?',
                       (time.time(), state, exit_code, json.dumps(self.metadata), int(self.failed_meter), self.id))


def interrupt_unfinished(store):
    """Only call after acquiring the maker worker lock on startup/recovery."""
    if not _path(store).exists():
        return
    with _write(store) as db:
        db.execute("UPDATE attempts SET state='interrupted',finished=? WHERE state='running'", (time.time(),))


def _render(event, log):
    if log is None or not isinstance(event, dict):
        return
    kind = event.get('type')
    item = event.get('item') or {}
    # Retain ordinary author diagnostics only in the existing private build.log.
    # Neither this text nor the original event is ever placed in the ledger.
    if kind in ('item.started', 'item.completed') and isinstance(item, dict):
        if item.get('type') == 'command_execution':
            if kind == 'item.started':
                print('exec ' + str(item.get('command', ''))[:32768], file=log, flush=True)
            else:
                print('command exit ' + str(item.get('exit_code')) + '\n' + str(item.get('aggregated_output', ''))[:65536], file=log, flush=True)
        elif kind == 'item.completed' and item.get('type') in ('agent_message', 'reasoning'):
            print(str(item.get('text', ''))[:65536], file=log, flush=True)
    elif kind in ('error', 'turn.failed'):
        error = event.get('error', event)
        if isinstance(error, dict):
            print('Codex error: ' + str(error.get('message', 'Author turn failed.'))[:2048], file=log, flush=True)


class Stream:
    """Drain owned command stdout concurrently without keeping raw JSON on disk."""
    def __init__(self, attempt, log):
        self.attempt, self.log = attempt, log
        read, write = os.pipe()
        self.reader = os.fdopen(read, 'rb')
        self.writer = os.fdopen(write, 'wb', buffering=0)
        self.thread = threading.Thread(target=self._read, name='p4-usage-reader', daemon=True)
        self.thread.start()

    def _read(self):
        try:
            while True:
                line = self.reader.readline(MAX_EVENT + 1)
                if not line:
                    break
                try:
                    if len(line) > MAX_EVENT:
                        while line and not line.endswith(b'\n'):
                            line = self.reader.readline(MAX_EVENT + 1)
                        self.attempt.malformed()
                        continue
                    event = json.loads(line)
                    self.attempt.event(event)
                    _render(event, self.log)
                except (ValueError, UnicodeError, RecursionError):
                    try:
                        self.attempt.malformed()
                    except Exception:
                        self.attempt.failed_meter = True
                except Exception:
                    # Keep draining so a metering/log failure cannot deadlock
                    # the owned child or cause a second unaccounted model call.
                    self.attempt.failed_meter = True
        finally:
            self.reader.close()

    def close(self):
        self.writer.close()
        # owned_commands has already killed/reaped all descendants and closed
        # their output descriptors, so EOF is now guaranteed.
        self.thread.join()


def estimate(usage, metadata):
    if not usage or metadata.get('requested_model') != metadata.get('prices', {}).get('model'):
        return None
    rates = metadata['prices'];r = rates['standard'];mult = Decimal(rates['fast_multiplier'] if metadata['speed'] == 'fast' else 1)
    uncached = usage['input_tokens'] - usage['cached_input_tokens'] - usage['cache_write_input_tokens']
    base = Decimal(uncached)*Decimal(r['input']) + Decimal(usage['cached_input_tokens'])*Decimal(r['cached_input'])
    low_input = base + Decimal(usage['cache_write_input_tokens'])*Decimal(r['write_30m'])
    high_input = base + Decimal(usage['cache_write_input_tokens'])*Decimal(r['write_12h'])
    output = Decimal(usage['output_tokens'])*Decimal(r['output'])
    long_possible = usage['input_tokens'] > rates['long_input_threshold']
    low = (low_input + output)*mult/Decimal(rates['per_tokens'])
    high = (high_input*(rates['long_input_multiplier'] if long_possible else 1)
            + output*(Decimal(rates['long_output_multiplier']) if long_possible else 1))*mult/Decimal(rates['per_tokens'])
    return {'kind': 'API-equivalent estimate, not a subscription bill', 'currency': 'USD',
            'minimum_usd': str(low), 'maximum_usd': str(high),
            'short_context_30m_reference_usd': str(low),
            'context': 'per-request context unknown; short/long interval' if long_possible else 'all requests at most 272000 input tokens',
            'write_retention': 'unknown: 30m–12h interval' if usage['cache_write_input_tokens'] else 'no reported cache writes',
            'tier': 'configured tier; provider-effective tier not reported',
            'excludes': 'unreported or failed-request usage and separately billed tools; not an invoice',
            'price_version': rates['version'], 'price_source': rates['source']}


def _attempt(row):
    d = dict(row);metadata = json.loads(d.pop('provenance'));raw = d.pop('usage')
    usage = json.loads(raw) if raw else None
    complete = d['state'] == 'completed' and d['terminal_seen'] == 1 and bool(usage) and not d['meter_errors']
    d.update(provenance=metadata, usage=usage, completeness='reported' if complete else ('partial' if usage else 'unavailable'),
             api_equivalent=estimate(usage, metadata), actual_subscription_cost=None)
    return d


def _total(attempts, jobs, unmetered):
    usage = {k: sum((a['usage'] or {}).get(k, 0) for a in attempts) for k in FIELDS}
    missing = unmetered + sum(a['completeness'] != 'reported' for a in attempts)
    costs = [a['api_equivalent'] for a in attempts if a['api_equivalent']]
    priced = sum(bool(a['usage']) for a in attempts) == len(costs)
    return {'builds': jobs, 'author_attempts': len(attempts), 'unmetered_builds': unmetered,
            'completeness': 'unmetered' if not attempts else ('partial' if missing or not priced else 'reported'),
            'known_usage': usage if any(a['usage'] for a in attempts) else None,
            'known_api_equivalent_usd': {'minimum': str(sum((Decimal(c['minimum_usd']) for c in costs), Decimal(0))),
                'maximum': str(sum((Decimal(c['maximum_usd']) for c in costs), Decimal(0)))} if costs else None,
            'actual_subscription_cost': None,
            'note': 'Known metered portion only; missing attempts/legacy builds are not zero. Estimates are not subscription charges.'}


def report(store, *, job=None, project=None):
    """Read-only, local operator report. Never import or call any provider."""
    if job is not None: identifier(job)
    if project is not None: identifier(project)
    if job and project: raise ValueError('Choose a job or project, not both.')
    store = Path(store);path = store/'maker.sqlite3';rows = [];aliases = {}
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            where, args = (' WHERE job=?', (job,)) if job else ((' WHERE project=?', (project,)) if project else ('', ()))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_titles'").fetchone():
                aliases = dict(db.execute('SELECT project,title FROM project_titles'))
            rows = db.execute("SELECT rowid,job,project,state,sha256,substr(cartridge,129,16) AS title, "
                              "(SELECT count(*) FROM jobs prior WHERE prior.project=jobs.project AND prior.state='ready' "
                              "AND prior.rowid<=jobs.rowid) AS revision FROM jobs"+where+' ORDER BY rowid', args).fetchall()
    attempts = []
    if _path(store).exists():
        with closing(sqlite3.connect(_path(store).resolve().as_uri()+'?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            where, args = (' WHERE job=?', (job,)) if job else ((' WHERE project=?', (project,)) if project else ('', ()))
            attempts = [_attempt(r) for r in db.execute('SELECT * FROM attempts'+where+' ORDER BY started,attempt', args)]
    by_job = {}
    for attempt in attempts:
        by_job.setdefault(attempt['job'], []).append(attempt)
    games = {}
    for row in rows:
        g = games.setdefault(row['project'], {'project': row['project'], 'title': 'Unreleased game', 'builds': []})
        title = aliases.get(row['project']) or (row['title'] or b'').split(b'\0', 1)[0].decode('ascii', errors='replace')
        if title:g['title'] = ''.join(c if c.isprintable() else ' ' for c in title)
        entries = by_job.get(row['job'], [])
        g['builds'].append({'job': row['job'], 'state': row['state'], 'revision': row['revision'] if row['state']=='ready' else None,
                            'sha256': row['sha256'], 'attempts': entries, 'totals': _total(entries, 1, int(not entries))})
    for g in games.values():
        a = [x for b in g['builds'] for x in b['attempts']]
        g['totals'] = _total(a, len(g['builds']), sum(not b['attempts'] for b in g['builds']))
    return {'schema': 1, 'status': 'ok' if rows else ('not_found' if job or project else 'empty'),
            'billing': 'API-equivalent estimate only; actual ChatGPT subscription charges unavailable',
            'games': list(games.values()), 'totals': _total(attempts, len(rows), sum(not by_job.get(r['job']) for r in rows))}


def _summary(total):
    cost = total['known_api_equivalent_usd'];u = total['known_usage']
    amount = ('$'+cost['minimum']+'–$'+cost['maximum']+' known API-equivalent') if cost else 'cost unavailable'
    tokens = (f"input {u['input_tokens']:,} (cache reads {u['cached_input_tokens']:,}, writes {u['cache_write_input_tokens']:,}); "
              f"output {u['output_tokens']:,} (includes reasoning {u['reasoning_output_tokens']:,})") if u else 'token counts unavailable'
    return f"{total['builds']} builds / {total['author_attempts']} author passes; {total['completeness']}; {tokens}; {amount}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--store', type=Path, default=Path('/config/.p4-maker'))
    group = p.add_mutually_exclusive_group();group.add_argument('--job');group.add_argument('--project')
    p.add_argument('--json', action='store_true')
    args = p.parse_args(argv)
    result = report(args.store, job=args.job, project=args.project)
    if args.json:
        print(json.dumps(result, indent=2));return
    print('Game Maker author usage — API-equivalent estimates, NOT subscription charges')
    if result['status'] != 'ok':
        print('No matching game build.' if result['status']=='not_found' else 'No game builds yet.')
    for game in result['games']:
        print(f"{game['title']} [{game['project']}] " + _summary(game['totals']))
        if args.project or args.job:
            for build in game['builds']:
                revision = 'v'+str(build['revision']) if build['revision'] else 'unreleased'
                print(f"  {build['job']} {revision} {build['state']}: " + _summary(build['totals']))
                for a in build['attempts']:
                    print(f"    {a['phase']} {a['state']} {a['provenance']['requested_model']} / {a['provenance']['speed']}: {a['completeness']}")
    print('Combined: ' + _summary(result['totals']))
    print(result['totals']['note'])


if __name__ == '__main__':
    main()
