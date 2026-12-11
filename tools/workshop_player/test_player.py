"""Tests for a standalone checkout. No broker, Docker daemon or USB port required."""
import base64
import hashlib
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop_player import host, service, run


def fixture():
    raw = bytearray(264)
    raw[:8] = b'P4GAME1\0'
    struct.pack_into('<6I',raw,8,256,len(raw),256,len(raw)-256,1,1)
    raw[48:80] = hashlib.sha256(raw[256:]).digest()
    return bytes(raw)


class PlayerTests(unittest.TestCase):
    def setUp(self):
        self.games = service.Service(None)
        self.laptop = Mock()
        self.game = {'device':'tab5','share':'c'*32}
        data = fixture()
        self.digest = hashlib.sha256(data).hexdigest()
        self.store = Mock(return_value={'game':dict(share=self.game['share'],name='STAR.P4G',
            sha256=self.digest,bytes=len(data)), 'cartridge':base64.b64encode(data).decode()})

    def action(self,op,body,owner='first'):
        return self.games.action(op,owner,body,self.laptop,self.store)

    def test_reject_extra_paths_mismatch_and_tampering(self):
        for invalid in [dict(self.game,path='/tmp/x'),dict(self.game,device='core2-faces'),
                        dict(self.game,share='../outside')]:
            with self.assertRaises(ValueError):
                self.action('start',{'game':invalid})
        self.store.assert_not_called()
        self.store.return_value['game']['sha256'] = '0'*64
        with self.assertRaises(host.GameError):
            self.action('start',{'game':self.game})
        with self.assertRaises(ValueError):
            host.package('core2-faces',{'game.cpp':'YQ==','../game.cpp':'YQ=='})
        with self.assertRaises(ValueError):
            run.relocate(bytes(64),{})
        with self.assertRaises(ValueError):
            host.package('tab5',{'GAME.P4G':base64.b64encode(fixture()[:-1]+b'x')})

    def test_session_owner_idle_timeout_and_lifetime(self):
        with patch.object(service,'Player') as player:
            player.return_value.frame.return_value = b'frame'
            key = self.action('start',{'game':self.game})['session']
            body = dict(session=key,input=[0,0,0,0,16])
            self.assertFalse(self.games.authorized_frame('second',body))
            with self.assertRaises(host.GameError):
                self.action('frame',body,'second')
            self.assertEqual(self.action('frame',body),b'frame')
            self.assertTrue(self.games.authorized_frame('first',body))
            player.return_value.authorized -= 5
            self.assertFalse(self.games.authorized_frame('first',body))
            player.return_value.last = time.monotonic()-46
            self.games.expire()
            player.return_value.close.assert_called_once()
            self.assertFalse(self.games.players)

    def scan(self):
        request = {'target':'local','game':self.game}
        port = self.action('ports',request)['ports'][0]
        return dict(request,port=port['port'])

    def result(self, request):
        status = self.action('flash',request)
        for _ in range(100):
            answer = self.action('status',status)
            if answer['state'] not in ('checking','sending'):
                return answer
            time.sleep(.01)
        self.fail('Transfer did not complete')

    @patch.object(service,'usb_worker')
    def test_one_use_slot_bound_to_instructor_game_and_host(self,usb):
        usb.return_value = {'ports':[{'id':'0'*64,'name':'ttyACM2'}]}
        first = self.scan()
        for request,owner in [(first,'another'), (dict(first,target='1'*32),'first'),
                             (dict(self.scan(),game=dict(self.game,share='e'*32)),'first')]:
            with self.assertRaises(host.GameError):
                self.action('flash',request,owner)
        self.store.assert_not_called()
        only = self.scan()
        usb.return_value = {'verified':self.digest,'written':True}
        self.assertEqual(self.result(only)['state'],'done')
        self.assertEqual(usb.call_args.args[-1]['port'],'0'*64)
        with self.assertRaises(host.GameError):
            self.action('flash',only)
        self.store.assert_called_once()

    @patch.object(service,'usb_worker')
    def test_stale_or_hidden_release_and_wrong_checksum(self,usb):
        scan = {'ports':[{'id':'0'*64,'name':'ttyACM0'}]}
        usb.return_value = scan
        first = self.scan()
        self.store.side_effect = host.GameError('Withdrawn')
        self.assertEqual(self.result(first)['state'],'error')
        usb.assert_called_once()
        self.store.side_effect = None
        second = self.scan()
        usb.return_value = {'verified':'9'*64,'written':True}
        self.assertEqual(self.result(second)['state'],'error')
        self.assertFalse(self.games.busy)


if __name__=='__main__':
    unittest.main()
