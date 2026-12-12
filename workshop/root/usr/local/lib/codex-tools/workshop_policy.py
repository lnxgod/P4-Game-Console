"""Versioned native Codex defaults and the RPC settings that preserve them.

The native desktop documents Fast as ``service_tier = "fast"`` together with
``features.fast_mode = true``. Thread settings use ``serviceTier``; the runtime
maps Fast to the provider's priority request tier. No paid request is needed to
configure or verify these defaults.
"""
from contextlib import nullcontext
import copy
import hashlib
import json
import os
from pathlib import Path
import tomllib

from workshop_agents import _atomic_private, _key_path, _locked, _same_toml, _statements

SCHEMA = 1
MARKER = 'workshop-native-policy.json'
BACKUP = 'config.before-workshop-native-policy-v1.toml'
SERVICE_TIER = 'fast'
RULE_NAME = 'workshop-packages.rules'
RULE_TEMPLATE = Path(__file__).resolve().parents[3] / 'share/codex-desktop' / RULE_NAME
DEVICE_SCHEMA = 1
DEVICE_MARKER = 'workshop-device-policy.json'
DEVICE_RULE_NAME = 'workshop-device.rules'
DEVICE_RULE_TEMPLATE = RULE_TEMPLATE.with_name(DEVICE_RULE_NAME)
CLASSROOM_ROOT = Path('/workspace/P4-Game-Console')
CLASSROOM_SCHEMA = 1
CLASSROOM_MARKER = 'workshop-classroom-policy.json'
CLASSROOM_PROFILE = 'workshop-project'
CLASSROOM_PERMISSIONS = {'extends': ':workspace', 'network': {'enabled': True,
                        'domains': {'*': 'allow', '127.0.0.1': 'allow', 'localhost': 'allow'}}}


def native():
    return os.environ.get('CODEX_NATIVE') == 'true'


def rpc_settings(project=None):
    """Fixed installed settings, never browser-supplied permissions or models."""
    result = {'permissions': ':workspace', 'approvalPolicy': 'on-request'}
    if native():
        result['serviceTier'] = SERVICE_TIER
        # The user requested no routine prompts within the classroom project
        # and already authorized its internet access. Never apply these defaults
        # to unrelated chats, arbitrary supplied paths, or the whole laptop.
        if project is not None and Path(project) == CLASSROOM_ROOT:
            result.update(permissions=CLASSROOM_PROFILE, approvalPolicy='never')
    return result


def patch_config(text, updates):
    """Patch selected scalar keys without rewriting unrelated TOML or comments."""
    try:
        original = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError('Codex configuration needs instructor attention; native defaults were not changed.') from None
    expected = copy.deepcopy(original)
    for path, value in updates.items():
        target = expected
        for key in path[:-1]:
            target = target.setdefault(key, {})
            if not isinstance(target, dict):
                raise ValueError('Composite Codex settings need instructor attention; native defaults were not changed.')
        target[path[-1]] = value
    newline = '\r\n' if '\r\n' in text else '\n'
    current = ()
    headers = {(): 0}
    first_header = None
    found = set()
    edits = []
    for start, end, equal, comment in _statements(text):
        raw = text[start:comment if comment is not None else end].strip()
        if not raw:
            continue
        if raw.startswith('['):
            array = raw.startswith('[[')
            current = _key_path(raw[2:-2] if array else raw[1:-1])
            if any(current == path or current[:len(path)] == path for path in updates):
                raise ValueError('Composite Codex settings need instructor attention; native defaults were not changed.')
            if first_header is None:
                first_header = start
            if not array:
                headers[current] = end
            continue
        if equal is None:
            raise ValueError('Codex configuration needs instructor attention; native defaults were not changed.')
        path = current + _key_path(text[start:equal])
        if path not in updates:
            if any(key[:len(path)] == path for key in updates):
                raise ValueError('Inline Codex settings need instructor attention; native defaults were not changed.')
            continue
        found.add(path)
        suffix = (' ' + text[comment:end].rstrip('\r\n')) if comment is not None else ''
        ending = newline if text[start:end].endswith('\n') else ''
        edits.append((start, end, text[start:equal+1] + ' ' + json.dumps(updates[path]) + suffix + ending))
    additions = {}
    for path, value in updates.items():
        if path in found:
            continue
        table = max((key for key in headers if path[:len(key)] == key), key=len)
        at = headers[table] if table else (first_header if first_header is not None else len(text))
        relative = '.'.join(json.dumps(key) for key in path[len(table):])
        additions.setdefault(at, []).append(relative + ' = ' + json.dumps(value) + newline)
    for at, lines in additions.items():
        prefix = '' if not text[:at] or text[:at].endswith('\n') else newline
        edits.append((at, at, prefix + ''.join(lines)))
    revised = text
    for start, end, replacement in sorted(edits, key=lambda item: (item[0], item[1]), reverse=True):
        revised = revised[:start] + replacement + revised[end:]
    try:
        parsed = tomllib.loads(revised)
    except tomllib.TOMLDecodeError:
        raise ValueError('Codex configuration could not be safely updated; native defaults were not changed.') from None
    if not _same_toml(parsed, expected):
        raise ValueError('Unrelated Codex settings would change; native defaults were not changed.')
    return revised


def policy_config(text):
    updates = {('service_tier',): SERVICE_TIER, ('features', 'fast_mode'): True}
    try:
        active = tomllib.loads(text).get('profile')
    except tomllib.TOMLDecodeError:
        raise ValueError('Codex configuration needs instructor attention; native defaults were not changed.') from None
    if active is not None:
        if not isinstance(active, str) or not active.strip():
            raise ValueError('The selected Codex profile needs instructor attention; native defaults were not changed.')
        updates[('profiles', active, 'service_tier')] = SERVICE_TIER
        updates[('profiles', active, 'features', 'fast_mode')] = True
    return patch_config(text, updates)


def classroom_config(text, active=None):
    """Project-local defaults only; global approval/network defaults are unchanged."""
    try:
        parsed = tomllib.loads(text)
        existing = parsed.get('permissions', {}).get(CLASSROOM_PROFILE)
    except (tomllib.TOMLDecodeError, AttributeError):
        raise ValueError('The classroom project configuration needs instructor attention.') from None
    if existing is not None and not _same_toml(existing, CLASSROOM_PERMISSIONS):
        raise ValueError('The classroom permission profile was customized; it was not replaced.')
    if active is not None and (not isinstance(active, str) or not active.strip()):
        raise ValueError('The selected Codex profile needs instructor attention.')
    # Do not mix legacy sandbox settings with named permissions. Preserve these
    # unusual project configurations for review instead of rewriting them.
    scopes = [()] + ([('profiles', active)] if active else [])
    for scope in scopes:
        target = parsed
        for key in scope:
            target = target.get(key, {}) if isinstance(target, dict) else {}
        if not isinstance(target, dict) or any(key in target for key in ('sandbox_mode', 'sandbox_workspace_write')):
            raise ValueError('The classroom project has legacy sandbox settings; ask your instructor to review them.')
    updates = {scope + (key,): value for scope in scopes
               for key, value in (('approval_policy', 'never'), ('default_permissions', CLASSROOM_PROFILE))}
    updates[('permissions', CLASSROOM_PROFILE, 'extends')] = ':workspace'
    updates[('permissions', CLASSROOM_PROFILE, 'network', 'enabled')] = True
    for domain, decision in CLASSROOM_PERMISSIONS['network']['domains'].items():
        updates[('permissions', CLASSROOM_PROFILE, 'network', 'domains', domain)] = decision
    return patch_config(text, updates)


def _install_classroom_policy(home):
    """One-time migration restricted to the installed classroom checkout.

    No global approval policy or network profile is selected or changed. The
    project-local profile inherits workspace filesystem protections, and only
    this preinstalled checkout is trusted to load its own local configuration.
    """
    project = CLASSROOM_ROOT
    if not project.exists():
        return False
    if project.is_symlink() or project.resolve() != project or not project.is_dir():
        raise ValueError('The classroom checkout path needs instructor attention.')
    marker = home / CLASSROOM_MARKER
    if marker.is_symlink():
        raise ValueError('The classroom policy migration paths need instructor attention.')
    if marker.exists():
        try:
            record = json.loads(marker.read_text())
            version = record.get('schema')
            if type(version) is not int or version < 0 or record.get('project') != str(project):
                raise ValueError
        except (ValueError, AttributeError):
            raise ValueError('The classroom policy migration record needs instructor attention.') from None
        if version >= CLASSROOM_SCHEMA:
            return False
    folder, global_path = project / '.codex', home / 'config.toml'
    local_path = folder / 'config.toml'
    global_backup = home / 'config.before-classroom-trust-v1.toml'
    local_backup = home / 'project-config.before-classroom-policy-v1.toml'
    if any(path.is_symlink() for path in (folder, local_path, global_path, global_backup, local_backup)):
        raise ValueError('The classroom policy paths need instructor attention.')
    def read(path):
        if not path.exists():
            return ''
        with path.open(encoding='utf-8', newline='') as source:
            return source.read()
    old_global, old_local = read(global_path), read(local_path)
    try:
        active = tomllib.loads(old_global).get('profile')
    except tomllib.TOMLDecodeError:
        raise ValueError('The Codex configuration needs instructor attention.') from None
    revised_local = classroom_config(old_local, active)
    revised_global = patch_config(old_global, {('projects', str(project), 'trust_level'): 'trusted'})
    for path, original, backup in ((global_path, old_global, global_backup), (local_path, old_local, local_backup)):
        if path.exists() and not backup.exists():
            _atomic_private(backup, original)
    folder.mkdir(mode=0o700, exist_ok=True)
    _atomic_private(local_path, revised_local)
    _atomic_private(global_path, revised_global)
    _atomic_private(marker, json.dumps({'schema': CLASSROOM_SCHEMA, 'project': str(project),
                                      'permissionProfile': CLASSROOM_PROFILE}) + '\n')
    return True


def _install_device_rule(home):
    """Independent R26 migration; never reapply Fast or package preferences."""
    marker = home / DEVICE_MARKER
    if marker.is_symlink():
        raise ValueError('The device policy migration paths need instructor attention.')
    if marker.exists():
        try:
            record = json.loads(marker.read_text())
            version = record.get('schema')
            if type(version) is not int or version < 0:
                raise ValueError
        except (ValueError, AttributeError):
            raise ValueError('The device policy migration record needs instructor attention.') from None
        if version >= DEVICE_SCHEMA:
            return False
    rules = home / 'rules'
    rule = rules / DEVICE_RULE_NAME
    if rules.is_symlink() or rule.is_symlink():
        raise ValueError('The device rule paths need instructor attention; the rule was not changed.')
    packaged = DEVICE_RULE_TEMPLATE.read_text()
    if rule.exists() and rule.read_text() != packaged:
        raise ValueError('The classroom device rule was customized. Ask an instructor to review it; it was not replaced.')
    rules.mkdir(mode=0o700, exist_ok=True)
    _atomic_private(rule, packaged)
    _atomic_private(marker, json.dumps({'schema': DEVICE_SCHEMA, 'deviceRule': DEVICE_RULE_NAME,
                                      'sha256': hashlib.sha256(packaged.encode()).hexdigest()}) + '\n')
    return True


def install_policy_defaults(home=Path('/config/.codex')):
    """One-time native migration; preserve subsequent instructor preferences."""
    if not native():
        return False
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _locked(home):
        path, marker, backup = home / 'config.toml', home / MARKER, home / BACKUP
        if marker.is_symlink():
            raise ValueError('The native policy migration paths need instructor attention.')
        if marker.exists():
            try:
                record = json.loads(marker.read_text())
                version = record.get('schema')
                if type(version) is not int or version < 0:
                    raise ValueError
            except (ValueError, AttributeError):
                raise ValueError('The native policy migration record needs instructor attention.') from None
            if version >= SCHEMA:
                device_changed = _install_device_rule(home)
                classroom_changed = _install_classroom_policy(home)
                return device_changed or classroom_changed
        if any(item.is_symlink() for item in (path, backup)):
            raise ValueError('The native policy migration paths need instructor attention.')
        with path.open(encoding='utf-8', newline='') if path.exists() else nullcontext(None) as source:
            old = source.read() if source else ''
        revised = policy_config(old)
        rules = home / 'rules'
        rule = rules / RULE_NAME
        if rules.is_symlink() or rule.is_symlink():
            raise ValueError('The package rule paths need instructor attention; native defaults were not changed.')
        packaged_rule = RULE_TEMPLATE.read_text()
        if rule.exists() and rule.read_text() != packaged_rule:
            raise ValueError('The classroom package rule was customized. Ask an instructor to review it; it was not replaced.')
        if path.exists() and not backup.exists():
            _atomic_private(backup, old)
        rules.mkdir(mode=0o700, exist_ok=True)
        _atomic_private(rule, packaged_rule)
        _atomic_private(path, revised)
        _atomic_private(marker, json.dumps({'schema': SCHEMA, 'serviceTier': SERVICE_TIER,
                                          'packageRule': RULE_NAME}) + '\n')
        _install_device_rule(home)
        _install_classroom_policy(home)
        return True
