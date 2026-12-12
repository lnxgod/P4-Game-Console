"""Local result receipts, checked-source forks and automatic USB ownership."""
import json
from copy import deepcopy
import shutil
import sqlite3
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_weekend_workshop as fixture
import build_snapshots
import core2_mission
import weekend_delivery as delivery
import weekend_projects as projects
import weekend_revisions as revisions
import weekend_workshop as workshop
from workshop_preview import Preview


class ProjectTests(TestCase):
    setUp = fixture.WeekendWorkshopTests.setUp
    progress = fixture.WeekendWorkshopTests.progress
    create_chat = fixture.WeekendWorkshopTests.create_chat
    dispatch_idea = fixture.WeekendWorkshopTests.dispatch_idea
    build = fixture.WeekendWorkshopTests.build

    def seed(self, target='core2'):
        self.target = self.call.target = target
        self.owner_status.return_value.update(ready=False,writerPending=False,activity={'available':True,'busy':False})
        self.stack.enter_context(patch.object(workshop.os,'access',return_value=True))
        first=self.build()
        self.assertEqual(first[1]['phase'],'workshop-started',first)
        p=self.progress()
        state=p.read()
        game=p.game_dir(state)
        game.mkdir(parents=True)
        (game/'.mission-one').write_text(state['learnerId'])
        (game/'game.json').write_text(json.dumps({'id':game.name if target=='core2' else 'org.p4console.'+game.name.replace('_','-'),
                                                 'title':'Moon Blocks','launcher_id':7023,'entry_symbol':'p4_'+game.name+'_game'}))
        if target=='core2':
            (game/'core2/main').mkdir(parents=True)
            (game/'core2/main/game.cpp').write_text('void game_reset() { resetMoon(); }')
        else:
            (game/'src').mkdir()
            (game/'src'/(game.name+'.c')).write_text('#define LAUNCHER_ID 7023U\nstatic const int p4_'+game.name+'_game = 15;')
        (game/'assets').mkdir()
        (game/'assets/sprite.raw').write_bytes(b'original pixels')
        src=p.source_hash(state)
        folder=p.project/'build-host'/('mission-'+game.name)
        folder.mkdir(parents=True)
        package=folder/('core2-firmware.bin' if target=='core2' else game.name+'.P4G')
        package.write_bytes(b'checked test artifact')
        md={'status':'passed','targetDevice':state['gameDevice'],'sourceHash':src,'choices':{'title':state['choices']['title']},
            ('firmware' if target=='core2' else 'cartridge'):str(package)}
        snap=build_snapshots.publish(p.directory/'mission-builds',game,package,src,state['learnerId'])
        md['snapshot']=str(snap)
        def finish(s):
            s['build']=md
            s['intent']['execution']={'status':'passed','sourceHash':src}
        p.change('fixture-check-passed',finish)
        row=projects.lookup(target,self.key); rec=projects.result(row)
        self.assertEqual(rec['phase'],'ready')
        return p,rec,game,snap

    def follow(self, rec, mode, call=None, title='Key Moon'):
        call=call or str(uuid.uuid4())
        parent={'mode':mode,**{k:rec[k] for k in ('creationId','callId','sourceHash')}}
        answer=workshop.start(call,self.target,{'idea':'Add a moon key','twist':'A blue key opens each bonus row.','title':title},
                              ['Keep the falling crystals and open a bonus row with a blue key.'],parent=parent)
        self.assertEqual(answer['phase'],'workshop-started',answer)
        return call,answer['game'],parent

    def test_begin_build_shows_writing_only_for_the_bound_creation(self):
        import workshop_flow
        self.assertEqual(self.build()[0], 200)
        row = projects.lookup('p4', self.key)
        state = row['state']
        def phase():
            return projects.result(row, include_delivery=False)['phase']
        self.assertEqual(phase(), 'queued')
        p = self.progress()
        with patch.object(p, 'assert_task_scope'):
            workshop_flow.begin(p)
        row = projects.lookup('p4', self.key)
        state = row['state']
        binding = state['workshopFlow']['binding']
        self.assertEqual(phase(), 'building')
        self.assertEqual(state['intent']['execution']['status'], 'queued')
        for key in ('threadId', 'intentId', 'studioCreationId', 'tutorialId'):
            with patch.dict(binding, {key: 'different'}):
                self.assertEqual(phase(), 'queued')
        state['intent']['execution']['status'] = 'failed'
        self.assertEqual(phase(), 'failed')

    def test_real_final_record_shape_reopens_and_refuses_other_version(self):
        p,rec,game,_=self.seed()
        self.assertEqual(projects.handle('status',{'target':'core2'})['creationId'],rec['creationId'])
        self.assertEqual(projects.handle('list',{})['games'][0]['callId'],rec['callId'])
        self.assertEqual(projects.lookup('core2',rec['callId'])['id'],p.studio_creation_id)
        bad={**projects.lookup('core2',self.key)['state']}
        bad['build']={**bad['build'],'intentId':str(uuid.uuid4())}
        self.assertNotEqual(projects.result({**projects.lookup('core2',self.key),'state':bad})['phase'],'ready')
        (game/'assets/sprite.raw').write_bytes(b'changed after checks')
        with self.assertRaisesRegex(ValueError,'changed'):
            projects.voice_parent('core2',{**{k:rec[k] for k in ('creationId','sourceHash','callId')},'mode':'features'})

    def test_live_status_queries_are_read_only_and_never_create_missing_databases(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory)/'state.sqlite'
            with self.assertRaises(sqlite3.OperationalError):
                with projects.read_database(db):
                    self.fail('Missing database opened')
            self.assertFalse(db.exists())
            connection = sqlite3.connect(db)
            connection.execute('CREATE TABLE state (id INTEGER)')
            connection.close()
            for writable, mode in ((True,'rw'),(False,'ro')):
                with self.subTest(mode=mode), patch.object(projects.os,'access',return_value=writable):
                    with patch.object(sqlite3,'connect',wraps=sqlite3.connect) as opener:
                        with projects.read_database(db) as con:
                            self.assertEqual(con.execute('PRAGMA query_only').fetchone(),(1,))
                            self.assertEqual(con.execute('SELECT count(*) FROM state').fetchone(),(0,))
                            with self.assertRaises(sqlite3.OperationalError) as err:
                                con.execute('INSERT INTO state VALUES (1)')
                            self.assertEqual(err.exception.sqlite_errorcode,sqlite3.SQLITE_READONLY)
                        self.assertTrue(opener.call_args.args[0].endswith('?mode='+mode))

    def test_confirmed_call_starts_one_background_game_with_another_checked_preview_still_playing(self):
        import time
        from arcade import Arcade, catalog
        from weekend_preview import check_creation_preview
        original,rec,game,_ = self.seed()
        before = build_snapshots.inventory(game)
        preview = Preview(original)
        process = {'pid':12345,'start':'234','executable':str(preview.executable())}
        preview.record.write_text(json.dumps({**process,'sourceHash':rec['sourceHash']}))
        receipt = preview.record.read_bytes()
        prior = original.read()
        self.call = deepcopy(self.call)
        self.key = self.call.key = str(uuid.uuid4())
        self.call.workshop_job = None
        self.call.voice_active = True
        self.calls.records[self.key] = self.call
        with patch('workshop_preview.identity',return_value=process), patch('workshop_preview.subprocess.Popen') as spawn:
            self.assertEqual(self.build(poll=True)[0],202)
            self.assertEqual(self.dispatch.call_count,1)
            with self.assertRaisesRegex(ValueError,'Close your game window'):
                original.create_studio(str(uuid.uuid4()),prior['revision'])
            preview.record.write_text(json.dumps({**process,'sourceHash':'0'*64}))
            with self.assertRaisesRegex(ValueError,'Close your game window'):
                check_creation_preview(preview,True)
            preview.record.write_bytes(receipt)
            # Exercise native end-of-voice teardown, including the automatic job reservation.
            with patch.object(self.calls,'opener',side_effect=OSError('transport already closed')):
                self.calls._run(self.call,'')
            deadline = time.monotonic()+3
            while time.monotonic()<deadline:
                reply = self.build(poll=True)
                if reply[0]!=202: break
                time.sleep(.01)
            self.assertEqual((reply[0],reply[1]['phase']),(200,'workshop-started'),reply)
            self.assertEqual(self.build(poll=False),reply)
            self.assertEqual(self.dispatch.call_count,2)
            new = self.progress()
            self.assertNotEqual(new.studio_creation_id,original.studio_creation_id)
            self.assertFalse(Preview(new).status()['open'])
            self.assertEqual(Preview(new).close(),{'closed':False,'otherGameOpen':True})
            with self.assertRaisesRegex(ValueError,'Another saved game is playing'):
                Preview(new).open()
            with self.assertRaisesRegex(ValueError,'Close your own game'):
                # Installed course releases can have fewer games than the checkout.
                Arcade(new).open(catalog()[0]['id'])
            self.assertEqual(preview.record.read_bytes(),receipt)
            self.assertEqual(build_snapshots.inventory(game),before)
            self.assertEqual(original.read()['build'],prior['build'])
            self.assertEqual(original.read()['intent'],prior['intent'])
            spawn.assert_not_called()

    def test_weekend_writer_preview_uses_checked_headless_capture_without_crediting_play(self):
        from weekend_preview import writer_preview
        p = Mock()
        p.read.return_value = {'weekendEvent':True}
        frames = {'status':'captured','sourceHash':'a'*64,'screenshots':['opening.png']}
        with patch('capture.run_capture',return_value=frames) as capture:
            self.assertEqual(writer_preview(p),{**frames,'headless':True,'opened':False})
            capture.assert_called_once_with(p)
            capture.side_effect = ValueError('Game source changed')
            with self.assertRaisesRegex(ValueError,'source changed'):
                writer_preview(p)
        p.preview.assert_not_called()
        p.mark_intent_preview.assert_not_called()
        p.read.return_value = {'weekendEvent':False}
        self.assertIs(writer_preview(p),p.preview.return_value)
        p.preview.assert_called_once_with(via_desktop=True)

    def test_progress_init_retries_only_transient_sqlite_file_lock_before_dispatch(self):
        lock_error = sqlite3.OperationalError('disk I/O error')
        lock_error.sqlite_errorcode = sqlite3.SQLITE_IOERR_LOCK
        disk_full = sqlite3.OperationalError('disk full')
        disk_full.sqlite_errorcode = sqlite3.SQLITE_FULL
        quick = Mock()
        quick.Progress.side_effect = [lock_error, 'ready']
        with patch.object(revisions.time,'sleep') as sleep:
            self.assertEqual(revisions.open_progress(quick),'ready')
            sleep.assert_called_once_with(.02)
        for error, attempts in ((disk_full,1),(lock_error,3)):
            quick.reset_mock()
            quick.Progress.side_effect = error
            with self.subTest(attempts=attempts), patch.object(revisions.time,'sleep'):
                with self.assertRaises(sqlite3.OperationalError) as raised:
                    revisions.open_progress(quick)
                self.assertIs(raised.exception,error)
                self.assertEqual(quick.Progress.call_count,attempts)
        quick.launch_build.assert_not_called()

    def test_feature_edits_same_project_and_lost_call_deduplicates_original_intent(self):
        p,rec,game,snap=self.seed()
        before=(snap/'game/assets/sprite.raw').read_bytes()
        call,after,parent=self.follow(rec,'features')
        self.assertEqual(after['creationId'],rec['creationId'])
        self.assertEqual(after['previousSourceHash'],rec['sourceHash'])
        current=p.read();self.assertIn('blue key',current['intent']['description'])
        self.assertIn('falling',current['intent']['description'])
        self.assertEqual((snap/'game/assets/sprite.raw').read_bytes(),before)
        self.assertEqual((game/'assets/sprite.raw').read_bytes(),before)
        for handle in (call,workshop.identities(call)[0],rec['callId']):
            self.assertEqual(projects.lookup('core2',handle)['id'],p.studio_creation_id)
        self.assertEqual(workshop.recover(call,'core2',True)['phase'],'workshop-started')
        self.follow(rec,'features',call)
        self.assertEqual(self.dispatch.call_count,2)

    def test_explicit_native_recovery_can_check_previous_game_without_crediting_failed_features(self):
        from weekend_native_game import require_authored
        p,rec,game,_=self.seed()
        self.follow(rec,'features');state=p.read()
        with self.assertRaisesRegex(ValueError,'previous version'):
            require_authored(game,state)
        recovery={'id':str(uuid.uuid4()),'status':'checking','sourceHash':rec['sourceHash'],
                  'savedBuild':state['weekendLastChecked'],'binding':p._recovery_binding(state)}
        state['recovery']=recovery;state['build']={'status':'building','intentId':None}
        require_authored(game,state)
        state['build']['intentId']=state['intent']['id']
        with self.assertRaisesRegex(ValueError,'previous version'):
            require_authored(game,state)
        state['build']={'status':'passed','recoveryId':recovery['id']};recovery['status']='passed'
        require_authored(game,state)
        recovery['binding']['creationId']=str(uuid.uuid4())
        with self.assertRaisesRegex(ValueError,'previous version'):
            require_authored(game,state)

    def test_remix_keeps_punctuated_name_in_brief_and_fits_label_without_renaming_parent(self):
        p,rec,game,snap=self.seed()
        before=build_snapshots.inventory(game)
        self.follow(rec,'remix',title="Cody's, Moon!")
        state=self.progress().read()
        self.assertEqual(state['choices']['title'],'Codys Moon')
        self.assertIn("Cody's, Moon!",state['intent']['description'])
        self.assertEqual(build_snapshots.inventory(game),before)

    def test_core2_fork_uses_real_immutable_game_assets_and_independent_identity(self):
        p,rec,game,snap=self.seed()
        before=build_snapshots.inventory(game)
        call,new,parent=self.follow(rec,'remix')
        self.assertNotEqual(new['creationId'],rec['creationId'])
        child=self.progress();fork=child.game_dir(child.read())
        self.assertEqual(build_snapshots.inventory(game),before)
        self.assertEqual((fork/'assets/sprite.raw').read_bytes(),(snap/'game/assets/sprite.raw').read_bytes())
        self.assertEqual((fork/'core2/main/game.cpp').read_bytes(),(game/'core2/main/game.cpp').read_bytes())
        self.assertNotEqual((fork/'.mission-one').read_bytes(),(game/'.mission-one').read_bytes())
        self.assertNotEqual(json.loads((fork/'game.json').read_text())['id'],json.loads((game/'game.json').read_text())['id'])
        self.assertFalse(projects.handle('status',{'target':'core2','callId':self.key})['selected'])
        self.follow(rec,'remix',call)
        self.assertEqual(len(projects.rows('core2')),2)
        self.assertEqual(self.dispatch.call_count,2)
        self.assertEqual(build_snapshots.inventory(game),before)

    def test_confirmed_fork_recovers_interrupted_seed_without_touching_parent_or_duplicate_writer(self):
        import time
        from weekend_native_game import require_authored
        p,rec,game,snap=self.seed()
        before=build_snapshots.inventory(game)
        call=str(uuid.uuid4())
        parent={'mode':'remix',**{k:rec[k] for k in ('creationId','callId','sourceHash')}}
        approved={'idea':'Keys and crates','twist':'Catch a new golden key','title':'Key Moon'}
        with patch.object(revisions,'seed_fork',side_effect=OSError('interrupted fixture')):
            failed=workshop.start(call,'core2',approved,['Catch a gold key after three rows'],parent=parent)
            self.assertEqual(failed['phase'],'workshop-unavailable')
        self.assertEqual(len(projects.rows()),2)
        self.assertEqual(workshop.recover(call,'core2',True)['phase'],'workshop-resumable')
        self.assertEqual(self.dispatch.call_count,1)
        self.assertEqual(workshop.recover(call,'core2',False)['phase'],'workshop-starting')
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            result=workshop.recover(call,'core2',True)
            if result['phase']=='workshop-started':break
            time.sleep(.015)
        self.assertEqual(result['phase'],'workshop-started',result)
        self.assertEqual(len(projects.rows()),2)
        self.assertEqual(self.dispatch.call_count,2)
        self.assertEqual(build_snapshots.inventory(game),before)
        child=self.progress(); path=child.game_dir(child.read())
        with self.assertRaisesRegex(ValueError,'previous version'):
            require_authored(path,child.read())
        with (path/'core2/main/game.cpp').open('a') as f:f.write('\n// restart test only\n')
        with self.assertRaisesRegex(ValueError,'previous version'):
            require_authored(path,child.read())
        with (path/'core2/main/game.cpp').open('a') as f:f.write('\nint key_bonus = 100;\n')
        require_authored(path,child.read())

    def test_open_archived_explicitly_selects_only_the_authorized_game(self):
        p,rec,game,_=self.seed()
        self.follow(rec,'remix')
        # A real checked child finishes before any desktop navigation is allowed.
        child=self.progress()
        child.change('stub-writer-completed',lambda s:s['intent'].update(execution={'status':'passed','sourceHash':'a'*64}))
        body={k:rec[k] for k in ('callId','target','creationId','sourceHash')}
        before=child.studio_creation_id
        with self.assertRaisesRegex(ValueError,'does not match'):
            projects.handle('open',{**body,'creationId':str(uuid.uuid4())})
        self.assertEqual(self.progress().studio_creation_id,before)
        self.assertTrue(projects.handle('open',body)['selected'])
        self.assertEqual(self.progress().studio_creation_id,rec['creationId'])

    def test_more_than_one_pending_probe_defers_install_until_inventory_is_complete(self):
        self.seed()
        transfer=Mock()
        transfer.ports.return_value={'probing':True,'ports':[{'port':'a','identity':'aaa','autoEligible':True},
                                                            {'port':'b','identity':'bbb','probing':True}]}
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
        transfer.install.assert_not_called()

    def test_p4_fork_rebinds_launcher_and_entry_but_preserves_art(self):
        p,rec,game,_=self.seed('p4')
        self.follow(rec,'remix')
        child=self.progress();fork=child.game_dir(child.read())
        meta=json.loads((fork/'game.json').read_text())
        self.assertNotEqual(meta['launcher_id'],7023)
        self.assertIn(fork.name,meta['entry_symbol'])
        self.assertIn(fork.name,(fork/'src'/(fork.name+'.c')).read_text())
        self.assertIn('LAUNCHER_ID '+str(meta['launcher_id'])+'U',(fork/'src'/(fork.name+'.c')).read_text())
        self.assertEqual((fork/'assets/sprite.raw').read_bytes(),(game/'assets/sprite.raw').read_bytes())

    def test_no_browser_auto_install_requires_one_identified_device_and_resumes_one_id(self):
        p,rec,_,_=self.seed()
        ready=projects.lookup('core2',rec['callId'])
        transfer=Mock()
        transfer.ports.return_value={'ports':[{'port':'other','identity':'other','autoEligible':False}]}
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
            self.assertEqual(delivery.summary(ready['id'],rec['intentId'])['phase'],'waiting-for-device')
            transfer.install.assert_not_called()
            eligible={'port':'chosen','identity':'same-port','autoEligible':True}
            transfer.ports.return_value={'ports':[eligible]}
            transfer.install.return_value={'phase':'sending','operationId':'durable-operator-request'}
            delivery.tick()
            request=transfer.install.call_args.args[-1]
            self.assertEqual((request['sourceHash'],request['portIdentity']),(rec['sourceHash'],'same-port'))
            transfer.status.return_value={'phase':'complete','checksumVerified':True,'percent':100}
            delivery.tick();delivery.tick()
            self.assertEqual(delivery.summary(ready['id'],rec['intentId'])['phase'],'complete')
            transfer.install.assert_called_once()

    def recheck_art(self,p,game):
        (game/'assets/sprite.raw').write_bytes(b'redrawn sprites in final check')
        source=p.source_hash(p.read())
        def passed(state):
            state['build']['sourceHash']=source
            state['intent']['execution']={'status':'passed','sourceHash':source}
        p.change('second-check-passed',passed)
        return source

    def test_intermediate_passing_checks_wait_for_the_exact_writer_before_first_usb(self):
        p,first,game,_=self.seed()
        transfer=Mock()
        transfer.ports.return_value={'ports':[{'port':'chosen','identity':'same-port','autoEligible':True}]}
        transfer.install.return_value={'phase':'complete','checksumVerified':True}
        with patch.dict('sys.modules',weekend_install=transfer):
            self.owner_status.return_value['writerPending']=True
            delivery.tick()
            self.assertEqual(projects.handle('status',{'target':'core2'})['phase'],'building')
            latest=self.recheck_art(p,game)
            delivery.tick()
            transfer.ports.assert_not_called()
            self.owner_status.return_value['writerPending']=False
            self.owner_status.return_value['activity']['busy']=True
            delivery.tick()
            transfer.install.assert_not_called()
            self.owner_status.return_value['activity']['busy']=False
            delivery.tick()
            delivery.tick()
            transfer.install.assert_called_once()
            self.assertEqual(transfer.install.call_args.args[-1]['sourceHash'],latest)
            self.assertNotEqual(latest,first['sourceHash'])
            self.assertEqual(projects.handle('status',{'target':'core2'})['autoInstall']['phase'],'complete')
            self.owner_status.return_value['writerPending']=True
            self.assertIsNone(projects.handle('status',{'target':'core2'})['autoInstall'])

    def test_waiting_usb_tracks_new_checked_source_without_backfilling_finished_orders(self):
        p,first,game,_=self.seed()
        lookup=lambda:delivery.summary(first['creationId'],first['intentId'])
        transfer=Mock()
        transfer.ports.return_value={'ports':[]}
        transfer.install.return_value={'phase':'complete','checksumVerified':True}
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
            waiting=lookup()
            self.assertEqual((waiting['phase'],waiting['sourceHash']),('waiting-for-device',first['sourceHash']))
            latest=self.recheck_art(p,game)
            transfer.ports.return_value={'ports':[{'port':'chosen','identity':'same-port','autoEligible':True}]}
            delivery.tick()
            sent=transfer.install.call_args.args[-1]
            self.assertEqual(sent['sourceHash'],latest)
            self.assertNotEqual(sent['requestId'],waiting['requestId'])
            self.assertEqual(lookup()['phase'],'complete')
            (game/'assets/sprite.raw').write_bytes(b'changed outside a new Weekend build')
            self.assertIsNone(projects.handle('status',{'target':'core2'})['autoInstall'])
            third=p.source_hash(p.read())
            p.change('out-of-band-check',lambda s:(s['build'].update(sourceHash=third),s['intent']['execution'].update(sourceHash=third)))
            self.assertIsNone(projects.handle('status',{'target':'core2'})['autoInstall'])
            delivery.tick()
            transfer.install.assert_called_once()
            self.assertEqual(lookup()['sourceHash'],latest)

    def test_running_legacy_relay_requires_loaded_idle_thread_and_acknowledged_dispatch(self):
        p, rec, _, _ = self.seed()
        relay = self.owner_status.return_value
        del relay['writerPending']
        state = p.read()
        self.assertTrue(delivery.writer_idle(state))
        self.assertEqual(self.owner_status.call_args.args[1], {'action':'observe','threadId':state['threadId']})
        pending = deepcopy(state)
        pending['intent']['delivery']['status'] = 'pending'
        self.assertFalse(delivery.writer_idle(pending))
        relay['activity'].update(available=False, idleDesktop=True, savedThreadIdle=True)
        self.assertFalse(delivery.writer_idle(state))
        relay['activity'].update(available=True, busy=True)
        self.assertFalse(delivery.writer_idle(state))
        relay['activity']['busy'] = False
        transfer = Mock()
        transfer.ports.return_value = {'ports':[{'port':'chosen','identity':'bound','autoEligible':True}]}
        transfer.install.return_value = {'phase':'complete','checksumVerified':True}
        with patch.dict('sys.modules', weekend_install=transfer):
            delivery.tick()
            delivery.tick()
        transfer.install.assert_called_once()
        self.assertEqual(transfer.install.call_args.args[-1]['sourceHash'], rec['sourceHash'])

    def test_repair_after_intermediate_failure_keeps_original_automatic_install(self):
        p, rec, _, _ = self.seed()
        first = p.read()
        def fail(state):
            state['build']['status'] = 'failed'
            state['intent']['execution']['status'] = 'failed'
        p.change('seam-broken',fail)
        self.owner_status.return_value['writerPending'] = True
        transfer = Mock()
        transfer.ports.return_value = {'ports':[{'port':'chosen','identity':'bound','autoEligible':True}]}
        transfer.install.return_value = {'phase':'complete','checksumVerified':True}
        with patch.dict('sys.modules', weekend_install=transfer):
            delivery.tick()
            self.assertEqual(projects.handle('status',{'target':'core2'})['phase'],'building')
            self.assertEqual(delivery.summary(rec['creationId'],rec['intentId'])['phase'],'waiting-for-build')
            transfer.ports.assert_not_called()
            p.change('seam-fixed',lambda s: s.update(build=first['build'],intent=first['intent']))
            self.owner_status.return_value['writerPending'] = False
            delivery.tick()
            delivery.tick()
        transfer.install.assert_called_once()
        self.assertEqual(delivery.summary(rec['creationId'],rec['intentId'])['phase'],'complete')

    def test_ambiguous_console_latches_choice_and_browsing_never_creates_new_auto_order(self):
        p,rec,_,_=self.seed()
        transfer=Mock()
        transfer.ports.return_value={'ports':[{'port':'a','identity':'a','autoEligible':True},{'port':'b','identity':'b','autoEligible':True}]}
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
            self.assertEqual(delivery.summary(rec['creationId'],rec['intentId'])['phase'],'choose-device')
            transfer.ports.return_value={'ports':[{'port':'a','identity':'a','autoEligible':True}]}
            delivery.tick();transfer.install.assert_not_called()
            delivery.dbpath().unlink()
            for op,body in [('list',{}),('status',{'target':'core2','callId':rec['callId']})]:
                projects.handle(op,body)
            self.assertFalse(delivery.dbpath().exists())

    def test_unacknowledged_dispatch_failure_stays_actionable_even_without_relay(self):
        p, rec, _, _ = self.seed()
        def reject(state):
            state.pop('build',None)
            state['intent']['delivery']['status']='failed'
            state['intent']['execution']={'status':'failed'}
        p.change('dispatch-rejected',reject)
        self.owner_status.side_effect=OSError('disconnected')
        transfer=Mock()
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
            result=projects.handle('status',{'target':'core2'})
            self.assertEqual(result['phase'],'failed')
            self.assertEqual(result['autoInstall']['phase'],'failed')
            transfer.ports.assert_not_called()
            transfer.install.assert_not_called()

    def test_fresh_manual_retry_replaces_failed_receipt_and_only_verifies_new_bytes(self):
        _, rec, _, _=self.seed()
        transfer=Mock()
        transfer.ports.return_value={'ports':[{'port':'first','identity':'bound','autoEligible':True}]}
        transfer.install.side_effect=[{'phase':'complete','percent':100,'message':'Installed!'},
                                      {'phase':'sending','operationId':'new-transfer'}]
        status=lambda:projects.handle('status',{'target':'core2'})['autoInstall']
        with patch.dict('sys.modules',weekend_install=transfer):
            delivery.tick()
            failed=status()
            self.assertEqual(failed['phase'],'failed')
            self.assertIn('could not be verified',failed['message'])
            body={key:rec[key] for key in ('target','callId','creationId','sourceHash')}
            body.update(requestId=str(uuid.uuid4()),port='chosen',portIdentity='second')
            self.assertNotEqual(body['requestId'],failed['requestId'])
            projects.handle('install',body)
            installing=status()
            self.assertEqual(installing['requestId'],body['requestId'])
            self.assertEqual(installing['phase'],'installing')
            self.assertNotIn('message',installing)
            self.assertNotIn('percent',installing)
            transfer.status.return_value={'phase':'complete','checksumVerified':True,'sha256':'a'*64}
            delivery.tick()
            delivery.tick()
            self.assertEqual(transfer.status.call_args.args[-1]['requestId'],body['requestId'])
            self.assertEqual(status()['phase'],'complete')
            self.assertEqual(status()['sha256'],'a'*64)
            self.assertEqual(transfer.install.call_count,2)
