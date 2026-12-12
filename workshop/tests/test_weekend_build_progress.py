"""Run the real Weekend interview state and Studio handoff with an isolated writer."""
import fcntl
import json
import uuid
from unittest import TestCase
from unittest.mock import patch

import test_weekend_projects as fixtures
import test_weekend_codex_call as protocol
from test_weekend_workshop import MOON_INTERVIEW
from weekend_codex_call import Visit, Calls, interview_context, edit_cue, credit_answer
import weekend_delivery as delivery
import weekend_projects as projects
import weekend_revisions as revisions
import weekend_workshop as workshop


WELCOME = "Hi, I'm Cody! What's your first name for the game credit? You can skip."


def interview(key, target, reply, *, mode=None):
    options = ({'parent':{'mode':mode},'remix':{'recipe':{'title':'Moon Blocks','game':'original'}}}
               if mode else {})
    v=Visit(key,target,'','','hash',phase='connected',**options)
    v.transcript('assistant',WELCOME)
    v.transcript('user','Um...')
    v.transcript('user',reply)
    return v


class InterviewCredits(TestCase):
    def test_realtime_greeting_and_automatic_writer_handoff(self):
        voice=protocol.WeekendDuplex()
        voice.setUp()
        self.addCleanup(voice.tearDown)
        voice.args['target']='core2'
        voice.open()
        config=dict(voice.cli.calls)['thread/realtime/start']
        self.assertIn(WELCOME,config['realtimeStartInstructions'])
        def say(role,text):
            voice.cli.event('thread/realtime/transcript/done',role=role,text=text)
        def status():
            return voice.calls.handle('status',voice.ident)
        say('assistant',WELCOME)
        protocol.until(lambda:status().get('askingFirstName'))
        say('user','My first name is Bea Example.')
        protocol.until(lambda:not status().get('askingFirstName'))
        self.assertEqual(status()['creativeAnswers'],0)
        self.assertFalse(status()['canBuildNow'])
        with patch.object(workshop,'start',return_value={'phase':'workshop-started'}) as start:
            for question,answer in MOON_INTERVIEW:
                say('assistant',question)
                say('user',answer)
            say('assistant','What should we call your game?')
            say('user','Moon Blocks.')
            say('assistant',"Your game plan is ready.")
            protocol.until(lambda:start.called,timeout=6)
            start.assert_called_once()
            self.assertEqual(start.call_args.kwargs,{'creator':'Bea'})
            self.assertNotIn('Bea',str(start.call_args.args))
            self.assertNotIn('Example',str(start.call_args))
            self.assertIn('comet',str(start.call_args.args[3]))

    def test_credit_never_supplies_a_game_decision_or_a_title(self):
        for mode in (None,'remix','features'):
            for word, expected in [('Élodie Smith.', 'Élodie'), ("It's Kai-Lee Jones.",'Kai-Lee'),
                                   ('Skip please.',''), ("I'd rather not.",''), ('No thanks!',''),
                                   ('555-555-1234',''),('abc@example.com',''),('Hi Cody, my name is Bea.','Bea')]:
                with self.subTest(mode=mode,word=word):
                    v=interview(str(uuid.uuid4()),'core2',word,mode=mode)
                    guide,context=interview_context(v)
                    self.assertIn(WELCOME,guide)
                    self.assertEqual(v.creator_first_name,expected)
                    self.assertFalse(v.child or v.writer_turns or v.title or v.asked_title)
                    self.assertFalse(v.design_turns or v.question_turns or v.creative_answers)
                    self.assertFalse(v.can_build_now() or v.complete(build_now=True))
                    self.assertNotIn('Smith',json.dumps([v.snapshot(),context]))
                    self.assertNotIn('creatorFirstName',v.snapshot())

    def test_first_name_and_game_idea_in_one_sentence(self):
        for saying in ('My first name is Sasha Jones and I want a racing game.',
                       "I'm Sasha. I want a racing game.",'Sasha, I want a racing game.'):
            self.assertEqual(credit_answer(saying),('Sasha','I want a racing game.'))
            v=interview(str(uuid.uuid4()),'core2',saying)
            self.assertEqual(v.writer_turns,['I want a racing game.'])
            self.assertTrue(v.can_build_now())
            self.assertFalse(v.question_turns)
        self.assertEqual(credit_answer('I want a racing game.'),('','I want a racing game.'))

    def test_keyboard_receipt_exposes_only_the_credit_outside_the_plan(self):
        v=interview(str(uuid.uuid4()),'laptop','My name is Ty Sky.')
        for q,a in MOON_INTERVIEW:
            v.transcript('assistant',q)
            v.transcript('user',a)
        v.transcript('assistant','What should we call your game?')
        v.transcript('user','A.')
        self.assertEqual(v.question_turns,6)
        self.assertTrue(v.complete())
        calls=Calls()
        calls.records[v.key]=v
        plan=v.open_idea or v.design
        self.assertEqual(plan['title'],'A')
        self.assertNotIn('Ty',json.dumps([plan,v.snapshot(),v.brief]))
        receipt=calls.handle('open-plan',{'callId':v.key,**plan})
        self.assertEqual(receipt.pop('creatorFirstName'),'Ty')
        self.assertNotIn('Sky',json.dumps(receipt))
        self.assertNotIn('Ty',json.dumps(receipt))

    def test_offer_remix_title_once_and_keep_change_on_skip(self):
        for spoken, title in [('A.', 'A'), ('Call it Berry.', 'Berry'),('Skip.',None),("I don't know.",None),
                              ('Moon Bridge and the Race to Crystal Canyon','Moon Bridge and')]:
            v=interview(str(uuid.uuid4()),'core2','Kim.',mode='remix')
            v.transcript('assistant','What do you want to change in Moon Blocks?')
            change='Add a glowing bridge to the last level.'
            v.transcript('user',change)
            self.assertIn('call your remix',edit_cue(v,'user',change))
            v.transcript('assistant','What should we call your remix?')
            self.assertTrue(v.asked_title)
            self.assertTrue(v.snapshot()['askingRemixTitle'])
            self.assertFalse(v.interview_ready())
            v.transcript('user',spoken)
            self.assertTrue(v.interview_ready())
            self.assertFalse(v.wants_remix_title())
            self.assertTrue(v.complete())
            self.assertEqual(v.open_idea.get('title'),title)
            self.assertIn('glowing bridge',v.brief)
            self.assertNotIn('Kim',v.brief)
            if len(spoken)>15:
                self.assertIn(spoken,v.brief)


class StudioProgress(TestCase):
    def setUp(self):
        self.seat=fixtures.ProjectTests()
        self.seat.setUp()
        self.addCleanup(self.seat.doCleanups)
        self.lock=self.seat.root/'writer.lock'
        self.enterContext(patch.object(workshop,'WRITER_LOCK',self.lock))

    def test_real_handoff_preserves_first_creator_on_feature_update(self):
        seat=self.seat
        call=interview(seat.key,'core2','Alex Example.')
        for q,a in (*MOON_INTERVIEW,('What should we call your game?','Moon Blocks')):
            call.transcript('assistant',q)
            call.transcript('user',a)
        self.assertTrue(call.complete())
        seat.call=seat.calls.records[seat.key]=call
        seat.plan=call.open_idea.copy()
        p,rec,game,snap=seat.seed()
        self.assertEqual(rec['creatorFirstName'],'Alex')
        self.assertNotIn('Alex',seat.guide[0])
        self.assertNotIn('Alex',json.dumps(p.read()))
        self.assertNotIn('Alex',(game/'game.json').read_text())
        src=rec['sourceHash']
        parent={'mode':'features',**{k:rec[k] for k in ('creationId','callId','sourceHash')}}
        key=str(uuid.uuid4())
        change={'title':'New Game','idea':'Add a lift','twist':'Lift goes up'}
        result=workshop.start(key,'core2',change,['Add a lift.'],parent=parent,creator='River')
        self.assertEqual(result['phase'],'workshop-started',result)
        updated=result['game']
        self.assertEqual(updated['creatorFirstName'],'Alex')
        self.assertEqual(updated['previousSourceHash'],src)
        self.assertEqual(updated['title'],'Moon Blocks')
        self.assertIn('Chosen title: Moon Blocks',p.read()['intent']['description'])
        self.assertNotIn('Chosen title: New Game',p.read()['intent']['description'])
        self.assertNotIn('River',seat.guide[1])
        self.assertEqual(updated['creationId'],rec['creationId'])
        self.assertNotEqual(updated['intentId'],rec['intentId'])
        self.assertIsNone(updated['sourceHash'])
        self.assertEqual(projects.credits_file().stat().st_mode & 0o777,0o600)
        with projects.read_database(projects.credits_file()) as db:
            self.assertEqual(db.execute('SELECT mode,first_name FROM credits ORDER BY rowid').fetchall(),
                             [('new','Alex'),('features','River')])
        self.assertEqual(projects.handle('list',{})['games'][0]['creatorFirstName'],'Alex')

    def test_remix_has_own_credit_new_label_and_distinct_game(self):
        seat=self.seat
        p,rec,game,snap=seat.seed()
        parent={'mode':'remix',**{k:rec[k] for k in ('creationId','callId','sourceHash')}}
        changed={'title':'Moon, Blocks','idea':'Fire ladders','twist':'Icy ladders'}
        key=str(uuid.uuid4())
        answer=workshop.start(key,'core2',changed,['Add ladders to the moon.'],parent=parent,creator='Finn')
        self.assertEqual(answer['phase'],'workshop-started',answer)
        remix=answer['game']
        self.assertEqual(remix['creatorFirstName'],'Finn')
        self.assertNotEqual(remix['creationId'],rec['creationId'])
        self.assertEqual(remix['title'],'Moon Blocks Mix')
        self.assertEqual(revisions.remix_title('core2','','Moon Blocks'),'Moon Bloc Mix 2')
        fork=seat.progress()
        self.assertIn('Chosen title: Moon Blocks Mix',fork.read()['intent']['description'])
        self.assertEqual(json.loads((fork.game_dir(fork.read())/'game.json').read_text())['title'],remix['title'])
        self.assertNotIn('creatorFirstName',projects.result(projects.lookup('core2',rec['callId'])))
        self.assertNotIn('Finn',seat.guide[1])

    def test_status_clock_reloads_freezes_and_does_not_use_a_different_intent(self):
        p,rec,_,_=self.seat.seed()
        row=projects.lookup('core2',rec['callId'])
        i=row['state']['intent']
        i.update(confirmedAt=500,execution={'status':'queued','queuedAt':550})
        with patch('weekend_projects.time.time',return_value=570.75):
            def status():
                return projects.result(row,include_delivery=False)
            self.assertEqual(status()['phase'],'queued')
            self.assertEqual(status()['elapsedSeconds'],70)
            self.assertIn('plan',status()['message'])
            i['execution'].update(status='building',startedAt=562)
            self.assertEqual(status()['phase'],'building')
            self.assertEqual(status()['elapsedSeconds'],70)
            row['state']['build'].update(intentId=i['id'],status='building')
            self.assertEqual(status()['phase'],'checking')
            i['execution'].update(status='passed',checkedAt=568,sourceHash=rec['sourceHash'])
            row['state']['build']['status']='passed'
            self.assertEqual(status()['phase'],'ready')
            self.assertEqual(status()['elapsedSeconds'],68)
            i['execution'].update(status='failed',failedAt=567)
            self.assertEqual(status()['elapsedSeconds'],67)
            i.update(confirmedAt=571,id=str(uuid.uuid4()),execution={'status':'queued'})
            self.assertEqual(status()['elapsedSeconds'],0)
            i.update(confirmedAt=None,delivery={})
            self.assertNotIn('elapsedSeconds',status())

    def test_new_game_blocked_during_keyboard_build_and_usb_then_new_creation(self):
        seat=self.seat
        p,rec,_,_=seat.seed()
        job=delivery.entries()[0]
        def start():
            return workshop.start(str(uuid.uuid4()),'core2',{'idea':'Crabs','twist':'Claws'},['Dodge the crabs.'])
        with self.lock.open('a+b') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(start()['phase'],'workshop-unavailable')
        delivery.update(job,'waiting-for-device',probing=True)
        self.assertEqual(start()['phase'],'workshop-unavailable')
        delivery.update(delivery.entries()[0],'installing')
        self.assertEqual(start()['phase'],'workshop-unavailable')
        self.assertEqual(seat.dispatch.call_count,1)
        delivery.update(delivery.entries()[0],'complete',checksumVerified=True)
        new=start()
        self.assertEqual(new['phase'],'workshop-started',new)
        self.assertNotEqual(new['game']['creationId'],rec['creationId'])
        self.assertNotIn('creatorFirstName',new['game'])
        self.assertEqual(seat.dispatch.call_count,2)
