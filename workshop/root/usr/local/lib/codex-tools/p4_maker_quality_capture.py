"""Bounded compiled-game review evidence; no provider calls or authored test code.

Native checks retain their private filesystem. Only validated PNGs/observations
cross the sandbox boundary after successful completion; source never does.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import zlib

import p4_maker_replay as replay

PREFIX = 'P4_MAKER_QUALITY '
ROLES = ('decision_success', 'miss_or_alternative', 'recovery', 'later_variation')
MAX_WIRE = 12 * 1024 * 1024
WIDTH, HEIGHT = 768, 480
MAX_SCENARIO_STEPS = 256
QUALITY_GUIDE = ('''Also write quality.json for independent review of the compiled game, not test-only behavior. Version 1 has exactly {"version":1,"mechanic":"the player's meaningful choice and consequence", "scenarios":[{"name":"short-name","purpose":"what ordinary play demonstrates","steps":[{"frames":30,"buttons":["A"],"capture":"decision_success"}]}],"not_applicable":{}}. Steps use the same ordinary buttons/touch/frames as playtest.json; capture is optional and names one of decision_success, miss_or_alternative, recovery, later_variation. Each scenario starts from normal fresh launch; include normal opening/start inputs. Use at most two scenarios, '''
                 f'''{MAX_SCENARIO_STEPS} steps per scenario, 3600 ticks overall and eight captures. For repeated controls, use separate press and release steps through the reward. Cover each role once or explain its inapplicability in not_applicable. Use a plausible mistake or different choice and recovery when the requested game supports them; later_variation may be a later encounter, another route or changed round. Do not add enemies, lives, failure or randomization to a calm puzzle, creative tool or simple request just for this review. Explain what differs, keep normal player-facing feedback, and do not shorten the actual game for its evidence route. The independent reviewer sees real native frames, sampled motion and exact input timings; these numeric observations alone do not prove quality. Include ordinary play that exposes the authored visual presentation, meaningful animation or state transitions, and event sound or music where appropriate. Do not add decorative motion or unnecessary noise to an intentionally static or quiet game just to satisfy evidence; the reviewer assesses those choices in context.''')


def _text(value, cap):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= cap or any(ord(c) < 32 for c in value):
        raise ValueError('Quality evidence requires bounded printable descriptions.')
    return value.strip()


def load(game):
    path = Path(game)/'quality.json'
    if not path.exists():
        return None
    if path.is_symlink() or path.stat().st_size > 32768:
        raise ValueError('quality.json exceeds its bounded plan format.')
    try:
        plan = json.loads(path.read_text(), object_pairs_hook=replay._unique)
    except (UnicodeError, RecursionError) as error:
        raise ValueError('quality.json must contain ordinary UTF-8 JSON.') from error
    if (not isinstance(plan, dict) or set(plan) != {'version', 'mechanic', 'scenarios', 'not_applicable'}
            or type(plan['version']) is not int or plan['version'] != 1
            or not isinstance(plan['scenarios'], list) or not 1 <= len(plan['scenarios']) <= 2
            or not isinstance(plan['not_applicable'], dict)):
        raise ValueError('quality.json requires version 1, mechanic, scenarios and not_applicable.')
    _text(plan['mechanic'], 600)
    covered, names, ticks, captures = set(), set(), 0, 0
    for scenario in plan['scenarios']:
        if not isinstance(scenario, dict) or set(scenario) != {'name', 'purpose', 'steps'}:
            raise ValueError('Quality scenario requires name, purpose and steps.')
        name = scenario['name']
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', name) or name in names:
            raise ValueError('Quality scenario names must be distinct short identifiers.')
        names.add(name)
        _text(scenario['purpose'], 600)
        if not isinstance(scenario['steps'], list) or not 1 <= len(scenario['steps']) <= MAX_SCENARIO_STEPS:
            raise ValueError(f'Quality scenario requires 1 to {MAX_SCENARIO_STEPS} steps.')
        for step in scenario['steps']:
            if not isinstance(step, dict):
                raise ValueError('Quality steps must be input objects.')
            numeric = {k: v for k, v in step.items() if k != 'capture'}
            ticks += replay._step(numeric)[0]
            if 'capture' in step:
                role = step['capture']
                if not isinstance(role, str) or role not in ROLES or role in covered:
                    raise ValueError('Quality captures must use distinct supported roles.')
                covered.add(role)
                captures += 1
    for role, reason in plan['not_applicable'].items():
        if role not in ROLES or role in covered:
            raise ValueError('Quality role is missing, repeated or contradictory.')
        _text(reason, 400)
        covered.add(role)
    if covered != set(ROLES) or ticks > 3600 or captures > 8 or not captures:
        raise ValueError('Cover or explain all quality roles within 3600 ticks and eight captures.')
    return plan


def header(plan):
    scenarios = plan['scenarios'] if plan else []
    output = ['#define QUALITY_COUNT %d\n' % len(scenarios),
              'typedef struct {const step_t *steps;size_t count;} quality_plan_t;\n']
    for index, scenario in enumerate(scenarios):
        rows, capture = [], 0
        for step in scenario['steps']:
            frames, buttons, x, y = replay._step({k: v for k, v in step.items() if k != 'capture'})
            checkpoint = 0
            if 'capture' in step:
                capture += 1
                checkpoint = capture
            rows.append('{0,%d,%u,%d,%d,%d}' % (frames, buttons, x, y, checkpoint))
        output.append('static const step_t quality_%d[]={%s};\n' % (index, ','.join(rows)))
    refs = ['{quality_%d,sizeof(quality_%d)/sizeof(*quality_%d)}' % (n, n, n) for n in range(len(scenarios))]
    # A one-element inert array avoids nonstandard zero-sized C arrays.
    output.append('static const quality_plan_t quality_plans[]={%s};\n' % (','.join(refs) or '{NULL,0}'))
    return ''.join(output)


def _read(path, size):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError('Native quality frame is missing or has changed size.')
    return path.read_bytes()


def _png(raw, width, height):
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def _sheet(frames):
    """Two columns of exact native frames; no invented art or altered HUD."""
    width, height = WIDTH * 2, HEIGHT * ((len(frames) + 1)//2)
    blank = bytes(WIDTH * HEIGHT * 2)
    rows = bytearray()
    for top in range(0, len(frames), 2):
        pair = frames[top:top+2] + ([blank] if len(frames[top:top+2]) == 1 else [])
        for y in range(HEIGHT):
            rows.append(0)
            for frame in pair:
                source = memoryview(frame)[y*WIDTH*2:(y+1)*WIDTH*2]
                for i in range(0, len(source), 2):
                    pixel = source[i] | (source[i+1] << 8)
                    r, g, b = (pixel >> 11) & 31, (pixel >> 5) & 63, pixel & 31
                    rows.extend(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)))
    return _png(rows, width, height)


def _motion(folder, expected):
    path = folder/'motion.csv'
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 400000:
        raise ValueError('Native motion evidence is missing or oversized.')
    records = []
    for line in path.read_text().splitlines():
        row = line.split(',')
        if len(row) != 4 or not all(re.fullmatch(r'[0-9]+', value) for value in row):
            raise ValueError('Native motion evidence is malformed.')
        tick, digest, changed, sample = map(int, row)
        if tick != len(records)+1 or changed > 192*120 or sample > 48 or digest >= 2**32:
            raise ValueError('Native motion evidence is inconsistent.')
        records.append((tick, digest, changed, sample))
    if len(records) != expected:
        raise ValueError('Native motion evidence missed a simulated tick.')
    hashes = [r[1] for r in records]
    samples = [(r[0], r[3]) for r in records if r[3]]
    # Exact sampled values support inspection; change is not a quality score.
    return {'ticks': expected, 'elapsed_ms': expected*16, 'sample_grid': [192,120],
            'changed_ticks': sum(r[2] > 0 for r in records), 'unique_sampled_frames': len(set(hashes)),
            'changed_pixels_sum': sum(r[2] for r in records),
            'samples': [{'tick': tick, 'index': number, 'sha256': hashlib.sha256(_read(folder/f'motion-{number}.rgb565', 192*120*2)).hexdigest()}
                        for tick, number in samples]}


def _spread(rows, limit):
    if len(rows) <= limit:
        return rows
    return [rows[n * (len(rows) - 1) // (limit - 1)] for n in range(limit)]


def _audio(folder, expected):
    """Describe accepted SDK tones and actual mixed samples from the same update."""
    path = folder/'audio.csv'
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1500000:
        raise ValueError('Native audio evidence is missing or oversized.')
    events, sounding = [], []
    accepted = ticks = 0
    for line in path.read_text().splitlines():
        row = line.split(',')
        if not 4 <= len(row) <= 36 or not all(re.fullmatch(r'[0-9]{1,10}', part) for part in row):
            raise ValueError('Malformed native audio tick.')
        tick, peak, fingerprint, count, *tones = map(int, row)
        ticks += 1
        if (tick != ticks or tick > expected or peak > 32768 or fingerprint >= 2**32
                or count >= 2**32 or len(tones) != 4 * min(count, 8)):
            raise ValueError('Inconsistent native audio tick.')
        accepted += count
        if peak:
            sounding.append([tick, peak, fingerprint])
        for offset in range(0, len(tones), 4):
            hz, duration, volume, waveform = tones[offset:offset+4]
            if hz > 65535 or duration > 65535 or volume > 255 or waveform > 255:
                raise ValueError('Invalid native tone fields.')
            events.append([tick, hz, duration, volume, waveform, peak, fingerprint])
    if ticks != expected:
        raise ValueError('Native audio evidence missed a simulated tick.')
    if len(events) > 96:
        # Retain a representative of each cue and spread the remaining budget
        # across the route so continuous music does not bury rare effects.
        first = {}
        for index, event in enumerate(events):
            first.setdefault(tuple(event[1:5]), index)
        indices = set(_spread(list(first.values()), 48))
        rest = [i for i in range(len(events)) if i not in indices]
        indices.update(_spread(rest, 96 - len(indices)))
        events = [events[i] for i in sorted(indices)]
    return {'sample_rate_hz': 16000, 'frames_per_tick': 256,
            'scope': 'Accepted play_tone calls during updates and stereo mixer output for each 16 ms tick.',
            'tone_fields': ['tick', 'hz', 'duration_ms', 'volume', 'waveform', 'mixed_peak', 'mixed_fnv32'],
            'tone_events': events, 'accepted_tones': accepted, 'unlisted_tones': accepted-len(events),
            'non_silent_ticks': len(sounding), 'mix_sample_fields': ['tick', 'peak', 'fnv32'],
            'mix_samples': _spread(sounding, 16)}


def _filmstrip(folder, motion, take):
    """Sixteen sampled real frames in chronological order, no interpolation."""
    samples = motion['samples']
    selected = [samples[index] for index in take]
    out = bytearray(WIDTH*HEIGHT*2)
    for index, sample in enumerate(selected):
        raw = _read(folder/f"motion-{sample['index']}.rgb565", 192*120*2)
        for y in range(120):
            dest = ((index//4*120+y)*WIDTH + index%4*192)*2
            out[dest:dest+192*2] = raw[y*192*2:(y+1)*192*2]
    return bytes(out), {'role':'motion-filmstrip', 'grid':[4,4],
                        'ticks':[sample['tick'] for sample in selected]}


def emit(plan, baseline, run_scenario, observations, inputs=None):
    sheets, summaries = [], []
    labels = ('opening', 'start', 'action', 'outcome', 'restart', 'repeatAction')
    motion = _motion(baseline, observations['framesPerTrial'])
    # Four full-resolution milestones plus sampled motion across the whole route.
    indices = (0,2,3,4)
    frames = [_read(baseline/f'frame-{i}.rgb565', WIDTH*HEIGHT*2) for i in indices]
    # The safety runner releases controls for two ticks after every phase.
    # Keep references in the same timeline as its actual audio and motion logs.
    checkpoint_ticks = {'opening': 0}
    primary = (inputs or {}).get('primary')
    if primary:
        ticks = 0
        for label in (*replay.PHASES, 'repeatAction'):
            phase = primary['action' if label == 'repeatAction' else label]
            ticks += sum(step[0] for step in phase) + 2
            checkpoint_ticks[label] = ticks
        if ticks != motion['ticks']:
            raise ValueError('Native checkpoint inputs do not match the observed timeline.')
    panels = [{'role':labels[i], **observations['checkpoints'][labels[i]],
               **({'tick':checkpoint_ticks[labels[i]], 'elapsed_ms':checkpoint_ticks[labels[i]]*16}
                  if labels[i] in checkpoint_ticks else {})} for i in indices]
    samples = len(motion['samples'])
    take = sorted(set(round(n*(samples-1)/min(31,samples-1)) for n in range(min(32,samples)))) if samples > 1 else [0]
    for first in (0,16):
        if take[first:first+16]:
            frame,panel = _filmstrip(baseline,motion,take[first:first+16])
            frames.append(frame); panels.append(panel)
    if 'coldLaunchSave' in observations:
        for name in ('empty', 'restored'):
            frame = _read(baseline.parent/f'cold-{name}'/'frame-1.rgb565', WIDTH*HEIGHT*2)
            digest = hashlib.sha256(frame).hexdigest()
            if digest != observations['coldLaunchSave'][name]['sha256']:
                raise ValueError('The cold-launch comparison frame changed.')
            frames.append(frame)
            panels.append({'role': f'cold-launch-{name}', 'sha256': digest})
    sheets.append(_sheet(frames))
    summaries.append({'name':'existing-safety-route','panels':panels,'motion':motion,
                      'audio':_audio(baseline, motion['ticks']), 'inputs':inputs or {}})
    for index, scenario in enumerate(plan['scenarios'] if plan else []):
        folder = run_scenario(index)
        frames, panels, ticks = [_read(folder/'frame-0.rgb565', WIDTH*HEIGHT*2)], [{'role':'opening','tick':0}], 0
        for step in scenario['steps']:
            ticks += step['frames']
            if 'capture' in step:
                frame = _read(folder/f'frame-{len(frames)}.rgb565', WIDTH*HEIGHT*2)
                frames.append(frame)
                panels.append({'role':step['capture'],'tick':ticks,'elapsed_ms':ticks*16,
                               'sha256':hashlib.sha256(frame).hexdigest()})
        motion = _motion(folder,ticks)
        count = len(motion['samples'])
        take = sorted(set(round(n*(count-1)/min(15,count-1)) for n in range(min(16,count)))) if count > 1 else [0]
        frame,panel = _filmstrip(folder,motion,take)
        frames.append(frame); panels.append(panel)
        sheets.append(_sheet(frames))
        summaries.append({'name':scenario['name'],'purpose':scenario['purpose'],'panels':panels,
                          'inputs':scenario['steps'],'motion':motion,'audio':_audio(folder,ticks)})
    report = {'version':1,'coverage':'extended' if plan else 'baseline-only',
              'limitations':['Framebuffer changes do not establish fun, challenge or hardware frame rate.',
                             'Inputs and scenario claims are authored; review their observed consequences independently.'],
              'mechanic':plan['mechanic'] if plan else '', 'not_applicable':plan['not_applicable'] if plan else {},
              'safety':observations,'scenarios':summaries,
              'images':[{'sha256':hashlib.sha256(data).hexdigest(),'png':base64.b64encode(data).decode()} for data in sheets]}
    wire = base64.b64encode(zlib.compress(json.dumps(report,separators=(',',':')).encode(),6))
    if len(wire) > MAX_WIRE:
        raise ValueError('Native quality evidence exceeds its output budget.')
    print(PREFIX+wire.decode(),flush=True)


def _launcher_image(cart):
    # Decode the verified package's full native icon, including every palette index.
    from p4_store_icons import _artwork
    icon = _artwork(cart)
    if icon is None:
        return None
    palette = []
    for color in struct.unpack_from('<256H', icon, 16):
        r, g, b = color >> 11, (color >> 5) & 63, color & 31
        palette.append(bytes(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))))
    pixels = icon[528:]
    scanlines = b''.join(b'\0' + b''.join(palette[index] for index in pixels[y:y+128])
                         for y in range(0, len(pixels), 128))
    png = _png(scanlines, 128, 72)
    metadata = {'file':'launcher-icon.png', 'cartridge_sha256':hashlib.sha256(cart).hexdigest(),
                'section_sha256':hashlib.sha256(icon).hexdigest(), 'sha256':hashlib.sha256(png).hexdigest(),
                'width':128, 'height':72}
    return metadata, png


def save_from_log(log, job, source_digest, cartridge=None):
    if not re.fullmatch(r'[0-9a-f]{64}', source_digest):
        raise ValueError('Quality evidence requires a verified source identity.')
    wire = None
    with Path(log).open('rb') as source:
        for line in source:
            if line.startswith(PREFIX.encode()):
                if wire is not None or len(line) > MAX_WIRE + len(PREFIX) + 2:
                    raise ValueError('Duplicate or oversized native quality evidence.')
                wire = line[len(PREFIX):].strip()
    if wire is None:
        raise ValueError('The native checker did not provide compiled-game review evidence.')
    try:
        compressed = base64.b64decode(wire, validate=True)
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, MAX_WIRE+1)
        if len(raw) > MAX_WIRE or not decoder.eof or decoder.unused_data:
            raise ValueError('Invalid native quality envelope.')
        report = json.loads(raw, object_pairs_hook=replay._unique)
        images = report.pop('images')
        if (report['version'] != 1 or report['coverage'] not in ('baseline-only','extended')
                or not isinstance(images,list) or not 1 <= len(images) <= 3):
            raise ValueError('Invalid native quality report.')
        decoded = []
        for index, item in enumerate(images):
            data = base64.b64decode(item['png'],validate=True)
            if (len(data) > 4*1024*1024 or data[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
                    or len(data) < 33 or hashlib.sha256(data).hexdigest() != item['sha256']):
                raise ValueError('Invalid native review image.')
            width,height = struct.unpack('!2I',data[16:24])
            rows = 4 if index == 0 and 'coldLaunchSave' in report.get('safety', {}) else 3
            if width != WIDTH*2 or height < HEIGHT or height > HEIGHT*rows or height % HEIGHT:
                raise ValueError('Unexpected native review image dimensions.')
            decoded.append(data)
    except (KeyError,TypeError,UnicodeError,RecursionError,zlib.error) as error:
        raise ValueError('Invalid native quality evidence.') from error
    destination = Path(job)/'quality-evidence'
    if destination.exists():
        if destination.is_symlink() or not destination.is_dir():
            raise ValueError('Invalid quality evidence directory.')
        shutil.rmtree(destination)
    destination.mkdir(mode=0o700)
    report.pop('launcher_icon', None)  # Only the trusted packager supplies cartridge artwork.
    report.update(source_sha256=source_digest, images=[])
    for n,data in enumerate(decoded):
        name = f'native-{n}.png'
        (destination/name).write_bytes(data)
        report['images'].append({'file':name,'sha256':hashlib.sha256(data).hexdigest()})
    launcher = _launcher_image(cartridge) if cartridge is not None else None
    if launcher is not None:
        metadata, png = launcher
        (destination/metadata['file']).write_bytes(png)
        report['launcher_icon'] = metadata
    (destination/'evidence.json').write_text(json.dumps(report,indent=2)+'\n')
    return review_input(job,source_digest)


def review_input(job, source_digest):
    folder = Path(job)/'quality-evidence'
    path = folder/'evidence.json'
    if folder.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 200000:
        raise ValueError('Compiled-game review evidence is unavailable.')
    data = json.loads(path.read_text(), object_pairs_hook=replay._unique)
    if data.get('version') != 1 or data.get('source_sha256') != source_digest:
        raise ValueError('Compiled-game review evidence belongs to another source revision.')
    images = data.get('images')
    if not isinstance(images,list) or not 1 <= len(images) <= 3:
        raise ValueError('Compiled-game review images are unavailable.')
    paths = []
    for n,item in enumerate(images):
        if item.get('file') != f'native-{n}.png':
            raise ValueError('Invalid compiled-game review image path.')
        image = folder/item['file']
        if image.is_symlink() or not image.is_file() or image.stat().st_size > 4*1024*1024 or hashlib.sha256(image.read_bytes()).hexdigest() != item.get('sha256'):
            raise ValueError('Compiled-game review image changed after the check.')
        paths.append(image)
    if 'launcher_icon' in data:
        package = Path(job)/'output/game.P4G'
        if package.is_symlink() or not package.is_file() or not 256 < package.stat().st_size <= 512*1024:
            raise ValueError('Missing verified cartridge for launcher artwork.')
        launcher = _launcher_image(package.read_bytes())
        if launcher is None or launcher[0] != data['launcher_icon']:
            raise ValueError('Launcher artwork belongs to another cartridge.')
        metadata, png = launcher
        image = folder/metadata['file']
        if image.is_symlink() or not image.is_file() or image.stat().st_size != len(png) or image.read_bytes() != png:
            raise ValueError('Launcher artwork changed after packaging.')
        paths.append(image)
    return data, paths
