"""Verify what the Weekend interview, coordinator and enrolled worker settings really receive."""
import json
import unittest
import uuid

import test_weekend_projects as fixtures
import studio_prompts
import weekend_preview as preview
from weekend_codex_call import Visit, interview_context, interview_cue


class WeekendTeam(unittest.TestCase):
    def setUp(self):
        self.seat=fixtures.ProjectTests()
        self.seat.setUp()
        self.addCleanup(self.seat.doCleanups)

    def test_voice_to_core2_team_with_a_late_surprise(self):
        seat=self.seat
        key=seat.key
        v=Visit(key,'core2','','','hash',phase='connected')
        guide,info=interview_context(v)
        self.assertIn('change later',guide)
        self.assertIn('Core2',info['selectedDevice'])
        v.transcript('assistant',"Hi, I'm Cody! What's your first name for the game credit? You can skip.")
        v.transcript('user','Ari Example')
        for question,reply in (
            ('What does the player do?', 'Carry letters across a river.'),
            ('Where does your game take place?', 'A floating orchard.'),
            ('What makes it tricky?', 'Spinning bridges.'),
            ('What power helps?', 'A magical whistle.'),
            ('What reward can you earn?', 'A crystal lantern.')):
            v.transcript('assistant',question)
            v.transcript('user',reply)
        cue=interview_cue(v)
        self.assertIn('halfway',cue)
        self.assertIn('whistle',cue)
        self.assertNotIn('Ari',cue)
        self.assertFalse(v.interview_ready())
        v.transcript('assistant','How does the whistle change the last bridge?')
        v.transcript('user','It turns the bridge into a music puzzle.')
        self.assertTrue(v.probe_answered)
        v.transcript('assistant','What should we call your game?')
        v.transcript('user','Orchard Post')
        self.assertEqual(v.question_turns,6)
        self.assertTrue(v.complete())
        seat.calls.records[key]=seat.call=v
        seat.plan=(v.open_idea or v.design).copy()
        seat.seed('core2')
        prompt,=seat.guide
        self.assertNotIn('Ari Example',prompt)
        self.assertNotIn('creatorFirstName',prompt)
        self.assertIn('turns the bridge into a music puzzle',prompt)
        self.assertIn('320x240',prompt)
        self.assertIn('elapsed milliseconds',prompt)
        for item in ('RGB565', 'alternate two buffers', '33 ms', '100 ms', 'Input.pressed',
                     'new_scroller.py', 'review_motion.py', 'differentFrames', 'handheld FPS'):
            self.assertIn(item, prompt)
        self.assertIn('one bounded input replay',prompt)
        self.assertIn('three or more distinct sections',prompt)
        self.assertIn('second phase',prompt)
        self.assertIn('held button',prompt)
        self.assertIn('60–90',prompt)
        self.assertIn('session-local leaderboard',prompt)
        self.assertIn('four specialists concurrently',prompt)
        self.assertIn('independently',prompt)
        self.assertIn('Never claim work',prompt)
        self.assertNotIn('gpt-6.3-astra',prompt)
        self.assertIn('Use Fast mode',prompt)
        for role,_ in preview.SPECIALISTS:
            self.assertIn(role,prompt)
        receipt=json.loads(prompt.rsplit('\n',1)[-1])
        config=studio_prompts.workshop_agent_config(receipt['codingSettings'])
        self.assertTrue(config['agents.enabled'] and config['features.multi_agent'])
        self.assertEqual(config['agents.max_concurrent_threads_per_session'],len(preview.SPECIALISTS))
        self.assertEqual(config['agents.default_subagent_model'],'gpt-6.2-sol')
        self.assertEqual(config['agents.default_subagent_reasoning_effort'],'xhigh')
        self.assertEqual(config['model_reasoning_effort'],'xhigh')
        self.assertEqual(config['service_tier'],'fast')
        self.assertTrue(config['features.fast_mode'])
        self.assertEqual(seat.dispatch.call_count,1)

    def test_small_revisions_keep_their_scope_and_device(self):
        seat=self.seat
        _,game,_,_=seat.seed('p4')
        seat.follow(game,'features',call=str(uuid.uuid4()))
        start,edit=seat.guide
        self.assertNotIn('This is a saved revision',start)
        self.assertIn('This is a saved revision',edit)
        self.assertIn('one independent reviewer',edit)
        self.assertIn('Use the Tab5 SDK',edit)
        self.assertNotIn('320x240',edit)
        for prompt in (start, edit):
            self.assertNotIn('review_motion.py', prompt)
            self.assertNotIn('new_scroller.py', prompt)
        self.assertIn('blue key',edit)
        self.assertEqual(seat.dispatch.call_count,2)

    def test_core2_revisions_review_motion_without_generating_a_new_scroller(self):
        seat = self.seat
        _, game, _, _ = seat.seed('core2')
        seat.follow(game, 'features')
        original, edit = seat.guide
        self.assertIn('new_scroller.py', original)
        self.assertNotIn('new_scroller.py', edit)
        self.assertIn('review_motion.py', edit)
        self.assertIn('one independent reviewer', edit)
        for mode in ('features', 'remix'):
            state = {'intent':{'id':'current'}, 'targetDevice':'core2-faces',
                     'weekendVersions':{'record':{'mode':mode,'intentId':'current'}}}
            guide = preview.weekend_team(state, preview.weekend_settings())
            self.assertIn('review_motion.py', guide)
            self.assertNotIn('new_scroller.py', guide)

    def test_old_revision_cannot_reduce_a_new_games_team(self):
        state={'intent':{'id':'new'},'gameDevice':'core2-faces',
               'weekendVersions':{'older':{'mode':'remix','intentId':'old'}}}
        guide=preview.weekend_team(state,preview.weekend_settings())
        self.assertNotIn('This is a saved revision',guide)
        self.assertIn('Use gpt-6.2-sol at xhigh effort',guide)
