"""Check the station source pins without classroom access or signing material."""
import hashlib
import json
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]
STATION = ROOT / 'native/station'
SHARE = ROOT / 'root/usr/share/codex-desktop'
TOOLS = ROOT / 'root/usr/local/lib/codex-tools'


class WeekendPair(unittest.TestCase):
    def test_station_update_keeps_arcade_and_matches_all_source_pins(self):
        arcade = runpy.run_path(str(ROOT / 'native/weekend-event/build-native.py'))
        companion = runpy.run_path(str(STATION / 'arcade_companion.py'))
        self.assertEqual(arcade['VERSION'], companion['VERSION'])
        self.assertIn('Version: '+arcade['VERSION']+'\n',
                      (ROOT / 'native/weekend-event/debian/control').read_text())
        pins = json.loads((STATION / 'weekend_147_core2.json').read_text())
        previous = json.loads((STATION / 'weekend_147.json').read_text())
        self.assertEqual(pins.pop(arcade['FILENAME']), previous[arcade['FILENAME']])
        guidance = runpy.run_path(str(STATION / 'install_build_guidance.py'))
        quality = guidance['PACKAGED_SKILLS']
        self.assertIn('install_build_guidance.py', pins)
        for tool in guidance['CORE2_TOOLS']:
            self.assertIn(str(quality / tool), pins)
        for name, digest in pins.items():
            with self.subTest(source=name):
                path = Path(name)
                if path.is_relative_to(quality):
                    source = SHARE / 'project-skills' / path.relative_to(quality)
                elif name == 'usr/local/lib/codex-tools/browser-player/original.js':
                    source = SHARE / 'weekend-event/web/play/original.js'
                elif path.is_relative_to('usr/share/codex-desktop'):
                    source = ROOT / 'root' / path
                else:
                    self.assertEqual(path.name, name)
                    candidates = [folder / name for folder in (STATION, TOOLS) if (folder / name).is_file()]
                    self.assertEqual(len(candidates), 1)
                    source = candidates[0]
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), digest)


if __name__ == '__main__':
    unittest.main()
