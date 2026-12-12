"""Initialize the Workshop's real microphone once, independently of call capture."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess


class MicrophoneMuted(ValueError):
    pass


def _pulse(*arguments):
    result = subprocess.run(['/usr/bin/pactl', *arguments], check=True, timeout=2,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env={**os.environ, 'LC_ALL':'C'})
    return result.stdout.strip()


def physical_default():
    """Inspect only the selected real input. Never reroute to a different device."""
    name = _pulse('get-default-source')
    if not name or len(name)>512 or name.startswith(('-', '@')) or name.endswith('.monitor'):
        return None
    sources = json.loads(_pulse('-f','json','list','sources'))
    for source in sources:
        if source.get('name') != name:
            continue
        props = source.get('properties', {})
        if props.get('device.api') not in ('alsa','bluez','bluez5') or props.get('device.class') in ('monitor','filter'):
            return None
        if type(source.get('mute')) is not bool:
            return None
        return source
    return None


def input_blocked(source, wmi=Path('/sys/bus/wmi/devices')):
    ports = source.get('ports') or []
    if any(p.get('name') == source.get('active_port') and
           p.get('availability') in ('not available','no','unavailable') for p in ports):
        return True
    props=source['properties']
    if props.get('device.api')=='alsa' and props.get('device.bus')!='usb':
        for state in wmi.glob('*/dell_privacy_current_state'):
            # Dell exposes its built-in mic privacy switch as a read-only WMI state.
            if '[Microphone] [muted]' in state.read_text().splitlines():
                return True
    return False


def initialize_microphone(marker=None):
    """Migrate the old unconditional login mute, preserving subsequent Pulse preferences."""
    if marker is None:
        marker = Path.home()/'.local/state/codex-desktop/microphone-default-v1'
    try:
        marker.parent.mkdir(parents=True,exist_ok=True)
        with marker.open('a+') as state:
            fcntl.flock(state,fcntl.LOCK_EX)
            state.seek(0)
            if state.read(1):
                return True
            source = physical_default()
            if not source or input_blocked(source) or _pulse('list','short','source-outputs'):
                return False
            if source['mute']:
                _pulse('set-source-mute',source['name'],'0')
                if _pulse('get-source-mute',source['name']) != 'Mute: no':
                    return False
            state.write('initialized\n')
            return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def check_call_microphone():
    """Leave the learner's mute control and any physical privacy switch alone."""
    try:
        source = physical_default()
    except (OSError, ValueError, subprocess.SubprocessError):
        # A client may supply a USB or browser microphone outside this Pulse server.
        return
    if source is None:
        return
    try:
        blocked=source['mute'] or input_blocked(source)
    except OSError:
        blocked=True
    if blocked:
        raise MicrophoneMuted('Check the microphone key or switch and turn on Mic in Workshop, then call again.')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialize',action='store_true',required=True)
    parser.parse_args()
    raise SystemExit(0 if initialize_microphone() else 1)
