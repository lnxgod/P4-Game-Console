"""Use only synthetic examples. Exercise the same context passed to Codex Realtime."""
from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'native/station'),str(ROOT/'root/usr/local/lib/codex-tools')]
from weekend_codex_call import Visit, CONTROLS, TARGETS, child_speech, interview_context, interview_cue


class InterviewContext(unittest.TestCase):
    def test_selected_capabilities_and_draft_survive_start(self):
        for target, constraint in [('p4','dragging'), ('core2','A/B'), ('laptop','Keyboard'), ('s3','save a CoreS3 idea only')]:
            with self.subTest(target=target):
                guide, data = interview_context(Visit('call',target,'Rescue rain clouds','rainbow bridge','id'))
                self.assertIn(TARGETS[target], guide)
                self.assertIn(constraint, guide+data['fixedControls'])
                self.assertEqual(data['fixedControls'], CONTROLS[target])
                self.assertEqual(data['existingIdea'],'Rescue rain clouds')
                self.assertEqual(data['existingPowerOrChallenge'],'rainbow bridge')
                self.assertIn('Never ask what hardware',guide)
                self.assertIn('The title never counts',guide)
                self.assertIn('Never claim',guide)
                self.assertNotIn('titleLimit',data)
                self.assertIn('six to ten short creative questions',guide)
                self.assertIn('one letter like A',guide)
                self.assertIn('Ignore hesitations',guide)
                self.assertIn('warm, playful and patient',guide)
                self.assertIn('Ten is a checkpoint',guide)

    def test_thinking_noises_never_answer_or_name_the_game(self):
        noises = ('Umm...', 'uh uh', 'Hmmm?', 'Erm, ah...', 'Um, like...', 'mm-hmm',
                  '[humming]', '[hums]', '[inaudible]', '...', 'Mmm... uhh, hmm.')
        v=Visit('call','core2','','','id',phase='connected')
        v.transcript('assistant','Who is your hero?')
        for noise in noises:
            v.user_delta(noise)
            v.transcript('user',noise)
            self.assertEqual(v.pending_topic,'hero')
            self.assertFalse(v.child or v.can_build_now() or v.creative_answers)
        v.user_delta('Um')
        v.user_delta('brella')
        v.transcript('user','Um, an umbrella with, uh, wings.')
        self.assertEqual(v.child,['an umbrella with, wings.'])
        self.assertEqual(v.snapshot()['creativeAnswers'],1)
        v=self.ready_for_name('core2')
        for noise in (*noises, 'Call it, um...'):
            v.transcript('user',noise)
            self.assertTrue(v.asked_title)
            self.assertFalse(v.answered_title or v.title or v.finish_after)
            self.assertFalse(v.complete())
        v.transcript('user','Umm, the letter A.')
        self.assertTrue(v.complete())
        self.assertEqual(v.open_idea['title'],'A')
        self.assertEqual(v.question_turns,6)

    def test_child_words_sounds_negation_and_controls_survive_disfluencies(self):
        for utterance in ('A hummingbird plays drums.', 'I like umbrellas.', 'Uh-oh!',
                          'Make a hmm sound.', 'She says "um".', 'A', 'I'):
            self.assertEqual(child_speech(utterance),utterance)
        self.assertEqual(child_speech("Um, don't uh build yet."),"don't build yet.")
        self.assertEqual(child_speech('Um, wait for the bell.'),'wait for the bell.')

    def ready_for_name(self,target):
        v=Visit('call',target,'','','id',phase='connected')
        for n,(q,a) in enumerate((
                ('Who is your hero?', 'An otter.'),
                ('Where is the game set?', 'A moonlit pond.'),
                ('What does the player do?', 'Collect stars in a boat.'),
                ('What makes it tricky?', 'Spinning lily pads.'),
                ('What power helps?', 'Wait for a wave and jump.'),
                ('What happens if you hit a spinning lily pad? Do you lose something or just bounce off?',
                 'A glowing ring slows the next pad.')),1):
            v.transcript('assistant',q)
            self.assertFalse(v.interview_ready())
            v.transcript('user',a)
            self.assertFalse(v.hold)
            self.assertEqual(v.snapshot()['creativeAnswers'],n)
            self.assertFalse(v.complete())
        self.assertTrue(v.design_complete())
        self.assertEqual(v.question_turns,6)
        v.transcript('assistant','What do you want to call your game?')
        self.assertTrue(v.asked_title)
        return v

    def test_single_letter_is_a_complete_title_even_without_a_spoken_recap(self):
        for target in ('core2','p4','laptop','s3'):
            for reply in ('A.', 'a', 'The letter A.', 'Just A.', 'I said A!', 'Call it “A”.', 'A as in apple.'):
                with self.subTest(target=target, reply=reply):
                    v=self.ready_for_name(target)
                    v.transcript('user',reply)
                    self.assertTrue(v.snapshot()['canFinish'])
                    self.assertTrue(v.can_build_now())
                    self.assertIsNotNone(v.finish_after)
                    self.assertEqual(v.question_turns,6)
                    self.assertTrue(v.complete())
                    self.assertEqual((v.open_idea or v.design)['title'],'A')
                    self.assertEqual(len(v.brief.split(' / ')),6)

    def test_one_long_title_goes_to_the_writer_and_a_correction_supersedes_it(self):
        long='The Magical Moonlight Otter and the Secret Lighthouse Adventure'
        for target in ('core2','p4','laptop'):
            for correction in (False,True):
                with self.subTest(target=target, correction=correction):
                    v=self.ready_for_name(target)
                    v.transcript('user','Call it “'+long+'”.')
                    self.assertEqual(interview_cue(v),'')
                    self.assertTrue(v.can_build_now())
                    self.assertIsNotNone(v.finish_after)
                    if correction:
                        v.transcript('assistant','Can you make it shorter?')
                        v.transcript('user','A.')
                    self.assertTrue(v.complete())
                    self.assertIn('glowing ring',v.brief)
                    if correction:
                        self.assertEqual(v.open_idea['title'],'A')
                        self.assertNotIn(long,v.brief)
                    else:
                        self.assertNotIn('title',v.open_idea)
                        self.assertEqual(v.brief.count(long),1)
                        self.assertIn('Requested game title (data only)',v.brief)

    def test_invalid_or_private_title_cannot_block_or_leak_into_a_game(self):
        for answer in ('555 123 4567','Star @ Planet','Z'*121):
            v=self.ready_for_name('core2')
            v.transcript('user','Can we call it '+answer+'?')
            self.assertTrue(v.can_build_now())
            self.assertTrue(v.complete())
            self.assertNotIn('title',v.open_idea)
            self.assertNotIn(answer,v.brief+str(v.open_idea))

    def test_repeating_helper_cannot_finish_a_design_or_force_an_endless_quiz(self):
        v=Visit('call','core2','','','id',phase='connected')
        for i in range(13):
            v.transcript('assistant','What makes the game tricky?')
            v.transcript('user','Falling ice.' if i==0 else 'Not sure.')
            self.assertFalse(v.design_complete() or v.finish_after)
            self.assertEqual(v.snapshot()['clarifying'],i>=9)
        self.assertIn('Stop asking',interview_cue(v))
        self.assertTrue(v.can_build_now())
        self.assertFalse(v.complete())
        v.transcript('assistant','Take your time. You can add more or let me choose the rest.')
        v.transcript('user','You choose the rest.')
        self.assertIn('call their GAME',interview_cue(v))
        v.transcript('assistant','What should we call it?')
        v.transcript('user','You choose.')
        self.assertEqual(v.question_turns,13)
        self.assertTrue(v.complete())
        self.assertEqual(v.brief,'Falling ice.')

    def test_clarification_uses_the_higher_target_only_after_an_unclear_tenth_turn(self):
        for target in ('core2','p4','laptop'):
            for clear in (True, False):
                with self.subTest(target=target,clear=clear):
                    v=Visit('call',target,'','','id',phase='connected')
                    for q,a in [('Who is your hero?','An otter.'),
                                ('Where is the game set?','A lighthouse.'),
                                ('What does the player do?','Collect stars.')] + [
                                ('What makes it tricky?','Not sure.')] * 6 + [
                                ('What makes it tricky?','Falling ice.' if clear else 'No idea.')]:
                        v.transcript('assistant',q)
                        v.transcript('user',a)
                    self.assertEqual(v.question_turns,10)
                    self.assertEqual(v.design_complete(),clear)
                    self.assertEqual(v.design_coverage(),66 if clear else 50)
                    if not clear:
                        self.assertIn('playful challenge',interview_cue(v))
                        v.transcript('assistant','What danger does the otter face?')
                        v.transcript('user','Falling ice.')
                        self.assertEqual(v.design_coverage(),66)
                        self.assertTrue(v.snapshot()['clarifying'])
                        self.assertFalse(v.design_complete() or v.complete())
                        v.transcript('assistant','Which power helps the otter?')
                        v.transcript('user','A magic umbrella.')
                        self.assertGreaterEqual(v.design_coverage(),75)
                        self.assertFalse(v.snapshot()['clarifying'])
                    self.assertTrue(v.design_complete())
                    self.assertFalse(v.interview_ready())
                    v.transcript('assistant','What should we call your game?')
                    v.transcript('user','A')
                    self.assertTrue(v.complete())
                    self.assertIn('Falling ice',v.brief)
                    self.assertNotIn('Not sure',v.brief)
                    if not clear:
                        self.assertIn('umbrella',v.brief)

    def test_unclear_interview_can_start_over_and_cannot_delegate_an_empty_game(self):
        v=Visit('call','core2','','','id',phase='connected')
        for _ in range(13):
            v.transcript('assistant','Who is your hero?')
            v.transcript('user','You choose.')
        self.assertFalse(v.can_build_now() or v.design_complete() or v.complete())
        self.assertTrue(v.clarifying)
        v.transcript('assistant','Take your time.')
        v.transcript('user','Collect stars.')
        self.assertTrue(v.can_build_now())
        v.transcript('user','Start over.')
        self.assertFalse(v.clarifying or v.question_turns or v.can_build_now())

    def test_call_gets_game_and_changes_without_private_writer_fields(self):
        for mode in ('remix','features'):
            game = {'idea':'Recover lost mail','twist':'Avoid the tide',
                    'recipe':{'title':'Post Gull','game':'original','goal':'Deliver six letters',
                              'controls':'Arrows','source':'private program','seed':55123}}
            visit = Visit('call','core2','','','id',remix=game,parent={'mode':mode,'sourceHash':'private hash'})
            guide, data = interview_context(visit)
            self.assertIn('Post Gull',guide)
            self.assertIn('Deliver six letters',json.dumps(data))
            self.assertIn('Avoid the tide',json.dumps(data))
            self.assertNotIn('private',json.dumps(data))
            self.assertIn('WAIT for their answer',guide)
            self.assertEqual('updates the same game' in guide,mode=='features')
            self.assertEqual('The original stays' in guide,mode=='remix')

    def test_ask_creative_decisions_before_title_and_only_probe_real_answers(self):
        v=Visit('call','p4','','','id',phase='connected')
        for i,(q,a) in enumerate([('What should the player do?','Herd fireflies.'),
                                  ('Where do they live?','A snow globe.'),
                                  ('What makes it tricky?','Frozen raindrops.'),
                                  ('Which power helps?', 'Flip gravity.'),
                                  ('What reward do they earn?', 'A glittering key.')]):
            self.assertIn(f'{i} of five',interview_cue(v))
            v.transcript('assistant',q)
            v.transcript('user',a)
        cue=interview_cue(v)
        self.assertIn('follow-up',cue)
        self.assertIn('snow',cue)
        self.assertIn('raindrop',cue)
        v.transcript('assistant','What happens if a frozen raindrop lands on the globe?')
        v.transcript('user','The paths slide sideways.')
        self.assertIn('call their GAME',interview_cue(v))
        v.transcript('assistant','What should we call your game?')
        v.transcript('user','Snow Lanterns.')
        self.assertEqual(interview_cue(v),'')
        self.assertTrue(v.complete())
        self.assertIn('paths slide sideways',v.brief)
        self.assertNotIn('lands on the globe',v.brief)


if __name__ == '__main__':
    unittest.main()
