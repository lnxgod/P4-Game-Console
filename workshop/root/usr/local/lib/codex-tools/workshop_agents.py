"""One-time native agent defaults without reserializing a user's TOML."""
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import tempfile
import tomllib

SCHEMA = 2
DEFAULTS = {
    'enabled': True,
    'max_concurrent_threads_per_session': 4,
    'default_subagent_model': 'gpt-6.2-sol',
    'default_subagent_reasoning_effort': 'xhigh',
}
MARKER = 'workshop-agent-defaults.json'
BACKUP = 'config.before-workshop-agents-v1.toml'


def _statements(text):
    """Yield statement spans and top-level assignment/comment offsets.

    Headers in strings and comments are deliberately invisible. Keep whole
    multiline values together so unrelated text is never rewritten.
    """
    start = 0
    equal = comment = None
    quote = None
    multiline = False
    square = curly = 0
    in_comment = False
    i = 0
    while i < len(text):
        char = text[i]
        if quote:
            if quote == '"' and char == '\\':
                i += 2
                continue
            if multiline and text.startswith(quote * 3, i):
                # TOML permits one or two content quotes before the closing
                # triple delimiter (four/five consecutive quotes).
                while i < len(text) and text[i] == quote:
                    i += 1
                quote = None
                multiline = False
                continue
            if not multiline and char == quote:
                quote = None
            i += 1
            continue
        if in_comment:
            if char != '\n':
                i += 1
                continue
            in_comment = False
        elif char in ('"', "'"):
            quote = char
            multiline = text.startswith(char * 3, i)
            i += 3 if multiline else 1
            continue
        elif char == '#':
            in_comment = True
            if square == curly == 0:
                comment = i
        elif char == '[':
            square += 1
        elif char == ']':
            square -= 1
        elif char == '{':
            curly += 1
        elif char == '}':
            curly -= 1
        elif char == '=' and square == curly == 0 and equal is None:
            equal = i
        if char == '\n' and square == curly == 0:
            yield start, i + 1, equal, comment
            start = i + 1
            equal = comment = None
        i += 1
    if start < len(text):
        yield start, len(text), equal, comment


def _key_path(key):
    value = tomllib.loads(key.strip() + ' = 0')
    path = []
    while isinstance(value, dict) and len(value) == 1:
        name, value = next(iter(value.items()))
        path.append(name)
    if value != 0:
        raise ValueError('The agent configuration needs attention.')
    return tuple(path)


def _same_toml(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_same_toml(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_same_toml(a, b) for a, b in zip(left, right))
    if isinstance(left, float) and math.isnan(left):
        return math.isnan(right)
    return left == right


def upgrade_sol(text, key_path):
    """Upgrade only a previously provisioned Sol value, preserving personal overrides."""
    original = tomllib.loads(text)
    table = original
    for key in key_path[:-1]:
        table = table.get(key, {}) if isinstance(table, dict) else {}
    if not isinstance(table, dict) or table.get(key_path[-1]) != 'gpt-6.1-sol':
        return text
    from workshop_policy import patch_config
    changes = {key_path: 'gpt-6.2-sol'}
    effort_key = 'default_subagent_reasoning_effort' if key_path[0] == 'agents' else 'model_reasoning_effort'
    # R33 installed either medium or high by default, depending on the setting.
    old_effort = 'high' if key_path[0] == 'agents' else 'medium'
    if table.get(effort_key) == old_effort:
        changes[(*key_path[:-1], effort_key)] = 'xhigh'
    return patch_config(text, changes)


def agent_config(text):
    """Patch only managed agent keys; reject ambiguous/composite forms safely."""
    try:
        original = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError('Codex config TOML needs attention; agent defaults were not changed.') from None
    agents = original.get('agents', {})
    if not isinstance(agents, dict):
        raise ValueError('The agents configuration must be a TOML table; defaults were not changed.')
    current = ()
    header_end = None
    first_header = None
    dotted_root = False
    found = set()
    edits = []
    newline = '\r\n' if '\r\n' in text else '\n'
    for start, end, equal, comment in _statements(text):
        raw = text[start:comment if comment is not None else end].strip()
        if not raw:
            continue
        if raw.startswith('['):
            array = raw.startswith('[[')
            current = _key_path(raw[2:-2] if array else raw[1:-1])
            if first_header is None:
                first_header = start
            if current == ('agents',) and not array:
                header_end = end
            continue
        if equal is None:
            raise ValueError('The agent configuration could not be safely located; defaults were not changed.')
        relative = _key_path(text[start:equal])
        path = current + relative
        if path == ('agents',):
            raise ValueError('Inline/composite agents tables need attention; defaults were not changed.')
        if current == () and len(path) > 1 and path[0] == 'agents':
            dotted_root = True
        if len(path) != 2 or path[0] != 'agents':
            continue
        key = path[1]
        if key not in DEFAULTS and key != 'max_threads':
            continue
        found.add(key)
        if key == 'max_threads':
            # The native runtime accepts the old alias, but two limits must
            # never coexist. Preserve its original text in the private backup.
            replacement = '# Workshop migrated agents.max_threads to max_concurrent_threads_per_session.' + newline
        else:
            suffix = (' ' + text[comment:end].rstrip('\r\n')) if comment is not None else ''
            ending = newline if text[start:end].endswith('\n') else ''
            replacement = text[start:equal + 1] + ' ' + json.dumps(DEFAULTS[key]) + suffix + ending
        edits.append((start, end, replacement))
    # A managed key represented by a nested table cannot safely become a
    # scalar through a line edit; refuse rather than append duplicate TOML.
    if any(key in agents and key not in found for key in (*DEFAULTS, 'max_threads')):
        raise ValueError('Composite agent settings need attention; defaults were not changed.')
    missing = [key for key in DEFAULTS if key not in found]
    if missing:
        if header_end is not None:
            at = header_end
            prefix = '' if text[:at].endswith('\n') else newline
            addition = prefix + ''.join(key + ' = ' + json.dumps(DEFAULTS[key]) + newline for key in missing)
        elif dotted_root:
            at = first_header if first_header is not None else len(text)
            prefix = '' if not text[:at] or text[:at].endswith('\n') else newline
            addition = prefix + ''.join('agents.' + key + ' = ' + json.dumps(DEFAULTS[key]) + newline for key in missing)
        else:
            at = len(text)
            prefix = '' if not text else (newline if text.endswith('\n') else newline * 2)
            addition = prefix + '[agents]' + newline + ''.join(key + ' = ' + json.dumps(DEFAULTS[key]) + newline for key in missing)
        edits.append((at, at, addition))
    revised = text
    for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        revised = revised[:start] + replacement + revised[end:]
    try:
        parsed = tomllib.loads(revised)
    except tomllib.TOMLDecodeError:
        raise ValueError('The agent configuration could not be safely updated; defaults were not changed.') from None
    expected = dict(original)
    expected_agents = dict(agents)
    expected_agents.pop('max_threads', None)
    expected_agents.update(DEFAULTS)
    expected['agents'] = expected_agents
    if not _same_toml(parsed, expected):
        raise ValueError('The agent configuration would change unrelated settings; defaults were not changed.')
    return revised


def _atomic_private(path, text):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


@contextmanager
def _locked(home):
    path = home / '.workshop-agent-defaults.lock'
    if path.is_symlink():
        raise ValueError('The agent migration lock needs attention.')
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(descriptor, 'a') as lock:
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def install_agent_defaults(home=Path('/config/.codex')):
    """Migrate once, independently of the already completed model migration."""
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _locked(home):
        path, marker = home / 'config.toml', home / MARKER
        backup = home / BACKUP
        marker_backup = home / 'workshop-agent-defaults.before-v1.json'
        if marker.is_symlink():
            raise ValueError('The agent migration paths need attention; defaults were not changed.')
        version = 0
        if marker.exists():
            try:
                with marker.open(encoding='utf-8', newline='') as source:
                    marker_text = source.read()
                record = json.loads(marker_text)
                version = record.get('schema')
                if type(version) is not int or version < 0:
                    raise ValueError
            except (ValueError, AttributeError):
                raise ValueError('The agent migration marker needs attention; defaults were not changed.') from None
            if version >= SCHEMA:
                return False
        if any(item.is_symlink() for item in (path, backup, marker_backup)):
            raise ValueError('The agent migration paths need attention; defaults were not changed.')
        if path.exists():
            with path.open(encoding='utf-8', newline='') as source:
                old = source.read()
        else:
            old = ''
        revised = upgrade_sol(old, ('agents', 'default_subagent_model')) if version == 1 else agent_config(old)
        if path.exists() and not backup.exists():
            _atomic_private(backup, old)
        if marker.exists() and not marker_backup.exists():
            _atomic_private(marker_backup, marker_text)
        _atomic_private(path, revised)
        _atomic_private(marker, json.dumps({'schema': SCHEMA, 'agents': DEFAULTS}) + '\n')
        return True
