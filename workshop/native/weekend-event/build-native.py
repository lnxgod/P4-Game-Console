#!/usr/bin/env python3
"""Build the offline Debian package and a matching overlay for a native live image."""
import argparse
import hashlib
import json
import os
import runpy
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SHARE = Path('usr/share/codex-desktop/weekend-event')
LIB = Path('usr/lib/gamechangers-weekend-arcade')
UNIT = 'gamechangers-weekend-arcade.service'
VERSION = '1.4.17'
PACKAGE = 'gamechangers-weekend-arcade'
SEAT = 'gamechangers-weekend-seat.service'
FILENAME = f'{PACKAGE}_{VERSION}_amd64.deb'
WEB = ('devices.html', 'index.html', 'app.js', 'call.js', 'open-idea.js', 'handheld-result.js', 'poster.js', 'connect.js', 'style.css', 'opening.wav', 'patrol.webp', 'rally.webp',
       'laptop.html', 'laptop.js', 'laptop.css')
MODULES = ('weekend_booth', 'weekend_brief', 'weekend_face', 'weekend_p4', 'weekend_core2', 'core2_switcher_usb',
           'weekend_author', 'weekend_model', 'weekend_play_assets', 'weekend_laptop', 'workshop_browser_game',
           'weekend_puzzle', 'weekend_original')
SKILLS = ('weekend-arcade-director', 'weekend-arcade-levels', 'weekend-arcade-artist', 'weekend-original-designer', 'weekend-original-reviewer')


def digest(path):
    with path.open('rb') as stream:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            checksum.update(chunk)
        return checksum.hexdigest()


def copy(src, dst, mode=0o644):
    if src.is_symlink() or not src.is_file():
        raise ValueError(f'Expected regular input file: {src}')
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(mode)


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    if any((out / name).exists() for name in ('root', FILENAME, 'manifest.json')):
        raise ValueError(f'Use a fresh output directory: {out}')
    source = REPO / 'root'
    with tempfile.TemporaryDirectory(prefix='weekend-native-', dir=out) as temp:
        stage = Path(temp)
        tree = stage / 'payload'
        player = runpy.run_path(str(source/'usr/local/lib/codex-tools/weekend_play_assets.py'))['FILES']
        for path, (name, _) in player.items():
            if path != '/'+name or Path(name).parent != Path('play') or (Path(name).suffix not in ('.js','.mjs','.css','.webp') and name!='play/LICENSE.quickjs.txt'):
                raise ValueError('Invalid player asset in weekend_play_assets: '+name)
        for name in (*WEB, 'play/original-check.mjs', *(name for name,_ in player.values())):
            copy(source / SHARE / 'web' / name, tree / SHARE / 'web' / name)
        # These maintenance kits prepare a device's launcher. Learner-built
        # games come only from the device-specific Codex writer.
        for path in (SHARE/'staff/core2-demo-kit.zip', SHARE/'staff/cores3-kit.zip'):
            copy(source / path, tree / path)
        for name in MODULES:
            path = name + '.py'
            copy(source / 'usr/local/lib/codex-tools' / path, tree / LIB / 'lib' / path)
        for name in SKILLS:
            copy(HERE.parent/'laptop-arcade/skills'/name/'SKILL.md', tree/SHARE/'skills'/name/'SKILL.md')
        for name, path, mode in (
                ('debian/launcher', 'usr/bin/gamechangers-weekend-arcade', 0o755),
                ('debian/prepare-core2', 'usr/bin/gamechangers-prepare-core2', 0o755),
                ('debian/gamechangers-prepare-core2.desktop', 'usr/share/applications/gamechangers-prepare-core2.desktop', 0o644),
                ('debian/'+UNIT, 'usr/lib/systemd/system/'+UNIT, 0o644),
                ('debian/'+PACKAGE+'.desktop', 'usr/share/applications/'+PACKAGE+'.desktop', 0o644),
                ('install_kiosk.py', LIB / 'install_kiosk.py', 0o644),
                ('README.md', 'usr/share/doc/'+PACKAGE+'/README.md', 0o644)):
            copy(HERE / name, tree / path, mode)
        presence = HERE.parent/'laptop-arcade/presence'
        copy(presence/'seat.py',tree/LIB/'seat.py')
        copy(presence/SEAT,tree/'usr/lib/systemd/system'/SEAT)
        for filename in ('postinst', 'prerm', 'postrm', 'control'):
            scripts = HERE/'debian' if filename == 'control' else HERE.parent/'laptop-arcade/debian'
            copy(scripts/filename, tree / 'DEBIAN' / filename,
                 0o644 if filename == 'control' else 0o755)
        env = {**os.environ, 'SOURCE_DATE_EPOCH': '0', 'PYTHONDONTWRITEBYTECODE':'1'}
        for service in ('weekend_booth', 'weekend_laptop'):
            subprocess.run([sys.executable, '-B', tree/LIB/'lib'/(service+'.py'), '--self-check'],
                           check=True, env=env)
        for entry in tree.rglob('*'):
            os.utime(entry, (0, 0))
        subprocess.run(['dpkg-deb', '--root-owner-group', '-Zxz', '-z2', '--build', tree,
                        stage / FILENAME], check=True, env=env)
        shutil.rmtree(tree / 'DEBIAN')
        # In a live SquashFS dpkg maintainer scripts never run. Enable the same
        # local systemd service here as postinst does on an installed laptop.
        wants = tree/'etc/systemd/system/multi-user.target.wants'
        wants.mkdir(parents=True)
        links = {}
        for unit in (UNIT,SEAT):
            link = wants/unit
            target = os.path.relpath(tree/'usr/lib/systemd/system'/unit,wants)
            link.symlink_to(target)
            links[str(link.relative_to(tree))] = target
        entries = {str(p.relative_to(tree)): digest(p) for p in sorted(tree.rglob('*'))
                   if p.is_file() and not p.is_symlink()}
        manifest = {'package':PACKAGE, 'version':VERSION, 'architecture':'amd64',
                    'deb':FILENAME, 'sha256':digest(stage/FILENAME), 'files':entries,
                    'liveSymlink':links}
        (stage/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        os.rename(tree, out / 'root')
        for name in (FILENAME, 'manifest.json'):
            os.rename(stage / name, out / name)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--voice-dir', type=Path, help=argparse.SUPPRESS)  # Accepted by older build scripts.
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    receipt = build(args.out.resolve())
    print(receipt['sha256'], FILENAME)
