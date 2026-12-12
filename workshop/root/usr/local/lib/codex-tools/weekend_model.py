"""Per-station Weekend game settings, shared by Arcade and the native writer.

Only the instructor's pinned SSH session invokes the command-line interface.
A game never needs a manager connection to start. The on-disk choice is a
single allowlisted name, independent of the installer and learner accounts.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

PREFERENCE = Path('/etc/gamechangers/station/weekend-writer')
ENROLLMENT = Path('/run/gamechangers-station/status.json')
CLI = '/usr/lib/chatgpt/resources/codex.real'
STABLE = '/opt/gamechangers/codex/bin/codex'
DEFAULT = 'gpt-6.2-sol'
MODELS = {
    'gpt-6.3-astra': ('GPT-6.3 Astra', 'high'),
    DEFAULT: ('GPT-6.2 Sol', 'xhigh'),
    'gpt-6.2-astra': ('GPT-6.2 Astra', 'high'),
    'gpt-6.1-terra': ('GPT-6.1 Terra', 'high'),
    'gpt-6.1-sol': ('GPT-6.1 Sol', 'xhigh'),
    'gpt-6-astra': ('GPT-6 Astra', 'high'),
    'gpt-6-sol': ('GPT-6 Sol', 'xhigh'),
    'gpt-6-luna': ('GPT-6 Luna', 'high'),
    'gpt-5.6-luna': ('GPT-5.6 Luna', 'high'),
}


def valid(choice):
    return isinstance(choice, str) and (choice == 'default' or choice in MODELS)


def selected():
    try:
        with PREFERENCE.open(encoding='ascii', errors='replace') as stream:
            value = stream.read(65).strip()
    except FileNotFoundError:
        return 'default'
    # Treat damaged or obsolete settings like a fresh installation, so that
    # an instructor can replace them and children can still start a game.
    return value if valid(value) else 'default'


def settings(choice=None):
    choice = selected() if choice is None else choice
    model = DEFAULT if choice == 'default' else choice
    return {'model':model, 'effort':MODELS[model][1], 'serviceTier':'fast'}


def eligible(rows):
    result = set()
    for row in rows:
        name = row.get('model')
        if name not in MODELS or row.get('hidden'):
            continue
        tiers = {t.get('id') for t in row.get('serviceTiers') or []}
        efforts = {r.get('reasoningEffort') for r in row.get('supportedReasoningEfforts') or []}
        if 'priority' in tiers and MODELS[name][1] in efforts:
            result.add(name)
    return result


def enrolled(station):
    if not re.fullmatch('[0-9a-f]{32}',station):
        return False
    info = json.loads(ENROLLMENT.read_bytes())
    return info.get('stationId') == station and info.get('state') == 'approved'


def save(station, choice, expected):
    """The privileged operation has no dynamic paths, account data or imports from the learner."""
    import fcntl
    if not valid(choice) or not valid(expected) or not enrolled(station):
        return 'invalid'
    with PREFERENCE.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if selected() != expected:
            return 'changed'
        if choice == 'default':
            PREFERENCE.unlink(missing_ok=True)
        else:
            with tempfile.NamedTemporaryFile(dir=PREFERENCE.parent,delete=False) as f:
                tmp = Path(f.name)
                f.write((choice+'\n').encode('ascii'))
                f.flush()
                os.fchmod(f.fileno(),0o644)
                os.fsync(f.fileno())
            try:
                os.replace(tmp,PREFERENCE)
            finally:
                tmp.unlink(missing_ok=True)
        return 'saved' if selected() == choice else 'changed'


def catalog():
    import quick_build
    # The same signed-in native app server as Workshop. Only query inventory.
    env = {k:v for k,v in os.environ.items() if k not in ('OPENAI_API_KEY','CODEX_API_KEY','OPENAI_BASE_URL')}
    versions = [subprocess.check_output([exe,'--version'],env=env,timeout=4,text=True).strip().split()[-1]
                for exe in (CLI, STABLE)]
    with tempfile.TemporaryDirectory() as tmp:
        quick_build.ROOT = tmp
        api = quick_build.AppServer(env,executable=CLI)
        try:
            api.rpc('initialize',{'clientInfo':{'name':'weekend_models','version':'1.0'},
                'capabilities':{'experimentalApi':True}},timeout=5)
            api.send({'method':'initialized'})
            if (api.rpc('account/read',{'refreshToken':False},timeout=6).get('account') or {}).get('type')!='chatgpt':
                return versions[0],set()
            rows = api.rpc('model/list',{'limit':100},timeout=8)['data']
        finally:
            api.close()
    available = eligible(rows)
    if versions[0]!=versions[1] or not re.fullmatch(r'\d+\.\d+\.\d+',versions[0]) or tuple(map(int,versions[0].split('.'))) < (0,177,1):
        available.discard('gpt-6.3-astra')
    return versions[0],available


def manage(station, choice=None, expected=None):
    if not enrolled(station):
        return {'error':'identity'}
    if choice is not None and (not valid(choice) or not valid(expected)):
        return {'error':'invalid'}
    version, available = catalog()
    if not available:
        return {'error':'account'}
    value = selected()
    if choice is not None and (choice != 'default' and choice not in available):
        return {'error':'unavailable'}
    if choice is not None and expected != value:
        return {'error':'changed'}
    import weekend_workshop
    from voice_handoff import relay_paths, exchange
    busy = True
    try:
        # Share the launch lock with Core2, Tab5 and keyboard games. Once
        # launched, native jobs also have their own per-intent model snapshot.
        with weekend_workshop.writer_slot():
            observed = []
            for path in relay_paths():
                try:
                    owner = exchange(path,{'action':'weekend-desktop-idle'},timeout=.7)
                except (ConnectionRefusedError,FileNotFoundError):
                    # Earlier desktop sessions can leave dead socket paths.
                    continue
                if isinstance(owner,dict) and owner.get('nativeReady') is True:
                    observed.append(owner.get('idleForWeekendStart') is True)
            busy = not observed or not all(observed)
            if choice is not None:
                if busy:
                    return {'error':'busy'}
                status = subprocess.check_output(['/usr/bin/sudo','-n','/usr/bin/python3','-IB',
                    str(Path(__file__).resolve()),'save',station,choice,expected],timeout=5,text=True).strip()
                if status!='saved' or selected()!=choice:
                    return {'error':'changed'}
                value = choice
    except (OSError,ValueError):
        if choice is not None:
            return {'error':'busy'}
    return {'choice':value,'available':sorted(available),'version':version,'busy':busy}


def main(args):
    if len(args)==4 and args[0]=='save' and os.geteuid()==0:
        print(save(*args[1:]))
        return
    if os.geteuid()==0 or len(args) not in (1,3):
        raise ValueError()
    os.environ.update(HOME='/config',CODEX_HOME='/config/.codex',CODEX_NATIVE='true')
    sys.path.insert(0,'/usr/local/lib/codex-tools')
    print(json.dumps(manage(*args)))


if __name__=='__main__':
    main(sys.argv[1:])
