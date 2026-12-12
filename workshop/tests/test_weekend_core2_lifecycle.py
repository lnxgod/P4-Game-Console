"""One Workshop project from its first delivery through an update and independent remix.

The writer, toolchain, desktop and serial port are fixtures. The Studio selection,
snapshot checks, delivery database, USB worker and transfer protocol are real.
"""
from contextlib import nullcontext
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch
import uuid

import test_weekend_install as install
import test_weekend_projects as project
import build_snapshots
import core2_flash
import core2_mission
import weekend_delivery as delivery
import weekend_install as jobs
import weekend_install_transfer as usb
import weekend_projects as projects


class Core2Lifecycle(TestCase):
    setUp = project.ProjectTests.setUp
    progress = project.ProjectTests.progress
    create_chat = project.ProjectTests.create_chat
    dispatch_idea = project.ProjectTests.dispatch_idea
    build = project.ProjectTests.build
    seed = project.ProjectTests.seed
    follow = project.ProjectTests.follow

    def checked(self, change, image_size):
        p = self.progress()
        state = p.read()
        game = p.game_dir(state)
        with (game/'core2/main/game.cpp').open('a') as source:
            source.write('\n'+change+'\n')
        digest = p.source_hash(state)
        app = install.make_image(image_size)
        firmware = p.project/'build-host'/('mission-'+game.name)/core2_flash.NAME
        firmware.parent.mkdir(parents=True, exist_ok=True)
        firmware.write_bytes(bytes(0x10000)+app)
        build = dict(status='passed', sourceHash=digest, targetDevice=state['gameDevice'],
                     firmware=str(firmware), firmwareSha256=sha256(firmware.read_bytes()).hexdigest(),
                     snapshotFormat='firmware-sha256', choices={'title':state['choices']['title']})
        base = core2_mission.snapshot_root(p.directory/'mission-builds', build)
        build['snapshot'] = str(build_snapshots.publish(base, game, firmware, digest, state['learnerId']))

        def finish(s):
            s['build'] = build
            s['intent']['execution'] = {'status':'passed', 'sourceHash':digest}
        p.change('fixture-check-passed', finish)
        row, = projects.rows(creation=p.studio_creation_id)
        info = projects.current_result(row)
        self.assertEqual(info['phase'], 'ready', info)
        return info, game, sha256(app).hexdigest()

    def transfer(self, info, library, *, retry=False):
        p = self.progress()
        board = install.Board(library)
        board.capacity, board.maximum = 12, 0x110000
        with patch.object(jobs.subprocess, 'Popen') as start:
            if retry:
                row, = projects.rows(creation=info['creationId'])
                body = dict(port=self.port['port'], requestId=str(uuid.uuid4()), creationId=info['creationId'],
                            sourceHash=info['sourceHash'], portIdentity=self.port['identity'])
                delivery.manual(row, p, p.read(), body)
            else:
                delivery.tick()
            current = delivery.summary(info['creationId'], info['intentId'])
            self.assertEqual(current['phase'], 'installing', current)
            start.assert_called_once()
        request, = (jobs.directory()/current['requestId']).glob('*.request.json')
        with patch('missions.Progress', return_value=p), patch.object(usb, 'connection', return_value=nullcontext(board)), \
                patch.object(jobs.signal, 'signal'), patch.object(jobs.signal, 'alarm'):
            jobs.worker(request)
        delivery.tick()
        return board, delivery.summary(info['creationId'], info['intentId'])

    def test_features_update_a_full_library_and_remix_needs_its_own_slot(self):
        self.seed()
        self.port = {'identity':'f'*64, 'port':'/dev/ttyUSB1', 'autoEligible':True}
        self.enterContext(patch.object(jobs.device_send, 'STATE', self.root/'private/spool'))
        self.enterContext(patch.object(jobs.device_send, 'active_work', return_value=False))
        self.enterContext(patch.object(jobs.device_setup, 'active_work', return_value=False))
        self.enterContext(patch.object(jobs, 'ports', return_value={'ports':[self.port]}))
        self.enterContext(patch.object(jobs.device_send, 'transfer_tools', return_value=(
            lambda:[self.port], lambda port:self.port['identity'], core2_flash.checked_artifacts, None)))
        # The synthetic app has a real descriptor and checksum but no IDF bootloader.
        self.enterContext(patch.object(core2_flash, 'regions', side_effect=lambda fw:((0x10000, fw[0x10000:]),)))
        self.enterContext(patch.object(delivery, 'writer_idle', return_value=True))
        others = {f'other{i}':('1'*64, f'Other {i}') for i in range(11)}
        original, game, first = self.checked('int stars = 3;', 1036)
        full, receipt = self.transfer(original, others)
        self.assertTrue(receipt.get('checksumVerified'), receipt)
        self.assertEqual(full.games[game.name][0], first)
        self.assertEqual(len(full.games), 12)

        self.follow(original, 'features')
        edited, same, second = self.checked('int blueKeys = 1;', 1236)
        self.assertEqual((edited['creationId'], same), (original['creationId'], game))
        updated, receipt = self.transfer(edited, full.games)
        self.assertTrue(receipt.get('checksumVerified'), receipt)
        self.assertEqual(updated.games, {**others, game.name:(second, full.games[game.name][1])})
        saved = build_snapshots.inventory(game)

        self.follow(edited, 'remix', title='Moon Echo')
        remix, fork, third = self.checked('int bonusRows = 2;', 1436)
        self.assertNotEqual(remix['creationId'], original['creationId'])
        self.assertNotEqual(fork.name, game.name)
        blocked, receipt = self.transfer(remix, updated.games)
        self.assertEqual(receipt['phase'], 'failed', receipt)
        self.assertIn('full', receipt['message'])
        self.assertNotIn('BEGIN', blocked.commands)
        self.assertEqual(blocked.games, updated.games)

        free = dict(blocked.games)
        del free['other0']
        done, receipt = self.transfer(remix, free, retry=True)
        self.assertTrue(receipt.get('checksumVerified'), receipt)
        self.assertEqual(done.games, {**free, fork.name:(third, 'Moon Echo')})
        self.assertEqual(build_snapshots.inventory(game), saved)
