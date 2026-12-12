"""Real-time start, learner-only plan, lease/retry and late browser cancellation."""
from pathlib import Path
import importlib.util
import queue
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'native/station'),str(ROOT/'root/usr/local/lib/codex-tools')]
from weekend_codex_call import Calls, Visit, asks_to_build, creative_question, question_clause
from workshop_call_gate import preferred_voice_transport


def until(check, timeout=4):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.01)
    raise AssertionError('Timed out waiting for the simulated call')


SDP = 'v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=sendrecv\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n'


def finish_questions(transcript):
    for question,answer in (
            ('What world should we visit?', 'A crystal forest.'),
            ('Which reward can the player earn?', 'Mint stones.'),
            ('What music should we hear?', 'Ringing bells.'),
            ('What danger gets in the way?', 'Bouncing acorns.'),
            ('Which power will help?', 'A gravity flip.'),
            ('What will the mint stones reveal when you find them?', 'A hidden trail.'),
            ('What should we call your game?', 'You choose.')):
        transcript('assistant',question)
        transcript('user',answer)


class Codex:
    def __init__(self):
        self.thread = str(uuid.uuid4())
        self.messages = queue.Queue()
        self.notifications = []
        self.calls = []
        self.closed = threading.Event()
        self.account = {'type':'chatgpt'}

    def event(self, method, **params):
        self.messages.put({'method':method, 'params':{'threadId':self.thread, **params}})

    def rpc(self, method, args, timeout=10):
        self.calls.append((method, args))
        if method == 'account/read':
            return {'account':self.account}
        if method == 'thread/start':
            return {'thread':{'id':self.thread}}
        if method == 'thread/realtime/start':
            self.event('thread/realtime/started', realtimeSessionId=args['realtimeSessionId'])
            self.event('thread/realtime/sdp', sdp=SDP)
        return {}

    def send(self, message):
        self.calls.append((message['method'], message.get('params')))

    def close(self):
        self.closed.set()


class WeekendDuplex(unittest.TestCase):
    def setUp(self):
        self.cli = Codex()
        self.calls = Calls(lambda: self.cli)
        self.key = str(uuid.uuid4())
        self.args = {'callId':self.key, 'sdp':SDP, 'target':'s3', 'idea':'', 'twist':''}
        self.ident = {'callId':self.key}

    def open(self):
        self.assertEqual(self.calls.handle('start', self.args)['phase'], 'starting')
        until(lambda:self.calls.handle('status',self.ident).get('sdp'))
        self.assertEqual(self.calls.handle('status',{**self.ident,'connected':True})['phase'], 'connected')

    def tearDown(self):
        self.calls.handle('end', self.ident)

    def test_real_protocol_through_connected_interview_and_one_build(self):
        self.open()
        config = dict(self.cli.calls)
        self.assertTrue(config['thread/start']['ephemeral'])
        self.assertEqual(config['thread/start']['environments'],[])
        call = config['thread/realtime/start']
        self.assertEqual((call['voice'],call['transport']['type'], call['version']),('cove','webrtc','v3'))
        self.assertIn('CoreS3',call['initialItems'][0]['text'])
        self.assertNotIn('model',call)
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What would you like to play?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='An underwater race')
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What name do you want to give the game?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='You choose.')
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='Which power can the driver use?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Give my shark a boost')
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What should the world look like?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='A reef of glowing flowers.')
        for question,answer in [('Which obstacle slows you down?','Moving coral.'),('How do you win?','Find five pearls.')]:
            self.cli.event('thread/realtime/transcript/done',role='assistant',text=question)
            self.cli.event('thread/realtime/transcript/done',role='user',text=answer)
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What do the flowers reveal when your shark passes?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='A hidden cave.')
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='Great choice! Your game plan is ready.')
        def completed():
            result = self.calls.handle('status', self.ident)
            return result if result['phase']=='complete' else None
        result = until(completed)
        self.assertIn('underwater race',result['design']['idea'])
        self.assertEqual(result['design']['twist'],'A hidden cave.')
        self.assertIn('Give my shark a boost',self.calls.records[self.key].brief)
        self.assertNotIn('Great choice',str(result['design']))
        request = {**self.ident,'target':'s3',**result['design']}
        self.assertEqual(self.calls.handle('end',self.ident),result)
        with self.assertRaises(ValueError):
            self.calls.handle('build', {**request,'target':'p4'})
        with self.assertRaisesRegex(ValueError,'Original handheld games'):
            self.calls.handle('build',request)
        self.assertTrue(self.cli.closed.wait(1))
        self.assertFalse(any(m in ('turn/start','thread/realtime/appendAudio') for m,_ in self.cli.calls))

    def test_cancel_races_repeated_start_and_reject_other_inputs(self):
        self.calls.handle('end',self.ident)
        self.assertEqual(self.calls.handle('start',self.args),{'phase':'ended'})
        self.assertEqual(self.cli.calls,[])
        with self.assertRaises(ValueError):
            self.calls.handle('status',{**self.ident,'connected':'yes'})
        with self.assertRaises(ValueError):
            self.calls.handle('start',{**self.args,'prompt':'override'})

    def test_sign_in_failure_is_actionable_before_starting_voice(self):
        self.cli.account = None
        self.calls.handle('start', self.args)
        self.assertTrue(self.cli.closed.wait(1))
        result = self.calls.handle('status', self.ident)
        self.assertEqual(result['phase'], 'failed')
        self.assertIn('Laptop Manager', result['message'])
        self.assertNotIn('thread/start', dict(self.cli.calls))

    def test_remix_binds_original_and_needs_a_real_spoken_change(self):
        # The full-course tests also import a legacy author under this module name.
        spec=importlib.util.spec_from_file_location('r50_packaged_author', ROOT/'root/usr/local/lib/codex-tools/weekend_author.py')
        author=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(author)
        self.enterContext(patch.dict(sys.modules,{'weekend_author':author}))
        recipe=author.starter('Race in the ocean','Boost')
        parent={'recipe':recipe,'idea':'Race in the ocean','twist':'Boost'}
        self.args.update(target='laptop',remix=parent)
        self.open()
        config=dict(self.cli.calls)['thread/realtime/start']
        self.assertIn('child who is remixing',config['prompt'])
        self.assertIn(recipe['title'],config['initialItems'][0]['text'])
        with self.assertRaisesRegex(ValueError,'different game'):
            self.calls.handle('start',{**self.args,'remix':{**parent,'idea':'different'}})
        for text in ('Hello','I like it','Can we remix my game?','Build my game now',"I don't want to change anything",
                     'Keep my game just how it is','I want everything exactly the same','What were my choices?'):
            self.cli.event('thread/realtime/transcript/done',role='user',text=text)
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='Your game plan is ready.')
        until(lambda:self.cli.messages.empty())
        with self.assertRaisesRegex(ValueError,'what to change'):
            self.calls.handle('finish',self.ident)
        self.cli.event('thread/realtime/transcript/done',role='user',text='Give my racer a shield instead.')
        until(lambda:self.calls.records[self.key].design_turns)
        design=self.calls.handle('finish',self.ident)['design']
        self.assertEqual(design,dict.fromkeys(('idea','twist'),'Give my racer a shield instead.'))
        for _ in range(2):
            self.assertEqual(self.calls.handle('revision',{**self.ident,**design})['remix'],parent)
        with self.assertRaisesRegex(ValueError,'this game'):
            self.calls.handle('revision',{**self.ident,**design,'idea':'A different change'})

    def test_spoken_remix_handoff_and_unsupported_genre_need_a_choice(self):
        v=Visit(self.key,'p4','','','hash',remix={'recipe':{'title':'Otter Rally','game':'rally'}})
        v.transcript('user',"I'm not sure yet. What can I change?")
        self.assertFalse(v.complete())
        v.transcript('assistant','How about the power?')
        v.transcript('user','Swap my boost for a shield and build my remix.')
        self.assertIsNotNone(v.finish_after)
        v.transcript('assistant',"I'll keep the otter race and swap in a shield.")
        self.assertTrue(v.complete())
        v=Visit(self.key,'p4','','','hash')
        v.transcript('user','I want to make Sudoku with stars. Please build my game.')
        v.transcript('assistant','Your game plan is ready.')
        v.transcript('user','Yes, go ahead.')
        self.assertIn('Sudoku',v.snapshot()['openIdea']['idea'])
        self.assertIsNone(v.design)
        v.transcript('user','I want to try flying a patrol ship instead.')
        self.assertFalse(v.complete())
        finish_questions(v.transcript)
        self.assertTrue(v.complete())

    def test_wrong_console_and_extra_context_are_rejected_before_opening(self):
        source={'target':'p4','game':'patrol','theme':'space','power':'boost','seed':7,'title':'Comet Patrol'}
        for recipe in (source,{**source,'target':'s3','instructions':'extra'},{**source,'target':'s3','seed':False}):
            with self.assertRaises(ValueError):
                self.calls.handle('start',{**self.args,'remix':{'recipe':recipe,'idea':'','twist':''}})
        self.assertFalse(self.cli.calls)

    def test_handoff_cannot_build_without_child_input_and_correct_call(self):
        self.open()
        self.cli.event('thread/realtime/itemAdded',item={'type':'handoff_request'})
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='Your game plan is ready.')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Unrelated child',threadId=str(uuid.uuid4()))
        until(lambda:self.cli.messages.empty())
        with self.assertRaises(ValueError):
            self.calls.handle('finish',self.ident)
        self.cli.event('thread/realtime/transcript/done',role='user',text='Race through a garden. Please build my game.')
        self.cli.event('thread/realtime/itemAdded',item={'type':'delegation'})
        until(lambda:self.calls.records[self.key].design_turns)
        with self.assertRaisesRegex(ValueError,'follow-up'):
            self.calls.handle('finish',self.ident)
        finish_questions(lambda role,text:self.cli.event('thread/realtime/transcript/done',role=role,text=text))
        until(lambda:self.calls.records[self.key].interview_ready())
        self.assertEqual(self.calls.handle('finish',self.ident)['phase'],'complete')

    def test_confirmed_design_can_be_built_early_only_by_express_request(self):
        for target in ('core2','p4','laptop'):
            with self.subTest(target=target):
                v=Visit(self.key,target,'','','hash',phase='connected')
                self.calls.records[v.key]=v
                v.transcript('assistant','What should your game be called?')
                v.transcript('user','Blue Sail')
                self.assertFalse(v.snapshot()['canBuildNow'])
                v.transcript('assistant','What should your player do?')
                v.transcript('user','Race leaf boats under a bridge.')
                self.assertTrue(v.snapshot()['canBuildNow'])
                self.assertFalse(v.interview_ready())
                self.assertFalse(v.complete())
                v.user_delta(' Add a surprise')
                self.assertFalse(v.snapshot()['canBuildNow'])
                v.transcript('user','Add a bridge that turns sideways.')
                result=self.calls.handle('finish',{**self.ident,'buildNow':True})
                self.assertIn(result['phase'],('complete','open-idea'))
                self.assertEqual(self.calls.handle('finish',{**self.ident,'buildNow':True}),result)
                self.assertIn('Race leaf boats',v.brief)
                self.assertIn('turns sideways',v.brief)
                if target=='laptop':
                    plan=result.get('openIdea') or result['design']
                    self.assertEqual(self.calls.handle('open-plan',{**self.ident,**plan})['brief'],v.brief)
                with self.assertRaises(ValueError):
                    self.calls.handle('build',{**self.ident,'target':target,**(result.get('openIdea') or result['design'])})

    def test_every_handheld_game_uses_bound_workshop_plan_and_original_remix_source(self):
        from weekend_workshop import fingerprint
        for target in ('p4','core2'):
            for game in ('rally','patrol'):
                with self.subTest(target=target,game=game):
                    source={'recipe':{'game':game,'target':target,'title':'Blue Bird','seed':42,
                                      'theme':'ocean','power':'shield'},'idea':'Keep my blue bird.','twist':'Cross the reef.'}
                    v=Visit(self.key,target,'','','hash',phase='connected',remix=source)
                    self.calls.records[self.key]=v
                    v.transcript('assistant','What would you change about Blue Bird?')
                    v.transcript('user','Play an underwater harp when I reach a coral gate.')
                    result=self.calls.handle('finish',{**self.ident,'buildNow':True})
                    plan=result.get('openIdea') or result['design']
                    payload={**self.ident,'target':target,'briefHash':fingerprint(plan['idea'],plan['twist']),'poll':False}
                    with patch('weekend_workshop.start',return_value={'phase':'workshop-started','target':target}) as start:
                        self.calls.handle('workshop',payload)
                        until(lambda:v.workshop_job['phase']=='workshop-started')
                        self.calls.handle('workshop',payload)
                        self.calls.handle('workshop',{**payload,'poll':True})
                        self.assertEqual(start.call_count,1)
                        details=' '.join(start.call_args.args[3])
                        for word in ('Blue Bird','Cross the reef','underwater harp','coral gate'):
                            self.assertIn(word,details)
                        self.assertEqual(source['recipe']['power'],'shield')

    def test_native_parent_opens_existing_game_and_binds_same_project_change(self):
        from weekend_workshop import fingerprint
        origin={'mode':'features','callId':str(uuid.uuid4()),'creationId':str(uuid.uuid4()),'sourceHash':'1a'*32}
        self.args.update(target='core2',parent=origin)
        verified={**origin,'title':'River Glass','description':'Turn pieces into bridges over a winding river.'}
        with patch('weekend_projects.voice_parent',return_value=verified) as load:
            self.open()
            self.calls.handle('start',self.args)
            self.assertEqual(load.call_count,1)
            with self.assertRaisesRegex(ValueError,'different game'):
                self.calls.handle('start',{**self.args,'parent':{**origin,'mode':'remix'}})
        config=dict(self.cli.calls)['thread/realtime/start']
        self.assertIn('River Glass',config['prompt'])
        self.assertIn('updates the same game',config['prompt'])
        self.assertIn('pieces into bridges',config['initialItems'][0]['text'])
        self.assertNotIn(origin['sourceHash'],config['initialItems'][0]['text'])
        v=self.calls.records[self.key]
        v.transcript('assistant','What should we add to River Glass?')
        v.transcript('user','Show silver fish when a bridge reaches the shore.')
        def written_after_voice(*args,**kwargs):
            self.assertTrue(self.cli.closed.is_set())
            return {'phase':'workshop-started','target':'core2'}
        with patch('weekend_workshop.start',side_effect=written_after_voice) as writer:
            finished=self.calls.handle('finish',{**self.ident,'buildNow':True})
            plan=finished.get('openIdea') or finished['design']
            payload={**self.ident,'target':'core2','briefHash':fingerprint(plan['idea'],plan['twist']),'poll':False}
            # The tab left before it could POST the handoff or poll again.
            self.calls.handle('end',self.ident)
            until(lambda:v.workshop_job and v.workshop_job['phase']=='workshop-started')
            self.calls.handle('workshop',payload)
            self.calls.handle('workshop',{**payload,'poll':True})
            self.assertEqual(writer.call_count,1)
            self.assertEqual(writer.call_args.kwargs['parent'],origin)
            self.assertIn('silver fish',writer.call_args.args[3][0])

    def test_naming_a_new_board_is_a_gameplay_change_on_both_edit_paths(self):
        change=('Add a third board. Call it the Moon Garden and turn one final mirror to light up a cyan mushroom. '
                'Keep the first two boards. Please build the change now.')
        for mode in ('features','remix'):
            with self.subTest(mode=mode):
                v=Visit(self.key,'core2','','','hash',phase='connected',parent={'mode':mode},
                        remix={'recipe':{'game':'original','title':'Mirror Grove'}})
                v.transcript('assistant','What would you change about Mirror Grove?')
                v.transcript('user',change)
                self.assertFalse(v.long_title)
                self.assertEqual(v.finish_reason,'spoken-build')
                self.assertTrue(v.snapshot()['canFinish'])
                self.assertTrue(v.snapshot()['canBuildNow'])
                self.assertTrue(v.complete())
                self.assertNotIn('title',v.open_idea)
                self.assertIn('the Moon Garden',v.brief)
                self.assertIn('cyan mushroom',v.brief)
                self.assertIn('Keep the first two boards',v.brief)

    def test_explicit_whole_game_name_is_optional_for_an_existing_game(self):
        for mode,title in (('remix','Moon Path'),('features',None)):
            with self.subTest(mode=mode):
                v=Visit(self.key,'core2','','','hash',phase='connected',parent={'mode':mode},
                        remix={'recipe':{'game':'original','title':'Mirror Grove'}})
                v.transcript('user','Add one blue mirror. Rename my game to Moon Path and keep the old boards.')
                self.assertTrue(v.complete())
                self.assertEqual(v.open_idea.get('title'),title)
                self.assertIn('keep the old boards',v.brief)

    def test_edit_question_pauses_automatic_build_until_a_real_answer(self):
        for target,mode in [('core2','features'),('p4','remix'),('laptop','remix')]:
            with self.subTest(target=target,mode=mode):
                v=Visit(self.key,target,'','','hash',phase='connected',parent={'mode':mode},
                        remix={'recipe':{'game':'original','title':'Kite Fly'}})
                v.transcript('assistant','What should we change about Kite Fly?')
                v.transcript('user','Give my little kite a power.')
                self.assertIsNotNone(v.finish_after)
                v.transcript('assistant','What should the power do when the kite gets it?')
                self.assertFalse(v.snapshot()['canFinish'])
                self.assertIsNone(v.finish_after)
                self.assertTrue(v.snapshot()['canBuildNow'])
                for unclear in ("I'm not sure.",'Can you give me some ideas?', 'Can you give me examples?', 'Yeah.'):
                    v.transcript('user',unclear)
                    v.transcript('assistant','Your game plan is ready.')
                    self.assertFalse(v.complete())
                    self.assertIsNone(v.finish_after)
                v.transcript('assistant','What should your kite do')
                v.transcript('user','Turn invisible in the clouds.')
                self.assertIsNotNone(v.finish_after)
                v.transcript('assistant','When you reach the clouds, the kite disappears.')
                self.assertTrue(v.complete())
                self.assertEqual(v.brief,'Give my little kite a power. / Turn invisible in the clouds.')

    def test_late_spoken_edit_question_outlasts_old_four_second_deadline(self):
        v=Visit(self.key,'core2','','','hash',phase='connected',
                remix={'recipe':{'game':'original','title':'Glow Ferry'}})
        with patch('weekend_codex_call.time.monotonic',return_value=15.13):
            v.transcript('user','I want a new special power for my boat')
        self.assertGreater(v.finish_after,23.13)
        with patch('weekend_codex_call.time.monotonic',return_value=21.8):
            v.transcript('assistant','Nice!')
            v.helper_speaking()
            self.assertGreater(v.finish_after,29.8)
        v.transcript('assistant','What should happen when your boat gets that power?')
        self.assertIsNone(v.finish_after)
        self.assertFalse(v.complete())
        v.transcript('user','Jump over the lily pads and splash when it lands.')
        v.transcript('assistant',"Thanks—updating the game with that jump and splash power now.")
        self.assertEqual(v.finish_reason,'helper-recap')
        self.assertLessEqual(v.finish_after-time.monotonic(),1.5)
        self.assertTrue(v.complete())
        self.assertIn('splash when it lands',v.brief)

    def test_filler_only_turn_does_not_trigger_a_realtime_nudge(self):
        self.open()
        v=self.calls.records[self.key]
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What does the player do?')
        self.cli.event('thread/realtime/transcript/delta',role='user',delta='Hmm')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Hmm, uhh...')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Um, sail a boat.')
        until(lambda:v.child and self.cli.messages.empty())
        until(lambda:any(method=='thread/realtime/appendText' for method,_ in self.cli.calls))
        with self.calls.lock:
            cues=[body for method,body in self.cli.calls if method=='thread/realtime/appendText']
            self.assertEqual(len(cues),1)
            self.assertEqual(v.child,['sail a boat.'])
            self.assertEqual(v.snapshot()['creativeAnswers'],1)

    def test_remix_greeting_asks_once_and_early_provider_signal_cannot_win_the_race(self):
        source={'title':'Glow Ferry','game':'rally','target':'core2','seed':7,'theme':'garden','power':'shield'}
        self.args.update(target='core2',remix={'recipe':source,'idea':'Sail a boat','twist':''})
        self.open()
        v=self.calls.records[self.key]
        for _ in range(2):
            self.cli.event('thread/realtime/transcript/done',role='user',text='Hello')
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What should change in Glow Ferry?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Erm...')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Uh, A power for my boat.')
        self.cli.event('thread/realtime/itemAdded',item={'type':'handoff_request'})
        until(lambda:v.finish_after and self.cli.messages.empty())
        with self.calls.lock:
            cues=[body for method,body in self.cli.calls if method=='thread/realtime/appendText']
            self.assertEqual(len(cues),2)
            self.assertIn('Glow Ferry',cues[0]['text'])
            self.assertIn('controls private',cues[1]['text'])
            self.assertTrue(all(cue['role']=='developer' for cue in cues))
            self.assertEqual(v.child,['A power for my boat.'])
            self.assertGreater(v.finish_after-time.monotonic(),8)
            self.assertEqual(v.finish_reason,'answered-plan')

    def test_real_protocol_edit_clarification_ignores_late_handoff_and_interruption(self):
        source={'title':'Kite Fly','game':'rally','target':'core2','seed':7,'theme':'garden','power':'shield'}
        self.args.update(target='core2',remix={'recipe':source,'idea':'Fly a kite.','twist':''})
        self.open()
        v=self.calls.records[self.key]
        def say(role,text):
            self.cli.event('thread/realtime/transcript/done',role=role,text=text)
        say('assistant','What would you change about Kite Fly?')
        say('user','Give my little kite a power.')
        say('assistant','What should the power do?')
        self.cli.event('thread/realtime/itemAdded',item={'type':'handoff_request'})
        say('assistant','Your game plan is ready.')
        until(lambda:v.last_assistant=='Your game plan is ready.')
        self.assertIsNone(v.finish_after)
        self.assertFalse(v.interview_ready())
        say('user','Turn invisible in clouds.')
        until(lambda:v.finish_after)
        item={'realtimeSessionId':v.key,'id':'guest-extra','type':'transcriptSegment','role':'user'}
        self.cli.event('thread/realtime/item/started',item=item)
        self.cli.event('thread/realtime/itemAdded',item={'type':'delegation'})
        self.cli.event('thread/realtime/transcript/delta',role='user',delta='For only')
        say('assistant','I am sending the game to the builder.')
        self.cli.event('thread/realtime/itemAdded',item={'type':'handoff_request'})
        self.cli.event('thread/realtime/transcript/delta',role='user',delta=' two seconds')
        until(lambda:v.partial_text.endswith('two seconds') and self.cli.messages.empty())
        with self.calls.lock:
            self.assertIsNone(v.finish_after)
            self.assertFalse(v.complete(build_now=True))
        with patch('weekend_workshop.start',return_value={'phase':'workshop-started'}) as writer:
            say('user','For only two seconds.')
            until(lambda:v.finish_after)
            with self.calls.lock:
                v.finish_after=time.monotonic()-.1
            until(lambda:v.workshop_job and v.workshop_job['phase']=='workshop-started')
            self.assertEqual(writer.call_count,1)
            self.assertIn('Turn invisible in clouds. / For only two seconds.',v.brief)

    def test_edit_clarification_allows_a_deliberate_early_build(self):
        for spoken in (False,True):
            with self.subTest(spoken=spoken):
                v=Visit(self.key,'laptop','','','hash',phase='connected',
                        remix={'recipe':{'game':'original','title':'Kite Fly'}})
                v.transcript('user','Give my little kite a power.')
                v.transcript('assistant','What should the power do?')
                self.assertFalse(v.complete())
                if spoken:
                    v.transcript('user','Build it now, please.')
                    v.transcript('assistant','How long should it last?')
                    self.assertEqual(v.finish_reason,'spoken-build-now')
                    self.assertIsNotNone(v.finish_after)
                self.assertTrue(v.complete(build_now=not spoken))
                self.assertEqual(v.brief,'Give my little kite a power.')

    def test_switch_game_discards_even_an_open_draft_at_the_last_probe(self):
        for target,first in [('core2','Race a car.'),('p4','Bake cupcakes.'),('laptop','Race a car.')]:
            with self.subTest(target=target):
                v=Visit(self.key,target,'Old canyon.','Lava.','hash',phase='connected')
                for q,a in [('What game should we make?',first),('What should we call the game?','Fire Wheels'),
                            ('What world should we visit?','A moon forest.'),('What reward can you earn?','Gold nuts.')]:
                    v.transcript('assistant',q)
                    v.transcript('user',a)
                v.transcript('assistant','What power can you use?')
                v.transcript('user','A spring hop.')
                v.transcript('assistant','Which obstacle can block your way?')
                v.transcript('user','Moving stumps.')
                v.transcript('assistant','How do the gold nuts help you?')
                self.assertTrue(v.pending_probe)
                v.transcript('user','Actually make a different game instead. I want to rescue kittens.')
                self.assertFalse(v.complete())
                self.assertIsNone(v.finish_after)
                self.assertEqual((v.title,v.answered_title,v.title_offered),('',False,False))
                self.assertEqual((len(v.creative_answers),v.pending_probe,v.probe_answered),(0,False,False))
                self.assertTrue(v.can_build_now())
                self.assertEqual((v.idea,v.twist),('Old canyon.','Lava.'))
                finish_questions(v.transcript)
                self.assertTrue(v.complete())
                self.assertIn('rescue kittens',v.brief)
                for stale in (first,'Old canyon','Lava','Fire Wheels','moon forest','Gold nuts'):
                    self.assertNotIn(stale,v.brief+str(v.design)+str(v.open_idea))

    def test_start_over_is_not_a_game_and_small_corrections_keep_the_draft(self):
        v=Visit(self.key,'core2','','','hash',phase='connected')
        v.transcript('assistant','What should players do?')
        v.transcript('user','Race little boats.')
        v.transcript('user','Actually make the boat red.')
        v.transcript('user','If I miss the last buoy I start over.')
        v.transcript('user','Please change the game to be easier.')
        v.transcript('user',"Don't make a different game.")
        self.assertEqual(len(v.creative_answers),1)
        self.assertIn('Race little boats.',v.writer_turns)
        v.transcript('assistant','What happens if a boat runs aground?')
        v.transcript('user','Start over.')
        self.assertIn('Race little boats.',v.writer_turns)
        v.transcript('user',"Let's start over.")
        self.assertFalse(v.can_build_now())
        self.assertFalse(v.complete(build_now=True))
        self.assertFalse(v.writer_turns)
        self.assertFalse(v.open_idea)

    def test_declining_title_last_preserves_the_actual_design_and_finishes(self):
        for reply in ('No.', 'No thanks.', "I don't know.", 'Skip.', 'You pick.'):
            with self.subTest(reply=reply):
                v=Visit(self.key,'core2','','','hash',phase='connected')
                for q,a in [('What should we do?','Rescue kittens.'),('Which color should they be?','Silver.'),
                            ('What music will play?','Tiny bells.'),('Where are they?','A valley.'),
                            ('What gets tricky?','Storm clouds.'),('When do the bells ring?','At sunset.'),
                            ('What should we call the game?',reply)]:
                    v.transcript('assistant',q)
                    v.transcript('user',a)
                self.assertTrue(v.answered_title)
                self.assertIsNotNone(v.finish_after)
                self.assertTrue(v.complete())
                self.assertNotIn('title',v.open_idea)
                self.assertEqual(v.open_idea['twist'],'At sunset.')
                self.assertNotIn(reply,v.brief)

    def test_spoken_build_now_requires_meaningful_design(self):
        v=Visit(self.key,'core2','','','hash',phase='connected')
        v.transcript('user','Build it now')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','What does your player do?')
        v.transcript('user','Pilot a boat through a canal.')
        self.assertFalse(v.complete())
        v.transcript('assistant','What makes the canal tricky?')
        v.transcript('user','Please build it now')
        self.assertEqual(v.finish_reason,'spoken-build-now')
        self.assertTrue(v.complete())

    def test_laptop_interview_carries_its_device_and_never_builds_a_console_cartridge(self):
        self.args['target']='laptop'
        self.open()
        context = dict(self.cli.calls)['thread/realtime/start']['initialItems'][0]['text']
        self.assertIn('Dell Latitude keyboard',context)
        self.cli.event('thread/realtime/transcript/done',role='user',text='Fly a patrol and dodge jellyfish with a keyboard')
        finish_questions(lambda role,text:self.cli.event('thread/realtime/transcript/done',role=role,text=text))
        until(lambda:self.calls.records[self.key].interview_ready())
        design = self.calls.handle('finish', self.ident)['design']
        with self.assertRaisesRegex(ValueError,'keyboard'):
            self.calls.handle('build', {**self.ident, 'target':'laptop', **design})

    def test_realistic_build_request_after_short_interview(self):
        v=Visit(self.key,'p4','','','hash')
        v.transcript('user','Let me race underwater with my shark.')
        v.transcript('assistant','Would your shark rather dodge a reef or have a super power?')
        v.transcript('user','A speed boost please. Let’s build my ocean racing game.')
        self.assertIsNone(v.finish_after)
        self.assertFalse(v.complete())
        finish_questions(v.transcript)
        self.assertTrue(v.complete())
        self.assertIn('speed boost',v.brief)
        self.assertIn('underwater',v.design['idea'])

    def test_brief_is_sufficient_without_a_confirmation_or_magic_phrase(self):
        existing = Visit(self.key,'p4','A frog race','Boost','hash')
        existing.transcript('user','Hello!')
        existing.transcript('assistant','Your game plan is ready.')
        self.assertIsNone(existing.finish_after)
        self.assertFalse(existing.complete())
        v=Visit(self.key,'laptop','','','hash')
        v.transcript('user','Hello there!')
        v.transcript('assistant','Hi! What would you like to play?')
        v.transcript('user','Race my skateboard under the stars.')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','What shall we name your game?')
        v.transcript('user','Star Sprint.')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','What happens if you collect a star?')
        v.transcript('user','My wheels should glow.')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','Which obstacle makes it tricky?')
        v.transcript('user','A sleeping dragon.')
        v.transcript('assistant','Where do you play?')
        v.transcript('user','A maze of dunes.')
        v.transcript('assistant','Which prize can you earn?')
        v.transcript('user','Moon boots.')
        v.transcript('assistant','What will the dragon do when the wheels glow?')
        v.transcript('user','Lead me to the finish.')
        self.assertIsNotNone(v.finish_after)
        v.transcript('assistant','Cool, we have everything for your glowy skateboard.')
        self.assertIsNotNone(v.finish_after)
        self.assertTrue(v.complete())
        self.assertIn('wheels should glow',v.brief)
        self.assertNotIn('Cool',v.design['idea'])

    def test_explicit_pause_then_correction_or_yes_to_a_real_offer(self):
        v=Visit(self.key,'s3','','','hash')
        v.transcript('assistant','What kind of game would you like?')
        v.transcript('user','An underwater race')
        v.transcript('assistant','What name would you give this game?')
        v.transcript('user','Reef Run')
        v.transcript('assistant','What power would help your diver?')
        v.transcript('user','Boost')
        v.transcript('assistant','What is the reward?')
        v.transcript('user','Glowing pearls.')
        v.transcript('assistant','What obstacle is in the way?')
        v.transcript('user','Falling shells.')
        v.transcript('assistant','What music should we hear?')
        v.transcript('user','Reef chimes.')
        v.transcript('assistant','What secret do the pearls unlock?')
        v.transcript('user','Another reef.')
        self.assertIsNotNone(v.finish_after)
        v.transcript('user','Wait, do not build yet.')
        v.transcript('assistant','Your game plan is ready.')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','Ready to build it?')
        v.transcript('user','No, use a shield instead.')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','Would you like me to build it now?')
        v.transcript('user','Yes!')
        self.assertIsNotNone(v.finish_after)
        self.assertTrue(v.complete())
        self.assertIn('shield',v.design['twist'])
        self.assertNotIn('Yes!',v.design['twist'])

    def test_one_split_utterance_and_off_topic_yes_do_not_finish_a_game(self):
        v=Visit(self.key,'p4','','','hash')
        v.transcript('user','An underwater')
        v.transcript('user','race with a boost')
        self.assertEqual(v.design_turns,1)
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','Have you played a racing game before?')
        v.transcript('user','Yep')
        self.assertIsNone(v.finish_after)
        v.transcript('assistant','Can you hear me?')
        v.transcript('user','Can you make the shark green?')
        self.assertIsNone(v.finish_after)

    def test_a_build_request_for_a_power_is_not_the_answer_to_a_name_question(self):
        v=Visit(self.key,'p4','','','hash')
        v.transcript('assistant','What would you like to call your game?')
        v.transcript('user','I want to race under the ocean. My team is otter.')
        v.transcript('assistant','What should we call your otter racing game?')
        v.transcript('user','A speed boost, please. Let’s build my ocean racing game.')
        self.assertFalse(v.complete())
        self.assertFalse(v.early_build)
        finish_questions(v.transcript)
        self.assertTrue(v.complete())
        self.assertNotIn('title',v.design)
        self.assertIn('speed boost',v.brief)

    def test_falling_rows_are_a_keyboard_puzzle_and_an_open_handheld_idea(self):
        description="Not a racing game. I want falling shapes that I can rotate. Fill a complete row and it clears."
        for target in ('p4','core2','s3','laptop'):
            v=Visit(self.key,target,'','','hash')
            v.transcript('assistant','What should the player do?')
            v.transcript('user',description)
            v.transcript('assistant','What should we call your game?')
            v.transcript('user','Call it Prism Garden.')
            self.assertFalse(v.interview_ready())
            v.transcript('assistant','What happens when you win?')
            v.transcript('user','Four glowing rows earn a honey flower.')
            self.assertFalse(v.interview_ready())
            v.transcript('assistant','What challenge makes it harder?')
            v.transcript('user','Ice around some tiles.')
            v.transcript('assistant','What power could help?')
            v.transcript('user','Swap two gems.')
            v.transcript('assistant','What sound should a row make?')
            v.transcript('user','Glass chimes.')
            v.transcript('assistant','When should the ice melt?')
            self.assertFalse(v.interview_ready())
            v.transcript('user','A glowing flower melts it.')
            self.assertTrue(v.interview_ready())
            self.assertTrue(v.complete())
            self.assertEqual(v.game_kind,'blocks' if target=='laptop' else '')
            self.assertEqual(v.phase,'complete' if target=='laptop' else 'open-idea')
            self.assertEqual((v.design or v.open_idea)['title'],'Prism Garden')
            self.assertIn('honey flower',v.brief)
            self.assertEqual(v.snapshot()['creativeAnswers'],6)
            self.assertTrue(v.snapshot()['probeAnswered'])
            self.assertTrue(v.snapshot()['titleOffered'])

    def test_saved_puzzle_supplies_mechanics_for_goal_only_voice_request(self):
        recipe={'game':'blocks','title':'Lantern Rows','seed':17,'goal':3,'theme':'garden','pace':'cruise',
                'puzzle':{'width':8,'height':16,'tiles':'gems','pieces':['mote','pair','elbow']},
                'presentation':{'hero':'tile','light':'moonlight','sound':'bells'}}
        source={'recipe':recipe,'idea':'I want a falling-block puzzle.','twist':'Rotate shapes and clear lines.'}
        self.args.update(target='laptop',remix=source)
        self.open()
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='What would you change about Lantern Rows?')
        self.cli.event('thread/realtime/transcript/done',role='user',text="I'm not sure.")
        self.cli.event('thread/realtime/transcript/done',role='assistant',text='Would you like a higher goal or brighter tiles?')
        self.cli.event('thread/realtime/transcript/done',role='user',text='Make it five rows instead of three, please.')
        until(lambda:self.calls.records[self.key].design_turns==1)
        result=self.calls.handle('finish',self.ident)
        self.assertEqual(result['phase'],'complete')
        plan=self.calls.handle('revision',{**self.ident,**result['design']})
        self.assertEqual(plan['remix'],source)
        self.assertIn('five rows',plan['brief'])
        self.assertNotIn('Rotate shapes',plan['brief'])

    def test_question_cap_and_full_retained_open_interview(self):
        v=Visit(self.key,'laptop','','','hash')
        turns=['I want to bake pastries.','Call it Lemon Bakery.','Cookie time is the goal.']+[
            f'My favorite ingredient is spice{i}. '+('golden sugar cubes '*13) for i in range(7)]
        for i,words in enumerate(turns):
            v.transcript('assistant',('What would you like to make?','What shall we name your game?',
                         'What is the goal?')[i] if i<3 else f'Which food number {i} would you add?')
            v.transcript('user',words)
        v.transcript('assistant','How long will the golden sugar sparkle when a cookie is ready?')
        v.transcript('user','Three seconds.')
        v.transcript('assistant','Which other detail should I add?')
        self.assertLessEqual(v.question_turns,10)
        self.assertTrue(v.complete())
        self.assertEqual(v.phase,'open-idea')
        self.assertLessEqual(len(v.brief),1500)
        self.assertTrue(all(f'spice{i}' in v.brief for i in range(7)))
        self.calls.records[self.key]=v
        received=self.calls.handle('open-plan',{**self.ident,**v.open_idea})
        self.assertIn('Keyboard',received['controls'])
        self.assertEqual(received['brief'],v.brief)
        self.assertEqual(received['title'],'Lemon Bakery')
        with self.assertRaises(ValueError):
            self.calls.handle('open-plan',{**self.ident,**v.open_idea,'twist':'Use an unrelated setting.'})

    def test_firefly_optional_pronoun_title_or_skipping_is_separate_from_design(self):
        prompt='Want to give it a name, or leave it nameless for now?'
        for answer,title in (('Firefly Ferry.','Firefly Ferry'),('Leave it nameless for now.',''),('Skip that for now.','')):
            with self.subTest(answer=answer):
                v=Visit(self.key,'core2','','','hash',phase='connected')
                v.transcript('assistant','What do players do?')
                v.transcript('user','Steer a boat around a pond.')
                v.transcript('assistant',prompt)
                self.assertTrue(v.title_offered)
                v.transcript('user',answer)
                self.assertEqual(v.title,title)
                self.assertFalse(v.long_title)
                self.assertTrue(v.answered_title)
                self.assertEqual(len(v.creative_answers),1)
                self.assertNotIn(answer,v.writer_turns)
                self.assertTrue(v.complete(build_now=True))
                self.assertEqual((v.open_idea or v.design).get('title',''),title)
        for question in ("What is your character's name?",'What name do you want to give the boat in your game?',
                         'This little ferry needs a name. Want to give it a name, or leave it nameless for now?',
                         "What should we call your game's character?"):
            self.assertNotEqual(creative_question(question),'title',question)
            v=Visit(self.key,'core2','','','hash',phase='connected')
            v.transcript('assistant',question)
            v.transcript('user','Call it Copper Leaf.')
            self.assertFalse(v.title)
            self.assertIn('Call it Copper Leaf.',v.writer_turns)
        for question in ('What is your name?', 'What would you like me to call you?'):
            v=Visit(self.key,'core2','','','hash',phase='connected')
            v.transcript('assistant',question)
            v.transcript('user','Example Guest.')
            self.assertFalse(v.asked_title)
            self.assertFalse(v.child)

    def test_actual_optional_game_title_questions_are_separate(self):
        for prompt,reply,title in (
                ('That sounds magical. If you want, what would you call your game? Or we can skip naming it for now.',
                 'Lantern Garden.','Lantern Garden'),
                ('Lovely detail. Hey, if you feel like naming it, what would you call it? Or we can skip that for now.',
                 'Skip the title.','')):
            with self.subTest(prompt=prompt):
                v=Visit(self.key,'laptop','','','hash')
                v.transcript('assistant','What does the player do?')
                v.transcript('user','Rotate falling blocks and clear rows.')
                v.transcript('assistant',prompt)
                self.assertTrue(v.title_offered)
                self.assertTrue(v.asked_title)
                v.transcript('user',reply)
                self.assertTrue(v.answered_title)
                self.assertEqual(v.title,title)
                self.assertEqual(len(v.creative_answers),1)
                self.assertFalse(v.interview_ready())

    def test_actual_spoken_clarifier_after_a_design_question(self):
        q='Now, when you move with the arrow keys or WASD, what should that feel like? Smooth, snappy, something else?'
        self.assertEqual(question_clause(q),'what should that feel like')
        self.assertTrue(creative_question(q))
        self.assertEqual(creative_question('What would you call your game? Actually, which reward should players win?'),'reward')
        self.assertFalse(creative_question('What sound should your game make? Actually, what is your real name?'))

    def test_seventh_turn_puzzle_pacing_keeps_engine_and_explicit_new_game_releases_it(self):
        v=Visit(self.key,'laptop','','','hash')
        v.transcript('assistant','What does the player do?')
        v.transcript('user','I rotate falling blocks to clear full rows in a garden of purple crystals.')
        self.assertEqual(v.game_kind,'blocks')
        for guest in ('Make the purple crystals ring like soft little bells.','A petal opens every time.',
                      'Call my game Lantern Garden.','I love bent purple pieces.','They fit into tight corners.'):
            v.transcript('assistant','Tell me more.')
            v.transcript('user',guest)
        v.transcript('assistant','What should make it harder as you play?')
        v.transcript('user','The falling crystal pieces should drop faster each time I clear a row. '
                            'I want the purple garden to feel more exciting toward the end.')
        self.assertEqual(v.game_kind,'blocks')
        self.assertIsNone(v.open_idea)
        self.assertFalse(v.needs_choice)
        v.transcript('assistant','Anything else?')
        v.transcript('user','Switch the game to an original bakery that fills orders before the oven cools.')
        self.assertTrue(v.needs_choice)
        self.assertNotEqual(v.game_kind,'blocks')
        self.assertIn('bakery',v.open_idea['idea'])
        self.assertNotIn('falling',v.open_idea['idea'])
        v.transcript('assistant','How do we score?')
        v.transcript('user','One point for every happy customer.')
        self.assertTrue(v.needs_choice)

    def test_actual_difficulty_question_counts_after_an_action_question(self):
        v=Visit(self.key,'laptop','','','hash')
        v.transcript('assistant','What do players do?')
        v.transcript('user','Race snails.')
        for question in ('What should make it harder as you play?', 'How should we make the game harder?'):
            self.assertFalse(asks_to_build(question_clause(question)))
            self.assertEqual(creative_question(question),'challenge')
        v.transcript('assistant','What should make it harder as you play?')
        self.assertEqual(v.pending_topic,'challenge')
        v.transcript('user','Big hedges start moving across the track.')
        self.assertEqual(set(v.creative_answers),{'action','challenge'})
        self.assertFalse(v.hold)
        self.assertFalse(v.early_build)
        self.assertIsNone(v.finish_after)
        for consent in ('Should I build it now?', 'Shall we make the game?', 'Can we send it to the builder?',
                        'Do you want me to start building?', 'Would you like us to go ahead and build it?',
                        'Are you ready to start?', 'Want me to make your game?'):
            with self.subTest(question=consent):
                self.assertTrue(asks_to_build(question_clause(consent)))
                self.assertFalse(creative_question(consent))

    def test_new_game_requires_five_answered_questions_then_a_grounded_probe(self):
        v=Visit(self.key,'laptop','','','hash',phase='connected')
        self.calls.records[self.key]=v
        ask=lambda text:v.transcript('assistant',text)
        say=lambda text:v.transcript('user',text)
        def gated(answers):
            progress=self.calls.handle('status',self.ident)
            self.assertEqual(progress['creativeAnswers'],answers)
            self.assertFalse(progress['canFinish'])
            self.assertFalse(progress['probeAnswered'])
            self.assertFalse(v.complete())
            with self.assertRaisesRegex(ValueError,'follow-up'):
                self.calls.handle('finish',self.ident)
        ask('What is your real name?')
        say('Alex.')
        ask('What should it be called?')
        say('My nickname is Jo. Call it Melon Moon.')
        gated(0)
        ask('What does the player do?')
        say('I want to race.')
        say('Past a silver turtle.')
        ask('What does the player do?')
        say('Race around the sun.')
        ask('What device are you using?')
        say('A laptop.')
        ask('Can you hear me?')
        say('Yep.')
        gated(1)
        ask('What does the world look like?')
        say("I don't know yet.")
        gated(1)
        say('Glowing lanterns.')
        ask('What prize can the player earn?')
        say('A blue pearl.')
        gated(3)
        ask('Anything else?')
        say('Build my game now.')
        ask('What kind of music will play?')
        say('Soft bells.')
        gated(4)
        ask('What prize can the player earn?')
        say('Another blue pearl.')
        gated(4)
        ask('What obstacle will the turtle dodge?')
        say('Falling shells.')
        gated(5)
        ask('When the silver turtle finds a pearl, what should it reveal?')
        gated(5)
        say("I'm not sure.")
        gated(5)
        say('A secret tunnel under the moon.')
        self.assertTrue(v.snapshot()['probeAnswered'])
        self.assertTrue(v.snapshot()['canFinish'])
        self.assertEqual(self.calls.handle('finish',self.ident)['phase'],'complete')
        self.assertEqual(v.design['title'],'Melon Moon')
        self.assertIn('secret tunnel',v.brief)
        self.assertNotIn('Alex',v.brief)
        self.assertNotIn('Jo',v.brief)

    def test_grounding_requires_a_link_to_the_question_itself(self):
        for question,grounded in (
                ('Cool glowing lanterns. What music do you want?',False),
                ('Cool glowing lanterns, what music do you want?',False),
                ('Cool glowing lanterns—what music do you want?',False),
                ('I like those lanterns. When you are ready, what music do you want?',False),
                ('Tell me more about those lanterns—when they open all the way, what happens next?',True),
                ('Your lanterns are glowing. What changes when you touch them?',True),
                ('What melody should your lanterns play when a gate opens?',True),
                ('When a lantern opens, what sound does the player hear?',True)):
            with self.subTest(question=question):
                v=Visit(self.key,'laptop','','','hash')
                for prompt,answer in (
                        ('What will players do?','Race little foxes.'),
                        ('What does your world look like?','Glowing lanterns.'),
                        ('Which prize will players win?','Honey stars.'),
                        ('What should the game be called?','Call it Fox Parade.'),
                        ('What power would help?', 'A high jump.'),
                        ('What danger is there?', 'Tall fences.'),
                        (question,'A golden bell rings.')):
                    v.transcript('assistant',prompt)
                    v.transcript('user',answer)
                self.assertEqual(v.probe_answered,grounded)
                self.assertEqual(v.complete(),grounded)

    def test_live_conditional_flower_probe_is_accepted_only_after_an_actual_answer(self):
        v=Visit(self.key,'laptop','','','hash')
        for question,answer in (
                ('What does the player do?', 'Rotate and drop crystal pieces to fill rows.'),
                ('What is your game called?', 'Lantern Garden.'),
                ('What sound does a row make?', 'A bell chimes like a raindrop on a purple crystal.'),
                ('How do we win?', 'Clearing a whole row opens one petal. I win when the purple flower opens all the way.')):
            v.transcript('assistant',question)
            v.transcript('user',answer)
        v.transcript('assistant','What power could help?')
        v.transcript('user','Turn a crystal to gold.')
        v.transcript('assistant','Which obstacle is in the way?')
        v.transcript('user','Frost on the floor.')
        v.transcript('assistant','Tell me more about that purple flower—when it opens all the way, what happens next?')
        self.assertTrue(v.pending_probe)
        self.assertFalse(v.complete())
        v.transcript('user','Golden butterflies fly out.')
        self.assertTrue(v.probe_answered)
        self.assertTrue(v.complete())

    def test_terminal_audit_is_once_per_call_and_has_only_numeric_counts_and_enum_labels(self):
        with patch('weekend_codex_call.syslog.syslog') as sink:
            self.open()
            self.cli.event('thread/realtime/transcript/done',role='user',text='I want a secret purple castle')
            until(lambda:self.calls.records[self.key].child)
            self.cli.event('thread/realtime/error',message='private error details')
            until(lambda:self.calls.records[self.key].phase=='failed')
            self.assertEqual(self.calls.handle('end',self.ident)['terminalReason'],'provider-error')
            self.calls.handle('end',self.ident)
            self.assertEqual(sink.call_count,1)
            entry=sink.call_args.args[1]
            self.assertIn('"connected":true',entry)
            self.assertIn('"reason":"provider-error"',entry)
            for private in (self.key,'purple','castle','private error'):
                self.assertNotIn(private,entry)

    def prepare_final_probe(self):
        self.open()
        v=self.calls.records[self.key]
        for question,answer in (
                ('What should players do?', 'Race snails.'),
                ('What should we call this game?', 'You choose.'),
                ('What do the prizes look like?', 'Gold petals.'),
                ('What makes it tricky?', 'Slippery stones.'),
                ('What special power helps?', 'Float over mud.'),
                ('What music can we hear?', 'Silver bells.')):
            v.transcript('assistant',question)
            v.transcript('user',answer)
        v.transcript('assistant','When a snail collects a petal, what happens next?')
        self.assertTrue(v.pending_probe)
        return v

    def test_firefly_final_probe_completes_without_button_or_provider_done(self):
        self.args['target']='core2'
        self.open()
        v=self.calls.records[self.key]
        for question,answer in (
                ("Hey! So, what's the world or place your game takes place in?",
                 'I steer a little ferry across a moonlit pond. I collect tiny fireflies and bring them back to the glowing dock.'),
                ('Ooh, okay, I love that. So, what do you wanna call your game? Or you can skip naming it for now if you want.',
                 'Call my game Firefly Ferry.'),
                ('Firefly Ferry. Great. What does the player do most of the time?',
                 'The last firefly leaves a golden trail to the safe dock for three seconds. That helps me find my way home through the dark.'),
                ('Which reward do you want?', 'A lantern on my boat.'),
                ('What power can it use?', 'A burst of speed.'),
                ("Thanks, I'm picturing it. What should make it tricky or tense while you're rowing?",
                 'A little glass bell plays a higher note for each firefly I safely bring home. The last one rings twice.')):
            self.cli.event('thread/realtime/transcript/done',role='assistant',text=question)
            self.cli.event('thread/realtime/transcript/done',role='user',text=answer)
        self.cli.event('thread/realtime/transcript/done',role='assistant',
                       text='Got it. When that glass bell rings twice, what choice or surprise should that trigger?')
        until(lambda:v.pending_probe)
        for words in ('The bell always rings once for each safe firefly.',
                      ' On the last delivery, the ferry plays three quick ascending notes.'):
            self.cli.event('thread/realtime/transcript/delta',role='user',delta=words)
        until(lambda:'ascending notes.' in v.partial_text)
        with patch('weekend_workshop.start',return_value={'phase':'workshop-started','target':'core2'}) as writer:
            with self.calls.lock:
                self.assertEqual((len(v.creative_answers),v.title,v.probe_answered),(5,'Firefly Ferry',False))
                v.partial_at-=5
                self.assertTrue(v.can_confirm_partial())
                self.assertFalse(v.finish_quiet_probe())
                v.partial_at-=4
            until(lambda:v.workshop_job and v.workshop_job['phase']=='workshop-started')
            self.assertTrue(self.cli.closed.is_set())
            self.assertEqual(writer.call_count,1)
            self.assertEqual(v.terminal_reason,'quiet-final-probe')
            self.assertIn('three quick ascending notes',v.brief)
            self.assertEqual(v.brief.count('three quick ascending notes'),1)

    def test_committed_probe_honors_canonical_corrections_and_new_speech(self):
        v=self.prepare_final_probe()
        item={'realtimeSessionId':v.key,'id':'guest-last','type':'transcriptSegment','role':'user'}
        v.provider_item('thread/realtime/item/started',item)
        v.user_delta('Golden butterflies fly away')
        v.partial_at-=5
        v.provider_item('thread/realtime/item/completed',{**item,'realtimeSessionId':'other','text':v.partial_text})
        self.assertFalse(v.finish_quiet_probe())
        v.provider_item('thread/realtime/item/completed',{**item,'text':v.partial_text+'. Wait, I am still thinking.'})
        v.partial_at-=15
        self.assertFalse(v.finish_quiet_probe())
        v.provider_item('thread/realtime/item/started',{**item,'id':'correction'})
        self.assertFalse(v.partial_text)
        v.user_delta('Purple moths carry a lantern')
        v.partial_at-=7
        self.assertFalse(v.finish_quiet_probe())
        v.user_delta(' back to the dock')
        self.assertFalse(v.finish_quiet_probe())
        v.provider_item('thread/realtime/item/completed',{**item,'id':'correction','text':v.partial_text})
        v.partial_at-=5
        self.assertTrue(v.finish_quiet_probe())
        self.assertEqual(v.terminal_reason,'committed-final-probe')
        self.assertIn('back to the dock',v.brief)
        self.assertNotIn('Golden butterflies',v.brief)

    def test_guest_can_confirm_a_stalled_final_answer_once_after_quiet(self):
        v=self.prepare_final_probe()
        for piece in (' Golden',' butterflies',' fly',' away'):
            self.cli.event('thread/realtime/transcript/delta',role='user',delta=piece)
        until(lambda:v.partial_text==' Golden butterflies fly away')
        self.assertFalse(v.can_confirm_partial())
        with self.assertRaisesRegex(ValueError,'follow-up'):
            self.calls.handle('finish',self.ident)
        v.partial_at-=5
        state=self.calls.handle('status',self.ident)
        self.assertTrue(state['canConfirmPartial'])
        self.assertFalse(state['canFinish'])
        self.assertNotIn('butterflies',str(state))
        self.assertIsNone(v.finish_after)
        self.assertFalse(v.complete())
        result=self.calls.handle('finish',self.ident)
        self.assertEqual(result['terminalReason'],'confirmed-partial')
        self.assertIn('Golden butterflies fly away',v.brief)
        self.cli.event('thread/realtime/transcript/done',role='user',text='Golden butterflies fly away')
        self.assertEqual(self.calls.handle('finish',self.ident),result)
        self.assertEqual(v.brief.count('Golden butterflies fly away'),1)
        request={**self.ident,'target':'s3',**result['design']}
        with self.assertRaisesRegex(ValueError,'Original handheld games'):
            self.calls.handle('build',request)

    def test_partial_cannot_override_or_invent_a_turn(self):
        v=self.prepare_final_probe()
        for words in ('Please make my game','Purple bees and then','Wait, the butterflies change',
                      'Call my game Gold Rush','My name is John','I am not sure what happens',
                      "The lanterns glow but I'm not done", 'Purple bees. I want to keep talking',
                      'The bright petals will', 'The moon will glow and then'):
            v.clear_partial()
            v.user_delta(words)
            v.partial_at-=5
            self.assertFalse(v.can_confirm_partial(),words)
        v.clear_partial()
        v.user_delta(' Gold')
        v.user_delta(' Gold petals')
        v.user_delta(' Gold petals')
        self.assertEqual(v.partial_text,' Gold petals')
        v.partial_at-=5
        self.assertFalse(v.can_confirm_partial()) # Repeating an existing creative answer.
        v.user_delta('a'*501)
        v.partial_at-=5
        self.assertFalse(v.can_confirm_partial())
        v.clear_partial()
        v.user_delta(' Magical rainbow bees')
        v.partial_at-=5
        self.assertTrue(v.can_confirm_partial())
        v.transcript('user','Actually make a red dragon fly here.')
        self.assertFalse(v.can_confirm_partial())
        self.assertNotIn('rainbow bees',str(v.child))
        v=Visit(self.key,'laptop','','','hash',phase='connected')
        v.transcript('assistant','What should the player do?')
        v.user_delta(' Race golden snails')
        v.partial_at-=5
        self.assertFalse(v.can_confirm_partial())
        self.assertFalse(v.complete())

    def test_child_corrections_and_an_unanswered_probe_do_not_finish(self):
        v=Visit(self.key,'p4','','','hash')
        turns=[('What should the player do?','Race my turtle.'),
               ('What should we call the game?','You choose.'),
               ('What color is the world?','Blue flowers.'),
               ('Which reward can you earn?','Actually change the flowers to gold.')]
        for prompt,reply in turns:
            v.transcript('assistant',prompt)
            v.transcript('user',reply)
        self.assertEqual(len(v.creative_answers),2)
        v.transcript('assistant','What reward can you earn?')
        v.transcript('user','Honey.')
        v.transcript('assistant','Which obstacle can stop us?')
        v.transcript('user','A sticky swamp.')
        v.transcript('assistant','What special power can help?')
        v.transcript('user','A very high jump.')
        v.transcript('assistant','What does the honey reveal beneath the flowers?')
        self.assertFalse(v.complete())
        v.transcript('assistant','Your game plan is ready.')
        self.assertIsNone(v.finish_after)
        self.assertFalse(v.interview_ready())
        v.transcript('assistant','When does the honey make the flowers bloom?')
        v.transcript('user','At midnight when the bell rings.')
        self.assertTrue(v.complete())
        self.assertNotIn('title',v.design)
        self.assertIn('flowers to gold',v.brief)

    def test_real_dell_selection_does_not_depend_on_ram(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)
            (p/'sys_vendor').write_text('Dell Inc.\n')
            (p/'product_name').write_text('Latitude 5400\n')
            mem=p/'meminfo';mem.write_text('MemTotal: 7900000 kB\n')
            self.assertEqual(preferred_voice_transport(mem, p), 'codex-webrtc')
            (p/'product_name').write_text('Other model')
            self.assertEqual(preferred_voice_transport(mem, p), 'codex-desktop')


if __name__ == '__main__':
    unittest.main()
