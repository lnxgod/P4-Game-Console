"""A confirmed writer must release the station before announcing that it has opened."""
import threading
import time
import unittest
import uuid
from unittest.mock import patch

import test_weekend_projects as fixtures
import weekend_revisions
import weekend_workshop


class WriterAdmission(unittest.TestCase):
    def test_finished_receipt_and_following_game_with_slow_worker_cleanup(self):
        seat = fixtures.ProjectTests()
        seat.setUp()
        self.addCleanup(seat.doCleanups)
        _, game, _, _ = seat.seed()
        self.assertEqual(seat.dispatch.call_count, 1)
        call = str(uuid.uuid4())
        parent = {'mode':'remix', **{k:game[k] for k in ('creationId','callId','sourceHash')}}
        idea = {'idea':'Find keys in the moon garden','twist':'Find a luminous golden key','title':'Key Moon'}
        details = ['Place the golden key below a moonflower.']
        with patch.object(weekend_revisions, 'seed_fork', side_effect=OSError('interrupted copy')):
            self.assertEqual(weekend_workshop.start(call,'core2',idea,details,parent=parent)['phase'],'workshop-unavailable')

        received = threading.Event()
        release = threading.Event()
        original = seat.dispatch.side_effect

        def slow_acknowledgment(*args):
            reply = original(*args)
            received.set()
            if not release.wait(12):
                raise RuntimeError('Test writer acknowledgement was not released')
            return reply

        def wait_until_finished():
            deadline = time.monotonic()+12
            while time.monotonic()<deadline:
                if (not weekend_workshop.ADMISSION.locked()
                        and weekend_workshop.recover(call,'core2',True)['phase']=='workshop-started'):
                    return
                time.sleep(.02)
            self.fail('The previous writer did not return the station')

        with patch.object(seat.dispatch,'side_effect',slow_acknowledgment):
            self.assertEqual(weekend_workshop.recover(call,'core2',False)['phase'],'workshop-starting')
            try:
                self.assertTrue(received.wait(12))
                self.assertTrue(weekend_workshop.ADMISSION.locked())
                self.assertEqual(weekend_workshop.recover(call,'core2',True)['phase'],'workshop-starting')
            finally:
                release.set()
                wait_until_finished()

        self.assertEqual(seat.dispatch.call_count,2)
        fresh = weekend_workshop.start(str(uuid.uuid4()),'core2',idea,details)
        self.assertEqual(fresh['phase'],'workshop-started',fresh)
        self.assertEqual(seat.dispatch.call_count,3)
