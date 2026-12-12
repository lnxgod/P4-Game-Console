"""Run the installed motion review on good and deliberately broken Workshop games."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/'root/usr/share/codex-desktop/project-skills/core2-faces-game'
TOOLS = SKILL/'tools'


class Core2Motion(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.game = self.base/'test game'
        self.replay = self.base/'route.json'
        self.replay.write_text(json.dumps({'schema':1, 'steps':[
            {'frames':0, 'capture':'title'},
            {'frames':30, 'dtMs':33, 'buttons':['RIGHT','A'], 'capture':'moving'},
            {'frames':10, 'dtMs':33, 'capture':'rest'},
        ]}))

    def run_review(self, error=None):
        result = subprocess.run([sys.executable, '-I', '-B', TOOLS/'review_motion.py',
                                 self.game, self.replay], cwd=self.base, timeout=30,
                                capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def game_source(self, draw, advance='in.dt_ms'):
        source = self.game/'core2/main/game.cpp'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('''#include "core2_game.hpp"
using namespace core2;
int time_ms;
void game_reset() { time_ms = 0; }
unsigned game_update(Input in) {
    if (in.held & Right) time_ms += '''+advance+''';
    return in.pressed & A ? 580 : 0;
}
void game_draw(Canvas& c) {
    '''+draw+'''
    c.rect(time_ms/10, 80, 8, 8, 0xf000);
}
''')

    def test_skill_example_uses_the_capture_schema_and_real_starter(self):
        subprocess.run([sys.executable, '-I', '-B', TOOLS/'new_scroller.py', self.game,
                        '--id', 'demo', '--title', 'Demo'], check=True)
        self.replay.write_text((SKILL/'SKILL.md').read_text().split('```json\n')[1].split('```')[0])
        report = self.run_review()
        self.assertEqual(report['size'], [320,240])
        self.assertFalse(report['deviceTested'])
        self.assertEqual(report['snapshotsMatched'], 4)
        self.assertEqual(report['differentFrames'], [])
        self.assertRegex(report['sourceHash'], '^[0-9a-f]{64}$')
        self.assertEqual(report['original']['frames'], 41)
        self.assertNotEqual(report['original']['frames'], report['uneven']['frames'])
        for mode in ('original','uneven'):
            self.assertEqual(report[mode]['intervals']['recovery']['atMs'], 1353)
            self.assertEqual(report[mode]['intervals']['jump']['toneTriggers'], 1)
        self.assertEqual(self.run_review()['sourceHash'], report['sourceHash'])

    def test_state_mutation_visible_only_on_a_later_update(self):
        # Both consecutive redraws match. The captured path skips these
        # draws and makes the counter drift visible on the next update.
        self.game_source('c.clear(0); if (time_ms==66) time_ms=65;')
        self.run_review('Frame depends on how often game_draw runs at moving')

    def test_frame_based_motion_exposes_drift_while_held_button_fires_once(self):
        self.game_source('c.clear(0);', advance='30')
        report = self.run_review()
        self.assertEqual(report['differentFrames'], ['moving','rest'])
        for mode in ('original','uneven'):
            data = report[mode]['intervals']
            self.assertEqual(data['moving']['atMs'], 990)
            self.assertEqual(data['moving']['toneTriggers'], 1)
            self.assertEqual(data['rest']['longestUnchangedMs'], 330)
            self.assertEqual(data['rest']['toneTriggers'], 0)

    def test_transient_defects_between_snapshots_stop_review(self):
        for defect, message in [('if (time_ms!=66) c.clear(0);', 'Incomplete or stateful draw'),
                                ('c.clear(0); if (time_ms==66) c.pixels[width*height]=9;', 'Canvas guard overwritten'),
                                ('c.clear(0); if (time_ms==66) c.pixels[0]=++time_ms;', 'Incomplete or stateful draw')]:
            with self.subTest(defect=defect):
                self.game_source(defect)
                self.run_review(message+' at 66 ms')

    def test_reject_touch_empty_input_and_excessive_replays_before_compile(self):
        for step, expected in [({'frames':1,'touch':[0,0]},'FACES buttons'),
                               ({'frames':0},'timed step'), ({'frames':1801},'1800 frames')]:
            self.replay.write_text(json.dumps({'schema':1,'steps':[dict(step,capture='shot')]}))
            self.run_review(expected)
