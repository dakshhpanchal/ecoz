"""The laptop tells the phone before it sleeps, and turns the phone away until it wakes."""
import os
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import ecoz_sleep  # noqa: E402


class FakeHub:
    def __init__(self, connected=True):
        self.events, self.closed, self.live = [], 0, connected

    def publish(self, event, queue_offline=True):
        self.events.append((event, queue_offline))

    def close_all(self):
        self.closed += 1
        self.live = False  # the stream thread ends once it reads CLOSE

    def connected(self):
        return self.live


def notice(hub):
    return ecoz_sleep.SleepNotice(hub.publish, hub.close_all, hub.connected)


def wait_threads():
    for t in threading.enumerate():
        if t.name == "sleep-notice":
            t.join(5)


class SleepNoticeTest(unittest.TestCase):
    def test_going_to_sleep_tells_the_phone_then_closes_its_stream(self):
        hub = FakeHub()
        n = notice(hub)
        n.prepare(True)
        wait_threads()
        self.assertEqual(hub.events, [({"type": "laptop-sleep", "value": ""}, False)])
        self.assertEqual(hub.closed, 1)
        self.assertTrue(n.asleep())

    def test_no_phone_no_message(self):
        hub = FakeHub(connected=False)
        n = notice(hub)
        n.prepare(True)
        wait_threads()
        self.assertEqual(hub.events, [])
        self.assertEqual(hub.closed, 0)
        self.assertTrue(n.asleep())

    def test_waking_up_lets_the_phone_back_and_retakes_the_lock(self):
        hub = FakeHub()
        n = notice(hub)
        taken = []
        n._inhibit = lambda: taken.append(1) or os.open(os.devnull, os.O_RDONLY)
        n._take()
        n.prepare(True)
        wait_threads()
        self.assertIsNone(n._fd)  # released so the suspend can go on
        n.prepare(False)
        self.assertFalse(n.asleep())
        self.assertEqual(len(taken), 2)
        self.assertIsNotNone(n._fd)
        n._release()

    def test_lock_released_after_grace_even_if_the_stream_hangs(self):
        hub = FakeHub()
        hub.close_all = lambda: None  # the stream never closes
        now = [0.0]

        def sleep(s):
            now[0] += s

        n = ecoz_sleep.SleepNotice(hub.publish, hub.close_all, hub.connected, clock=lambda: now[0], sleep=sleep)
        n._inhibit = lambda: os.open(os.devnull, os.O_RDONLY)
        n._take()
        n.prepare(True)
        wait_threads()
        self.assertIsNone(n._fd)
        self.assertGreaterEqual(now[0], ecoz_sleep.GRACE)


if __name__ == "__main__":
    unittest.main()
