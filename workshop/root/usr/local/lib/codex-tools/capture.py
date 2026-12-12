"""Bounded, source-bound native framebuffer review; never grants human play credit."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import uuid

HARNESS = Path(__file__).resolve().parents[3]/'share/codex-desktop/capture/native_capture.c'
BUTTONS = {name:1<<n for n,name in enumerate(('UP','DOWN','LEFT','RIGHT','A','B','START','BACK'))}
BUTTONS['SELECT'] = BUTTONS['BACK']
DEFAULT_REPLAY = {'schema':1,'steps':[{'frames':0,'capture':'opening'}]}


def replay_document(value):
    if not isinstance(value,dict) or set(value)!={'schema','steps'} or type(value['schema']) is not int or value['schema']!=1:
        raise ValueError('Replay needs schema 1 and steps.')
    steps=value['steps']
    if not isinstance(steps,list) or not 1<=len(steps)<=256: raise ValueError('Use 1–256 replay steps.')
    normalized=[];labels=set();frames=0
    for item in steps:
        if not isinstance(item,dict) or set(item)-{'frames','dtMs','buttons','touch','capture'}: raise ValueError('Unknown replay step fields.')
        count=item.get('frames');dt=item.get('dtMs',16);buttons=item.get('buttons',[]);touch=item.get('touch');label=item.get('capture')
        if type(count) is not int or not 0<=count<=1800 or type(dt) is not int or not 1<=dt<=100: raise ValueError('Each step needs 0–1800 frames and dtMs 1–100.')
        if not isinstance(buttons,list) or len(buttons)>8 or any(not isinstance(b,str) or b not in BUTTONS for b in buttons) or len({BUTTONS[b] for b in buttons})!=len(buttons): raise ValueError('Use each named game button at most once.')
        if touch is not None and (not isinstance(touch,list) or len(touch)!=2 or any(type(x) is not int for x in touch) or not 0<=touch[0]<320 or not 0<=touch[1]<200): raise ValueError('Touch uses logical coordinates [0..319, 0..199].')
        if label is not None:
            if not isinstance(label,str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}',label) or label in labels: raise ValueError('Capture labels must be unique simple names (up to 48 characters).')
            labels.add(label)
        if count==0 and (not label or any(k in item for k in ('buttons','touch','dtMs'))): raise ValueError('Zero frames only captures the current frame; omit input and timing fields.')
        frames+=count
        normalized.append({'frames':0,'capture':label} if count==0 else {'frames':count,'dtMs':dt,'buttons':buttons,'touch':touch,'capture':label})
    if frames>6000 or not 1<=len(labels)<=16: raise ValueError('Replay is limited to 6000 frames and 1–16 captures.')
    return {'schema':1,'steps':normalized}


def load_replay(path=None):
    if path is None:return replay_document(DEFAULT_REPLAY)
    path=Path(path)
    # No pipes/devices/symlinks: reads are bounded before JSON parsing.
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>65536: raise ValueError('Replay must be a regular JSON file under 64 KiB.')
        with os.fdopen(fd,'rb',closefd=False) as stream: data=stream.read(65537)
        if len(data)>65536:raise ValueError('Replay exceeds 64 KiB.')
        try:return replay_document(json.loads(data))
        except (json.JSONDecodeError,UnicodeDecodeError) as error:raise ValueError('Replay must contain valid UTF-8 JSON.') from error
    finally:os.close(fd)


def regular(path, root):
    path=Path(path);root=Path(root)
    try:relative=path.relative_to(root)
    except ValueError:raise ValueError('Native build input is outside the project.')
    node=root
    for part in relative.parts:
        node=node/part
        if node.is_symlink():raise ValueError('Native capture does not follow linked game/build files.')
    if not path.is_file():raise ValueError('Missing native build input. Run workshop-mission check first.')
    return path


def compiled_inputs(project, game):
    """Only objects corresponding to current host src/*.c, never orphaned build objects."""
    project=Path(project);game=Path(game);build=project/'build-host'/('mission-'+game.name)
    sources=sorted((game/'src').glob('*.c'))
    if not sources:raise ValueError('No native game sources; run workshop-mission check first.')
    inputs=[]
    for source in sources:
        regular(source,project)
        obj=build/'CMakeFiles/p4_game_host.dir'/Path(str(source).lstrip('/'))
        inputs.append(regular(Path(str(obj)+'.o'),project))
    inputs.extend(regular(build/name,project) for name in ('p4_game_api/libp4_game_api.a','p4_game_api/p4_cp437/libp4_cp437.a'))
    return inputs


def fingerprints(project, game):
    return {str(path.relative_to(project)):hashlib.sha256(path.read_bytes()).hexdigest() for path in compiled_inputs(project,game)}


def private_directory(path):
    path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:raise ValueError('Capture storage must be a private directory owned by this user.')


def native_limits():
    # A broken game must not fill the persistent workspace with logs/core dumps.
    # Wall time is also bounded by subprocess.run; CPU/file limits cover bursts.
    import resource
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    resource.setrlimit(resource.RLIMIT_FSIZE,(16*1024*1024,16*1024*1024))
    resource.setrlimit(resource.RLIMIT_CPU,(40,40))


def write_screens(output, labels, width, height, evidence):
    from PIL import Image
    for index,label in enumerate(labels):
        raw=output/f'frame-{index:02d}.rgb565';data=raw.read_bytes()
        if len(data)!=width*height*2:raise ValueError('Native frame size did not match the descriptor.')
        rgb=bytearray(width*height*3)
        for pixel in range(width*height):
            value=data[2*pixel]|data[2*pixel+1]<<8;r=(value>>11)&31;g=(value>>5)&63;b=value&31
            rgb[3*pixel:3*pixel+3]=bytes(((r<<3)|(r>>2),(g<<2)|(g>>4),(b<<3)|(b>>2)))
        target=output/(label+'.png');Image.frombytes('RGB',(width,height),bytes(rgb)).save(target)
        evidence['screens'].append({'label':label,'path':str(target),'sha256':hashlib.sha256(target.read_bytes()).hexdigest()})
        raw.unlink()


def core2_capture(progress, state, game, replay):
    if any(step.get('touch') is not None for step in replay['steps']):
        raise ValueError('Use the gamepad buttons for a little-device replay.')
    project = progress.project
    exe = regular(project/'build-host'/('mission-'+game.name)/'core2_game_host', project)
    recorded = state['build'].get('captureInputs')
    def digest():
        return {exe.name:hashlib.sha256(exe.read_bytes()).hexdigest()}
    if digest() != recorded:
        raise ValueError('The game preview changed. Run workshop-mission check first.')
    folder = progress.directory/'captures'
    private_directory(folder)
    output = folder/str(uuid.uuid4())
    output.mkdir(mode=0o700)
    labels = [step['capture'] for step in replay['steps'] if step['capture']]
    evidence = {'schema':1, 'sourceHash':state['build']['sourceHash'], 'tutorialId':state['tutorialId'],
                'guidedChapter':state.get('guidedChapter'), 'gamePath':str(game), 'capturedAt':time.time(),
                'method':'Core2 FACES deterministic replay', 'humanPlaytest':False, 'deviceTested':False,
                'captureInputs':recorded, 'replay':replay, 'screens':[]}
    logpath = output/'capture.log'
    evidencepath = output/'evidence.json'
    try:
        script = output/'replay.txt'
        with script.open('w') as stream:
            for step in replay['steps']:
                mask = sum(BUTTONS[b] for b in step.get('buttons', []))
                print(step['frames'], step.get('dtMs', 16), mask, int(bool(step['capture'])), file=stream)
        with logpath.open('w') as log:
            subprocess.run([str(exe), '--capture', str(script), str(output)], cwd=output,
                           stdout=log, stderr=log, timeout=45, check=True, preexec_fn=native_limits)
        write_screens(output, labels, 320, 240, evidence)
        progress.assert_current()
        if progress.source_hash() != evidence['sourceHash'] or progress.read()['build'] != state['build'] or digest() != recorded:
            raise ValueError('The checked game changed during the replay.')
        evidence.update(status='captured', native={'width':320, 'height':240, 'captured':len(labels)})
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        evidence.update(status='failed', error=str(error))
        raise ValueError('The Core2 replay failed. Details: '+str(logpath)) from error
    finally:
        evidencepath.write_text(json.dumps(evidence, indent=2)+'\n')
    return {**evidence, 'evidencePath':str(evidencepath), 'logPath':str(logpath)}


def run_capture(progress, replay_path=None):
    from missions import native_test_environment
    try:replay=load_replay(replay_path)
    except OSError as error:raise ValueError('Replay could not be read as a regular file: '+str(error)) from error
    with progress.build_lock():
        progress.assert_current();state=progress.read()
        if (state.get('build') or {}).get('status')!='passed':raise ValueError('Run workshop-mission check before capturing.')
        state=progress.status();progress._require_requested_version(state)
        if not state['testsCurrent']:raise ValueError('Game source changed. Run workshop-mission check before capturing.')
        game=progress.game_dir(state);project=progress.project
        regular(game/'.mission-one',project)
        if (game/'.mission-one').read_text()!=state['learnerId']:raise ValueError('Capture is limited to this workshop’s owned game.')
        if any(p.is_symlink() for p in game.rglob('*')):raise ValueError('Native capture does not follow linked game files.')
        manifest=json.loads(regular(game/'game.json',project).read_text())
        if state.get('targetDevice') == 'core2-faces':
            if manifest.get('format') != 'core2-faces-esp32':
                raise ValueError('This game does not have a checked Core2 manifest.')
            return core2_capture(progress, state, game, replay)
        symbol=manifest.get('entry_symbol','')
        if manifest.get('format')!='p4-native-elf-v1' or manifest.get('api_version')!=1 or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',symbol):raise ValueError('Game manifest has an unsupported native descriptor.')
        if manifest.get('resource_payload'):raise ValueError('Packaged resource services are unavailable in headless capture; use the interactive runner for this game.')
        recorded=state['build'].get('captureInputs');current=fingerprints(project,game)
        if not recorded or recorded!=current:raise ValueError('Compiled capture inputs are missing or changed. Run workshop-mission check once to record this build.')
        expected=state['build']['sourceHash'];folder=progress.directory/'captures';private_directory(folder)
        output=folder/str(uuid.uuid4());output.mkdir(mode=0o700)
        evidence={'schema':1,'status':'running','sourceHash':expected,'tutorialId':state['tutorialId'],'guidedChapter':state.get('guidedChapter'),
                  'gamePath':str(game),'capturedAt':time.time(),'method':'public Game API deterministic replay','humanPlaytest':False,
                  'deviceTested':False,'captureInputs':current,'harnessHash':hashlib.sha256(HARNESS.read_bytes()).hexdigest(),'replay':replay,'screens':[]}
        logpath=output/'capture.log';evidencepath=output/'evidence.json'
        try:
            (output/'replay.json').write_text(json.dumps(replay,indent=2)+'\n')
            rows=[]
            for step in replay['steps']:
                x,y=step['touch'] if step.get('touch') is not None else (-1,-1)
                rows.append('{%d,%d,%d,%d,%d,%d}'%(step['frames'],step.get('dtMs',16),sum(BUTTONS[b] for b in step.get('buttons',[])),x,y,step['capture'] is not None))
            (output/'replay.h').write_text('typedef struct {unsigned frames,dt,buttons;int x,y,capture;} replay_step_t;\nstatic const replay_step_t REPLAY[]={'+','.join(rows)+'};\n#define REPLAY_COUNT (sizeof(REPLAY)/sizeof(REPLAY[0]))\n')
            executable=output/'native-capture'
            command=['clang','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer',
                     '-DCAPTURE_ENTRY='+symbol,'-I'+str(output),'-I'+str(project/'components/p4_game_api/include'),
                     '-I'+str(project/'components/p4_cp437/include'),str(HARNESS),*[str(p) for p in compiled_inputs(project,game)],'-lm','-o',str(executable)]
            env,leaks=native_test_environment();env['UBSAN_OPTIONS']='halt_on_error=1:print_stacktrace=1'
            env['ASAN_OPTIONS']=env.get('ASAN_OPTIONS','')+':halt_on_error=1:abort_on_error=1'
            evidence['leakCheck']='enabled' if leaks else 'unavailable-in-task-sandbox'
            with logpath.open('w') as log:
                subprocess.run(command,cwd=output,env=env,stdout=log,stderr=log,timeout=60,check=True)
                subprocess.run([str(executable)],cwd=output,env=env,stdout=log,stderr=log,timeout=45,check=True,preexec_fn=native_limits)
            lines=[line[len('P4_CAPTURE_RESULT '):] for line in logpath.read_text().splitlines() if line.startswith('P4_CAPTURE_RESULT ')]
            if len(lines)!=1:raise ValueError('Native capture did not produce one complete result.')
            native=json.loads(lines[0]);evidence['native']=native
            labels=[s['capture'] for s in replay['steps'] if s['capture']]
            if native['captured']!=len(labels):raise ValueError('The game exited before all requested frames were captured. Shorten the replay or move captures before Home/Back.')
            width,height=native['width'],native['height']
            if (width,height) not in ((320,200),(768,480)):raise ValueError('Unsupported native framebuffer dimensions.')
            write_screens(output, labels, width, height, evidence)
            progress.assert_current()
            if progress.source_hash()!=expected or fingerprints(project,game)!=current:raise ValueError('Game source or compiled inputs changed during capture; these frames are not accepted.')
            if progress.read()['build']!=state['build']:raise ValueError('Checked build changed during capture; run it again after the check completes.')
            evidence['status']='captured'
        except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
            evidence.update(status='failed',error=str(error))
            raise ValueError('Native capture failed: '+str(error)+'. Details: '+str(logpath)) from error
        finally:
            evidencepath.write_text(json.dumps(evidence,indent=2)+'\n')
        return {**evidence,'evidencePath':str(evidencepath),'logPath':str(logpath)}
