from concurrent.futures import Future
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import json
import os
import sys
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'native/station'),str(ROOT/'root/usr/local/lib/codex-tools')]
import weekend_install as jobs
import weekend_install_transfer as usb
from test_core2_switcher_usb import make_image, Switcher
from test_device_send import trusted_api, cartridge, resource, record


class Board(Switcher):
    """Real switcher protocol fixture with a populated, finite library."""
    def __init__(self,games):
        super().__init__()
        self.games=dict(games)
        self.commands=[]

    def write(self,data):
        _, action,*args=data.decode().split()
        self.commands.append(action)
        if action=='LIST':
            for game_id,(digest,title) in self.games.items():
                self.replies.extend(f'C2SW GAME {game_id} {digest} {title.encode().hex()}\n'.encode())
            self.replies.extend(b'C2SW OK LIST\n');return len(data)
        if action=='BEGIN':
            game_id,size,digest,title=args
            self.exists=self.games.get(game_id)==(digest,bytes.fromhex(title).decode())
        written=super().write(data)
        if action=='END' and self.saved:self.games[self.game_id]=(self.sha,bytes.fromhex(self.title).decode())
        return written


class WeekendInstall(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.root.chmod(0o700)
        self.enterContext(patch.object(jobs.device_send,'STATE',self.root/'spool'))
        self.game='mission5_123456789abc'
        self.learner='12345678-9abc-4444-8888-123456789abc'
        self.creation=str(uuid.uuid4())
        self.intent=str(uuid.uuid4())
        self.rid=str(uuid.uuid4())
        self.source='a'*64
        self.info={'id':self.game,'title':'Lantern Loom'}
        self.app=make_image()
        self.fw=b'\0'*0x10000+self.app
        self.record={'data':self.fw,'sha256':sha256(self.fw).hexdigest(),'bytes':len(self.fw),
                     'name':usb.core2_flash.NAME,'switcherGame':self.info,'kind':'core2'}
        self.digest=sha256(self.app).hexdigest()
        self.state={'studioCreationId':self.creation,'learnerId':self.learner,'weekendEvent':True,'gameDevice':'core2-faces',
                    'intent':{'id':self.intent,'confirmed':True},'build':{'sourceHash':self.source}}
        self.body={'creationId':self.creation,'sourceHash':self.source,'requestId':self.rid,'port':'/dev/ttyUSB1','portIdentity':'f'*64}
        self.p=SimpleNamespace(directory=self.root/'private',studio_creation_id=self.creation,read=lambda:self.state,
                               build_lock=nullcontext,game_dir=lambda s:Path('/project/games')/self.game)
        self.meta=jobs.bound(self.p,self.state,self.body)
        self.enterContext(patch.object(usb.core2_flash,'regions',side_effect=lambda fw:((0x10000,fw[0x10000:]),)))
        self.enterContext(patch.object(usb.core2_flash,'switcher_app',return_value=True))
        self.enterContext(patch.object(jobs.device_send,'active_work',return_value=False))
        self.enterContext(patch.object(jobs.device_setup,'active_work',return_value=False))
        self.artifacts=Mock(return_value=(self.state,[self.record]))
        self.enterContext(patch.object(jobs.device_send,'transfer_tools',return_value=(
            lambda:[{'port':self.body['port'],'label':'Test handheld'}],lambda p:self.body['portIdentity'],self.artifacts,None)))

    def test_real_protocol_only_writes_new_games_and_never_evicts(self):
        others={'other':('1'*64,'Other')}
        serial=Board(others)
        def run(b):return usb.install_core2(b,self.record,lambda *unused:False,Mock(),Mock())
        self.assertEqual(run(serial),(self.digest,True))
        self.assertIn('DATA',serial.commands)
        self.assertEqual(serial.games['other'],others['other'])
        installed=Board(serial.games)
        self.assertEqual(run(installed),(self.digest,False))
        self.assertNotIn('DATA',installed.commands)
        self.assertNotIn('END',installed.commands)
        for games,reason in [({str(n):('1'*64,'Other') for n in range(5)},'full'),
                             ({self.game:('2'*64,'Another game')},'different version')]:
            b=Board(games)
            with self.assertRaisesRegex(ValueError,reason):run(b)
            self.assertNotIn('BEGIN',b.commands)
            self.assertEqual(b.games,games)

    def test_old_checked_game_with_comma_installs_and_retries_without_rewriting(self):
        self.info['title']='Star, Scout'
        board=Board({'other':('3'*64,'Star Scout')})
        rc,result=self.run_worker(board,[True]*3)
        self.assertEqual((rc,result['phase']),(0,'complete'),result)
        self.assertTrue(result['checksumVerified'])
        self.assertEqual(board.games[self.game],(self.digest,'Star Scout'))
        self.assertEqual(board.games['other'],('3'*64,'Star Scout'))
        retry=Board(board.games)
        self.assertEqual(usb.install_core2(retry,self.record,Mock(),Mock(),Mock()),(self.digest,False))
        self.assertNotIn('DATA',retry.commands)
        self.assertEqual(self.info['title'],'Star, Scout')

    def test_old_spoken_hesitation_is_removed_only_on_the_console_menu(self):
        self.info['title']='Hmm, Frosty'
        board=Board({'other':('3'*64,'Frosty')})
        rc,result=self.run_worker(board,[True]*3)
        self.assertEqual((rc,result['phase']),(0,'complete'),result)
        self.assertTrue(result['checksumVerified'])
        self.assertEqual(board.games[self.game],(self.digest,'Frosty'))
        self.assertEqual(board.games['other'],('3'*64,'Frosty'))
        self.assertEqual(self.info['title'],'Hmm, Frosty')
        self.assertTrue(jobs.historical(self.p,self.meta,self.game,self.digest,'Frosty'))
        self.assertFalse(jobs.historical(self.p,self.meta,self.game,self.digest,'Other'))

    def test_actual_archive_path_proves_previous_game_bytes_and_owner(self):
        d=self.p.directory/'mission-builds/firmware'/self.record['sha256']/self.source
        (d/'game').mkdir(parents=True)
        (d/'game/game.json').write_text(json.dumps(self.info))
        (d/'game/.mission-one').write_text(self.learner)
        (d/usb.core2_flash.NAME).write_bytes(self.fw)
        known=lambda name,sha,title:jobs.historical(self.p,self.meta,name,sha,title)
        self.assertTrue(known(self.game,self.digest,self.info['title']))
        self.assertFalse(known(self.game,self.digest,'Other title'))
        self.assertFalse(known(self.game,'3'*64,self.info['title']))
        (d/'game/game.json').write_text(json.dumps({**self.info,'title':'Lantern, Loom!'}))
        self.assertTrue(known(self.game,self.digest,'Lantern Loom'))
        self.assertFalse(known(self.game,self.digest,'Lantern'))
        (d/'game/.mission-one').write_text(str(uuid.uuid4()))
        self.assertFalse(known(self.game,self.digest,self.info['title']))

    def test_update_only_known_prior_same_id_and_title_without_touching_other_game(self):
        old=('3'*64,'Lantern Loom')
        games={self.game:old,'other':('2'*64,'Other')}
        board=Board(games)
        known=Mock(return_value=True)
        self.assertEqual(usb.install_core2(board,self.record,known,Mock(),Mock()),(self.digest,True))
        known.assert_called_once_with(self.game,*old)
        self.assertEqual(board.games['other'],games['other'])
        self.assertEqual(len(board.games),2)

    def test_duplicate_survives_restart_and_does_not_start_a_second_transfer(self):
        with patch.object(jobs.subprocess,'Popen') as spawn:
            a=jobs.install(self.p,self.state,self.body)
            again=jobs.install(self.p,self.state,self.body)
            self.assertEqual(a['operationId'],again['operationId']);self.assertEqual(spawn.call_count,1)
            self.root.joinpath('spool','weekend',self.rid,'result.json').write_text(json.dumps(
                {'phase':'complete','checksumVerified':True,'percent':100,'sha256':self.digest}))
            got=jobs.status({'id':self.creation},self.body)
            self.assertFalse(got['busy']);self.assertTrue(got['checksumVerified'])
            self.assertEqual(jobs.install(self.p,self.state,self.body),got);self.assertEqual(spawn.call_count,1)
            with self.assertRaises(ValueError):jobs.install(self.p,self.state,{**self.body,'port':'/dev/ttyUSB2'})
            with self.assertRaises(ValueError):jobs.status({'id':str(uuid.uuid4())},self.body)
            with self.assertRaises(ValueError):jobs.install(self.p,self.state,{**self.body,'sourceHash':'b'*64})
            with self.assertRaises(ValueError):jobs.install(self.p,self.state,{**self.body,'requestId':str(uuid.uuid4()),'portIdentity':'9'*64})

    def test_probe_never_autoenrolls_usb_id_alone_and_caches_rejections(self):
        jobs.CACHE.clear()
        class Pool:
            def submit(self,fn,*args):
                f=Future();f.set_result(fn(*args));return f
        self.addCleanup(jobs.CACHE.clear)
        with patch.object(jobs,'POOL',Pool()), patch.object(jobs,'run_probe',return_value={'autoEligible':False}) as probe, \
                patch.object(jobs.time,'monotonic',return_value=100) as now:
            self.assertFalse(jobs.ports(self.p,self.state,{})['ports'][0]['autoEligible'])
            # The child opens Games without reconnecting the USB cable.
            probe.return_value={'autoEligible':True,'capacity':12,'freeSlots':2}
            now.return_value=107
            self.assertFalse(jobs.ports(self.p,self.state,{})['ports'][0]['autoEligible'])
            self.assertEqual(probe.call_count,1)
            now.return_value=114
            self.assertTrue(jobs.ports(self.p,self.state,{})['ports'][0]['autoEligible'])
            self.assertEqual(probe.call_count,2)

    def run_worker(self, board, observations):
        self.p.assert_current=Mock()
        self.p.source_hash=Mock(return_value=self.source)
        with patch.object(jobs.subprocess,'Popen'):
            started=jobs.install(self.p,self.state,self.body)
        request=jobs.directory()/self.rid/(started['operationId']+'.request.json')
        with patch('missions.Progress',return_value=self.p), patch.object(usb,'connection',return_value=nullcontext(board)), \
                patch('weekend_delivery.writer_idle',side_effect=observations), patch.object(jobs.signal,'signal'), \
                patch.object(jobs.signal,'alarm'):
            rc=jobs.worker(request)
        self.assertFalse(request.exists())
        self.assertFalse((request.parent/self.record['name']).exists())
        result=jobs.status({'id':self.creation},self.body)
        self.assertEqual(result['operationId'],started['operationId'])
        self.assertFalse(result['busy'])
        return rc,result

    def test_worker_rechecks_writer_after_reading_library_before_begin(self):
        board=Board({})
        rc,result=self.run_worker(board,[True,True,False])
        self.assertEqual((rc,result['phase']),(1,'failed'))
        self.assertIn('writer',result['message'])
        self.assertIn('LIST',board.commands)
        self.assertNotIn('BEGIN',board.commands)
        self.assertEqual(board.games,{})

    def test_worker_verifies_bound_core2_game_and_saved_receipt(self):
        board=Board({'other':('3'*64,'Keep this game')})
        rc,result=self.run_worker(board,[True]*3)
        self.assertEqual((rc,result['phase']),(0,'complete'),result)
        self.assertTrue(result['checksumVerified'])
        self.assertEqual(result['digests'],{self.game:self.digest})
        self.assertEqual(board.games[self.game],(self.digest,self.info['title']))
        self.assertEqual(board.games['other'],('3'*64,'Keep this game'))

    def test_p4_preflight_rejects_unrelated_and_skips_identical(self):
        api=trusted_api()
        one=record(cartridge())
        board=Mock()
        with patch('device_send_worker.validate_records',return_value=api),patch.object(usb,'p4_status'),patch.object(usb,'send_p4') as send:
            with patch.object(usb,'read_p4',return_value=one['data']):
                self.assertEqual(usb.install_p4(board,[one],Mock(),Mock(),Mock()),(one['sha256'],False))
            with patch.object(usb,'read_p4',return_value=cartridge(b'other.game')):
                with self.assertRaisesRegex(ValueError,'different|unrecognized'):usb.install_p4(board,[one],lambda *unused:False,Mock(),Mock())
            with patch.object(usb,'read_p4',return_value=None):
                self.assertTrue(usb.install_p4(board,[one],Mock(),Mock(),Mock())[1])
            send.assert_called_once_with(board,api,one,replace=False)
