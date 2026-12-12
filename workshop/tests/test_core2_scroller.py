"""Exercise the offline Froze starter exactly as installed on a Workshop station."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHARE = ROOT / 'root/usr/share/codex-desktop'
TOOL = SHARE / 'project-skills/core2-faces-game/tools/new_scroller.py'
LAB = ROOT / 'lab/core2-froze-engine'


class Core2Scroller(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.tool = self.base / TOOL.name
        shutil.copyfile(TOOL, self.tool)

    def generate(self, path, *, tool=None, title='Ridge Run', slug='ridge-run', success=True):
        result = subprocess.run([sys.executable, '-I', '-B', tool or self.tool, path,
                                 '--id', slug, '--title', title], cwd=self.base,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)

    @unittest.skipUnless(LAB.exists(), 'The public source distribution omits the engine lab')
    def test_bundle_and_generated_game_match_lab(self):
        subprocess.run([sys.executable, '-I', '-B', LAB / 'tools/sync_workshop.py', '--check'], check=True)
        original, portable = self.base / 'lab', self.base / 'station'
        self.generate(original, tool=LAB / 'tools/new_scroller.py')
        self.generate(portable)

        def contents(path):
            return {p.relative_to(path): p.read_bytes() for p in path.rglob('*') if p.is_file()}
        self.assertEqual(contents(original), contents(portable))

    def test_refuses_overwrite_and_invalid_metadata(self):
        existing = self.base / 'owned'
        existing.mkdir()
        self.generate(existing, success=False)
        (existing / '.mission-one').write_text('owner')
        (existing / 'game.json').write_text('existing metadata')
        self.generate(existing, success=False)
        self.assertEqual((existing / '.mission-one').read_text(), 'owner')
        self.assertEqual((existing / 'game.json').read_text(), 'existing metadata')
        self.assertFalse((existing / 'core2').exists())
        invalid = self.base / 'invalid'
        self.generate(invalid, title='Beyond 15 letters', success=False)
        self.generate(invalid, slug='../other', success=False)
        self.assertFalse(invalid.exists())

    def test_portable_game_on_standard_sdk_and_native_rules(self):
        game = self.base / 'scratch'
        self.generate(game)
        self.assertEqual(json.loads((game / 'game.json').read_text()), {
            'id': 'ridge-run', 'title': 'Ridge Run', 'format': 'core2-faces-esp32'})
        for flags in ([], ['-DFROZE_NATIVE']):
            with self.subTest(flags=flags):
                exe = self.base / 'scroller'
                subprocess.run(['c++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', *flags,
                                '-I', game / 'core2/main', '-I', SHARE / 'core2-faces/support',
                                ROOT / 'tests/core2_scroller.cpp', '-o', exe], check=True)
                subprocess.run([exe], check=True, timeout=10)
