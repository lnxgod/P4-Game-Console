import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/'root/usr/local/lib/codex-tools'
sys.path.insert(0, str(TOOLS))
import device_send as manager
import device_send_worker as worker


def cartridge(identity=b'mission.game'):
    payload = b'checked compiled game bytes'
    header = bytearray(256)
    header[:8] = b'P4GAME1\0'
    struct.pack_into('<6I', header, 8, 256, 256+len(payload), 256, len(payload), 1, 1)
    header[48:80] = hashlib.sha256(payload).digest()
    header[80:80+len(identity)] = identity
    return bytes(header)+payload


def resource(identity=b'mission.game'):
    payload = b'checked resource bytes'
    header = bytearray(128)
    header[:8] = b'P4RES01\0'
    struct.pack_into('<6I', header, 8, 128, 128+len(payload), 128, len(payload), 1, 0)
    header[32:64] = hashlib.sha256(payload).digest()
    header[64:64+len(identity)] = identity
    return bytes(header)+payload


def record(data=None, kind='p4g'):
    data = data or cartridge()
    return {'name': 'MISSION_GAME.'+kind.upper(), 'kind': kind, 'data': data,
            'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def trusted_api():
    path = ROOT/'root/usr/share/codex-desktop/repo-support/files/scripts/p4-transfer.py'
    spec = importlib.util.spec_from_file_location('test_trusted_transfer', path)
    value = importlib.util.module_from_spec(spec)
    # Import framing/validation without installing or opening pyserial on the host.
    serial = types.ModuleType('serial'); serial.Serial = Mock()
    with patch.dict(sys.modules, {'serial': serial}):
        spec.loader.exec_module(value)
    return value


class CheckedGameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.project = root/'project'; self.project.mkdir()
        self.directory = self.project/'.gamechangers'; self.directory.mkdir()
        self.game = self.project/'games/mission1_123456789abc'; self.game.mkdir(parents=True)
        self.package = self.project/'build-host'/('mission-'+self.game.name)/(self.game.name+'.P4G')
        self.package.parent.mkdir(parents=True); self.package.write_bytes(cartridge())
        self.digest = 'a'*64
        self.snapshot = self.directory/'mission-builds'/self.digest; self.snapshot.mkdir(parents=True)
        (self.snapshot/self.package.name).write_bytes(cartridge())
        self.state = {'revision': 10, 'testsCurrent': True, 'playedHash': None,
                      'build': {'sourceHash': self.digest, 'cartridge': str(self.package), 'snapshot': str(self.snapshot)}}
        self.progress = Mock(project=self.project, directory=self.directory)
        self.progress.assert_current = Mock()
        self.progress.game_dir.return_value = self.game
        self.progress.status.return_value = self.state
        self.progress.read.return_value = self.state
        self.progress.source_hash.return_value = self.digest
        self.progress.build_lock.side_effect = lambda: contextlib.nullcontext()

    def test_checked_current_game_needs_no_extra_play_declaration(self):
        state, records = manager.checked_artifacts(self.progress)
        self.assertIsNone(state['playedHash'])
        self.assertEqual(records[0]['data'], cartridge())
        self.assertEqual(records[0]['name'], self.package.name.upper())
        self.progress._require_requested_version.assert_called_once_with(self.state)
        self.progress.assert_current.assert_called_once()

    def test_new_class_game_and_resource_use_one_portable_name_across_revisions(self):
        addon = self.package.with_suffix('.P4R')
        addon.write_bytes(resource())
        (self.snapshot / addon.name).write_bytes(addon.read_bytes())
        for revision in (1, 2):
            data = bytearray(cartridge())
            struct.pack_into('<I', data, 32, 0x2AB3CD01)
            data[-1] = revision
            data[48:80] = hashlib.sha256(data[256:]).digest()
            self.package.write_bytes(data)
            (self.snapshot / self.package.name).write_bytes(data)
            _, records = manager.checked_artifacts(self.progress)
            self.assertEqual([r['name'] for r in records], ['2AB3CD01.P4R', '2AB3CD01.P4G'])
            self.assertEqual(records[-1]['data'], bytes(data))
            self.assertEqual(records[-1]['sha256'], hashlib.sha256(data).hexdigest())

    def test_stale_build_changed_package_external_path_and_selected_creation_block(self):
        self.state['testsCurrent'] = False
        with self.assertRaisesRegex(ValueError, 'Build and check'):
            manager.checked_artifacts(self.progress)
        self.state['testsCurrent'] = True
        self.package.write_bytes(cartridge()+b'changed')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            manager.checked_artifacts(self.progress)
        self.package.write_bytes(cartridge())
        self.state['build']['cartridge'] = '/etc/passwd'
        with self.assertRaisesRegex(ValueError, 'does not match'):
            manager.checked_artifacts(self.progress)
        self.state['build']['cartridge'] = str(self.package)
        self.progress.assert_current.side_effect = ValueError('active creation changed')
        with self.assertRaisesRegex(ValueError, 'active creation'):
            manager.checked_artifacts(self.progress)

    def test_source_change_and_symlinked_package_fail_closed(self):
        self.progress.source_hash.return_value = 'b'*64
        with self.assertRaisesRegex(ValueError, 'selected game changed'):
            manager.checked_artifacts(self.progress)
        self.progress.source_hash.return_value = self.digest
        self.package.unlink(); self.package.symlink_to(self.snapshot/self.package.name)
        with self.assertRaises(OSError):
            manager.checked_artifacts(self.progress)

    def test_only_verified_sidecar_is_staged_resource_first(self):
        self.package.with_suffix('.P4R').write_bytes(resource())
        with self.assertRaisesRegex(ValueError, 'unchecked resource'):
            manager.checked_artifacts(self.progress)
        (self.snapshot/self.package.with_suffix('.P4R').name).write_bytes(resource())
        self.assertEqual([r['kind'] for r in manager.checked_artifacts(self.progress)[1]], ['p4r', 'p4g'])

    def test_explicit_send_stages_one_private_request_without_arbitrary_payload(self):
        process = Mock(); process.poll.return_value = None
        with patch.object(manager, 'STATE', Path(self.temp.name)/'send'), patch.object(manager, 'JOB', None), \
             patch.object(manager, 'active_work', return_value=False), patch.object(manager.device_setup, 'active_work', return_value=False), \
             patch.object(manager.device_setup, 'ports', return_value=[{'port': '/dev/ttyACM0'}]), \
             patch.object(manager, 'port_identity', return_value='bound-unit'), patch.object(manager.subprocess, 'Popen', return_value=process) as start:
            result = manager.control({}, self.progress)
            self.assertTrue(result['busy'])
            command = start.call_args.args[0]
            self.assertIn('--what=sleep:idle:shutdown:handle-lid-switch', command)
            request = json.loads(Path(command[-1]).read_text())
            self.assertEqual(request['portIdentity'], 'bound-unit')
            self.assertEqual(request['files'][0]['sha256'], hashlib.sha256(cartridge()).hexdigest())
            self.assertEqual(Path(command[-1]).stat().st_mode & 0o777, 0o600)
            self.assertNotIn('confirm', request)
            for body in ({'path': '/etc/passwd'}, {'port': '/dev/ttyUSB0'}, {'port': []}, {'port': {}}, {'command': 'erase'}):
                with self.assertRaises(ValueError):
                    manager.control(body, self.progress)
            start.assert_called_once()

    def test_picker_binds_checked_build_and_port_until_worker_launch(self):
        from contextlib import ExitStack
        checked = dict(self.state, targetDevice='tab5')
        self.progress.status.return_value = checked
        body = {'port': '/dev/ttyACM0', 'portIdentity': 'this-device',
                'targetDevice': 'tab5', 'sourceHash': self.digest, 'revision': checked['revision']}
        with ExitStack() as stack:
            def replace(obj, name, **kwargs):
                return stack.enter_context(patch.object(obj, name, **kwargs))
            replace(manager, 'STATE', new=Path(self.temp.name)/'send')
            replace(manager, 'JOB', new=None)
            replace(manager, 'active_work', return_value=False)
            replace(manager.device_setup, 'active_work', return_value=False)
            replace(manager.device_setup, 'ports', return_value=[{'port': body['port'], 'label': 'Tab5'}])
            replace(manager, 'port_identity', return_value=body['portIdentity'])
            start = replace(manager.subprocess, 'Popen')
            start.return_value.poll.return_value = None
            listed = manager.test_ports(self.progress)
            self.assertEqual(listed['ports'][0]['identity'], body['portIdentity'])
            for change in ({'portIdentity': 'previous-device'}, {'sourceHash': 'b'*64}, {'revision': 9},
                           {'targetDevice': 'core2-faces'}, {'port': '/dev/ttyACM1'}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    manager.control({**body, **change}, self.progress)
            with patch.object(manager, 'checked_artifacts', return_value=(dict(checked, revision=11), [record()])), \
                 self.assertRaisesRegex(ValueError, 'changed'):
                manager.control(body, self.progress)
            start.assert_not_called()
            self.assertTrue(manager.control(body, self.progress)['busy'])
            args = start.call_args.args[0]
            self.assertEqual(args[-2], str(manager.WORKER))
            self.assertEqual(json.loads(Path(args[-1]).read_text())['targetDevice'], 'tab5')
            start.assert_called_once()

    def test_no_device_multiple_devices_status_and_busy_never_start_send(self):
        with patch.object(manager, 'JOB', None), patch.object(manager, 'active_work', return_value=False), \
             patch.object(manager.device_setup, 'active_work', return_value=False), patch.object(manager.subprocess, 'Popen') as start:
            for ports, phase in (([], 'not-connected'), ([{'port': '/dev/ttyACM0'}, {'port': '/dev/ttyACM1'}], 'selection-needed')):
                with patch.object(manager.device_setup, 'ports', return_value=ports):
                    self.assertEqual(manager.control({}, self.progress)['phase'], phase)
            manager.status()
            with patch.object(manager.device_setup, 'active_work', return_value=True), self.assertRaisesRegex(ValueError, 'already running'):
                manager.control({}, self.progress)
            start.assert_not_called()

    def test_fresh_checked_digest_allows_legitimate_rebuild_but_never_falls_back_if_mismatched(self):
        changed = cartridge(b'mission.rechecked')
        self.package.write_bytes(changed)
        self.state['build']['cartridgeSha256'] = hashlib.sha256(changed).hexdigest()
        self.assertEqual(manager.checked_artifacts(self.progress)[1][0]['data'], changed)
        # The old snapshot still matches the old cartridge; a failed new proof
        # must not fall back to it and silently send the superseded build.
        self.package.write_bytes(cartridge())
        with self.assertRaisesRegex(ValueError, 'changed since'):
            manager.checked_artifacts(self.progress)


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.api = trusted_api()

    def test_invalid_package_and_resource_identity_are_rejected(self):
        broken = record(b'not a cartridge')
        with self.assertRaises(self.api.TransferError):
            worker.validate_records([broken], self.api)
        with self.assertRaisesRegex(ValueError, 'different game'):
            worker.validate_records([record(resource(b'other.game'), 'p4r'), record()], self.api)
        valid = record(); valid['sha256'] = 'b'*64
        with self.assertRaisesRegex(ValueError, 'bytes changed'):
            worker.validate_records([valid], self.api)

    def test_transfer_reuses_strict_chunks_and_final_digest(self):
        item = record(); size = item['bytes']; digest = bytes.fromhex(item['sha256'])
        reader = Mock(); reader.frame.side_effect = [b'P4A2'+struct.pack('<I',0)+b'\0', b'P4D2\0'+struct.pack('<I',size)+digest]
        with patch.object(self.api, 'negotiate', return_value=(0, size, digest, 4096)), \
             patch.object(self.api, 'WireReader', return_value=reader), patch.object(self.api, 'write_all') as write:
            worker.send_bytes(item, Mock(), self.api)
            write.assert_called_once()
            self.assertEqual(reader.frame.call_args.args, (self.api.DONE_MAGIC, 41, 180.0))
        reader.frame.side_effect = [b'P4A2'+struct.pack('<I',0)+b'\0', b'P4D2\0'+struct.pack('<I',size)+b'x'*32]
        with patch.object(self.api, 'negotiate', return_value=(0, size, digest, 4096)), \
             patch.object(self.api, 'WireReader', return_value=reader), patch.object(self.api, 'write_all'), \
             self.assertRaisesRegex(self.api.TransferError, 'completion proof'):
            worker.send_bytes(item, Mock(), self.api)

    def test_already_present_must_prove_exact_size_and_digest(self):
        item = record()
        with patch.object(self.api, 'negotiate', return_value=(10, 0, bytes(32), 0)), patch.object(self.api, 'write_all') as write:
            with self.assertRaisesRegex(ValueError, 'exact selected game'):
                worker.send_bytes(item, Mock(), self.api)
            write.assert_not_called()
        with patch.object(self.api, 'negotiate', return_value=(10, item['bytes'], bytes.fromhex(item['sha256']), 0)), patch.object(self.api, 'write_all') as write:
            worker.send_bytes(item, Mock(), self.api)
            write.assert_not_called()

    def test_one_reserved_connection_and_changed_usb_fail_before_any_upload(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(manager, 'STATE', Path(tmp)):
            operation = 'a'*24; folder = Path(tmp)/operation; folder.mkdir()
            records = [record(resource(), 'p4r'), record()]
            for item in records: (folder/item['name']).write_bytes(item['data'])
            request = {'action': 'send', 'folder': str(folder), 'files': [{k:v for k,v in r.items() if k != 'data'} for r in records],
                       'port': '/dev/ttyACM0', 'portIdentity': 'one-unit', 'operationId': operation, 'requestToken': 'c'*48,
                       'authorizedAt': time.time(), 'expiresAt': time.time()+300}
            connection = Mock(); events = []
            with patch.object(manager, 'port_identity', side_effect=['one-unit', 'another-unit']), \
                 patch.object(worker, 'open_exclusive_port', return_value=connection), patch.object(worker, 'send_bytes') as send:
                with self.assertRaisesRegex(ValueError, 'changed before'):
                    worker.operate(request, lambda **value: events.append(value), Mock(), self.api)
                send.assert_not_called(); connection.close.assert_called_once()
            connection.reset_mock()
            with patch.object(manager, 'port_identity', return_value='one-unit'), \
                 patch.object(worker, 'open_exclusive_port', return_value=connection) as reserve, patch.object(worker, 'send_bytes') as send:
                worker.operate(request, lambda **value: events.append(value), Mock(), self.api)
                self.assertEqual(reserve.call_args.kwargs, {'content_only': True})
                reserve.assert_called_once(); connection.close.assert_called_once()
                self.assertEqual([c.args[0]['kind'] for c in send.call_args_list], ['p4r', 'p4g'])
                self.assertTrue(all(c.args[1] is connection for c in send.call_args_list))
                self.assertTrue(events[-1]['checksumVerified'])
                self.assertNotIn('played', events[-1])

    def test_expired_request_never_opens_device(self):
        request = {'operationId': 'a'*24, 'requestToken': 'b'*48, 'authorizedAt': 1, 'expiresAt': 2}
        with patch.object(worker, 'open_exclusive_port') as reserve, self.assertRaisesRegex(ValueError, 'expired'):
            worker.operate(request, Mock(), Mock(), self.api)
        reserve.assert_not_called()

    def test_missing_sd_times_out_without_payload_or_verified_success(self):
        response = bytearray(52); response[:4] = self.api.READY_MAGIC; response[4] = 2
        reader = Mock(); reader.frame.return_value = bytes(response)
        with patch.object(self.api, 'WireReader', return_value=reader), \
             patch.object(self.api.time, 'monotonic', side_effect=[0, 0, 100]), \
             patch.object(self.api.time, 'sleep'), patch.object(self.api, 'write_all') as write, \
             self.assertRaisesRegex(self.api.TransferError, 'did not become ready'):
            worker.send_bytes(record(), Mock(), self.api)
        self.assertTrue(all(call.args[1].startswith(self.api.REQUEST_MAGIC) for call in write.call_args_list))


if __name__ == '__main__':
    unittest.main()
