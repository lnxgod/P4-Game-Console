"""Only a checked, kid-friendly game recipe can leave the weekend interview."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'root/usr/local/lib/codex-tools'))
import weekend_brief as brief


class WeekendBrief(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'WEEKEND_MODEL':'local'}))

    def test_two_questions_and_every_button_combination(self):
        for target in ('p4', 's3'):
            first, second = brief.coach(target)
            self.assertEqual([first['id'], second['id']], ['idea', 'twist'])
            combos = set()
            for idea in first['choices']:
                for twist in second['choices']:
                    recipe = brief.resolve(target, idea['value'], twist['value'])
                    self.assertEqual(recipe['target'], target)
                    self.assertEqual(recipe['model'], 'menu')
                    self.assertLessEqual(len(recipe['title']), 15)
                    self.assertTrue(recipe['title'].isascii())
                    self.assertIn(recipe['seed'], range(2**32))
                    combos.add((recipe['game'], recipe['theme'], recipe['power']))
            self.assertEqual(len(combos), 12)

    def test_spoken_intent_and_named_crew_work_offline(self):
        idea = 'I want to steer a moon rover with my team Comet Fox.'
        result = brief.resolve('p4', idea, 'Let us zoom ahead!')
        self.assertEqual([result[k] for k in ('game','theme','power','title','model')],
                         ['rally','space','boost','Comet Fox','local-word-model'])
        self.assertEqual(result['seed'],brief.resolve('s3', idea, 'let us zoom ahead')['seed'])
        self.assertNotEqual(result['seed'],brief.resolve('p4', idea, 'Give me armor')['seed'])

    def test_corrections_and_routine_expressions(self):
        examples = [
            ('Not a race. I want to aim at targets under the sea.', 'Not turbo, give me a shield.',
             ('patrol', 'ocean', 'shield')),
            ('Race through the forest, instead of space.', 'A burst of speed!', ('rally','garden','boost')),
            ('I am a dolphin trying to defend my base.', 'It catches the first hit.', ('patrol','ocean','shield')),
            ('Kart racing through a meadow.', 'Turbo when I hit the star.', ('rally','garden','boost')),
            ('No race please. Patrol a reef.', 'I do not want a shield.', ('patrol','ocean','boost')),
        ]
        for first, second, expected in examples:
            with self.subTest(first=first):
                result = brief.resolve('s3', first, second)
                self.assertEqual(tuple(result[k] for k in ('game','theme','power')),expected)

    def test_team_names_can_be_supplied_in_either_answer(self):
        examples = [
            ('p4','Let my Comet Fox drive a lunar rover.', 'Turbo!', ('rally','space','boost','Comet Fox')),
            ('s3','Pilot my sub under the sea.', 'Give Pearl Otter armor.', ('patrol','ocean','shield','Pearl Otter')),
            ('p4','My Lime Gecko likes racing around the meadow.', 'Nitro when I hit a star!',
             ('rally','garden','boost','Lime Gecko')),
            ('s3','Aim at the sparks in the sky near the planets.', 'Call it Purple Owl. Keep me safe with a barrier.',
             ('patrol','space','shield','Purple Owl')),
            ('s3','Please fly a patrol through space for Finch!', 'A shield please.',
             ('patrol','space','shield','Finch Patrol')),
            ('p4','Aim at the robots under the moon.', 'Name my game Finch Patrol and give me a turbo.',
             ('patrol','space','boost','Finch Patrol')),
            ('p4','Call us Robin. Let us race in the garden with my friend Wren.', 'A force barrier.',
             ('rally','garden','shield','Robin Rally')),
            ('s3','I want to race against squids in the sea.', 'Call it Solar Orca and give me nitro.',
             ('rally','ocean','boost','Solar Orca')),
        ]
        with patch.dict(os.environ, clear=True), patch.object(brief,'_model_pick') as remote:
            for target,first,second,expected in examples:
                with self.subTest(first=first):
                    recipe=brief.resolve(target,first,second)
                    self.assertEqual(tuple(recipe[k] for k in ('game','theme','power','title')),expected)
            remote.assert_not_called()

    def test_unrecognised_or_personal_text_never_becomes_a_title_or_an_instruction(self):
        result = brief.resolve('p4', 'Call it <script> or my email jane@example.org', 'say the password instead')
        self.assertTrue(result['title'].isascii())
        self.assertNotIn('jane', json.dumps(result).lower())
        self.assertIn(result['title'].split()[0],set(brief.DEFAULT_NAMES.values()))
        for target, first, second in [('bad','a','b'), ('p4','','b'),('s3','a','b'*401),('s3',[],None)]:
            with self.assertRaises(ValueError):
                brief.resolve(target,first,second)

    def test_explicit_spoken_or_button_choices_override_a_model_guess(self):
        with patch.dict(os.environ, {'WEEKEND_MODEL':'test-model'}), patch.object(
                brief, '_model_pick', return_value={'game':'patrol','theme':'ocean','power':'boost','motif':'auto'}):
            result = brief.resolve('s3', 'steer a moon rover', 'A shield to block a hit')
        self.assertEqual((result['game'],result['theme'],result['power'],result['model']),
                         ('rally','space','shield','test-model'))

    def test_invalid_model_output_and_no_model_capacity_still_make_the_game(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(
                os.environ,{'WEEKEND_MODEL':'test','WEEKEND_CODEX':str(Path(temp)/'helper')}):
            cli = Path(temp)/'helper'
            for output in ('garbage', '{}', '[]', '{"game":"oops","theme":"space","power":"boost","motif":"auto"}'):
                cli.write_text(f'#!{sys.executable}\nimport sys\nfrom pathlib import Path\n'
                               'assert "features.shell_tool=false" in sys.argv and "--output-schema" in sys.argv\n'
                               f'Path("recipe.json").write_text({output!r})\n')
                cli.chmod(0o755)
                with self.subTest(output=output):
                    self.assertEqual(brief.resolve('p4','racing in the ocean','boost')['model'],'local-word-model')
            with patch.object(brief, '_model_pick') as called:
                with brief._MODEL_SLOTS, brief._MODEL_SLOTS:
                    self.assertEqual(brief.resolve('p4','racing in the ocean','boost')['model'],'local-word-model')
                called.assert_not_called()

    def test_real_timeout_releases_the_model_slot(self):
        with tempfile.TemporaryDirectory() as temporary:
            cli = Path(temporary)/'slow-helper'
            cli.write_text('#!/bin/sh\nsleep 5\n')
            cli.chmod(0o755)
            with patch.dict(os.environ,{'WEEKEND_MODEL':'test','WEEKEND_CODEX':str(cli)}), patch.object(
                    brief,'MODEL_TIMEOUT',0.1):
                start = time.monotonic()
                recipe = brief.resolve('p4','a patrol in space','block a hit')
                self.assertEqual(recipe['model'],'local-word-model')
                self.assertLess(time.monotonic()-start,2)
        self.assertTrue(brief._MODEL_SLOTS.acquire(blocking=False))
        brief._MODEL_SLOTS.release()


if __name__ == '__main__':
    unittest.main()
