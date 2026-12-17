""""Was that you?": an unlock or a wrong password while the phone is away asks the phone, and only then."""
import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_wasthatyou as wty


class FakeProcess:
    def __init__(self):
        self.stdout = iter(())
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self):
        return 0


class TestMoments(unittest.TestCase):
    def test_only_changes_are_passed_on(self):
        m = penger_moments.Moments(log=lambda *_: None)
        seen = []
        m.on("presence", lambda old, new, **_: seen.append((old, new)))
        for t, state in enumerate(["near", "near", "mid", "away", "away", "near"]):
            m.tick({"state": state}, now=t)
        self.assertEqual(seen, [(None, "near"), ("near", "mid"), ("mid", "away"), ("away", "near")])

    def test_away_for_and_heard(self):
        m = penger_moments.Moments(log=lambda *_: None)
        self.assertFalse(m.heard_recently(10, now=0))
        m.tick({"state": "near"}, now=0)
        m.tick({"state": "away"}, now=5)
        self.assertEqual(m.away_for(now=70), 65)
        self.assertTrue(m.heard_recently(100, now=70))
        m.tick(None, now=71)  # proximity switched off: not "away"
        self.assertEqual(m.away_for(now=200), 0)

    def test_lock_changes_once(self):
        m = penger_moments.Moments(log=lambda *_: None)
        seen = []
        m.on("lock", lambda locked: seen.append(locked))
        for locked in (True, True, False, False, True):
            m.lock_changed(locked)
        self.assertEqual(seen, [True, False, True])

    def test_a_failing_hook_does_not_stop_others(self):
        m = penger_moments.Moments(log=lambda *_: None)
        seen = []
        m.on("lock", lambda locked: 1 / 0)
        m.on("lock", lambda locked: seen.append(locked))
        m.lock_changed(True)
        self.assertEqual(seen, [True])


class TestWasThatYou(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.sent, self.locks, self.started = [], [], []
        self.lock_ok = True

        def popen(cmd, **_):
            self.started.append(cmd)
            return FakeProcess()

        self.feature = wty.WasThatYou(self.conf, self.moments, self.sent.append,
                                      lock=lambda: self.locks.append(1) or self.lock_ok, popen=popen)

    def leave(self, at=0):
        self.moments.tick({"state": "near"}, now=at)
        self.moments.tick({"state": "away"}, now=at + 1)

    def alerts(self):
        return [json.loads(e["value"]) for e in self.sent if e["type"] == "was-that-you"]

    def test_unlock_while_away_asks_the_phone(self):
        self.leave()
        self.moments.lock_changed(True)
        self.feature.lock_changed(False, now=100)
        [alert] = self.alerts()
        self.assertEqual(alert["kind"], "unlock")
        self.assertEqual(self.feature.answer({"id": alert["id"], "answer": "lock"}, now=110), {"locked": True})
        self.assertEqual(self.locks, [1])
        with self.assertRaises(ValueError):  # an alert is answerable once
            self.feature.answer({"id": alert["id"], "answer": "lock"}, now=111)

    def test_it_was_me_does_not_lock(self):
        self.leave()
        self.feature.lock_changed(False, now=100)
        alert = self.alerts()[0]
        self.assertEqual(self.feature.answer({"id": alert["id"], "answer": "me"}, now=110), {"locked": False})
        self.assertEqual(self.locks, [])

    def test_expired_or_unknown_answers_are_refused(self):
        self.leave()
        self.feature.lock_changed(False, now=100)
        alert = self.alerts()[0]
        with self.assertRaises(ValueError):
            self.feature.answer({"id": alert["id"], "answer": "lock"}, now=100 + wty.ANSWER_SECONDS + 1)
        with self.assertRaises(ValueError):
            self.feature.answer({"id": "nope", "answer": "lock"}, now=101)
        with self.assertRaises(ValueError):
            self.feature.answer({"id": alert["id"], "answer": "rm -rf"}, now=101)
        self.assertEqual(self.locks, [])

    def test_no_alert_when_near_briefly_away_or_never_heard(self):
        self.moments.tick({"state": "near"}, now=0)
        self.feature.lock_changed(False, now=10)
        self.moments.tick({"state": "away"}, now=20)
        self.feature.lock_changed(False, now=30)  # away for only 10 s
        self.assertEqual(self.alerts(), [])
        fresh = penger_moments.Moments(log=lambda *_: None)
        feature = wty.WasThatYou(self.conf, fresh, self.sent.append, lock=lambda: True)
        fresh.tick({"state": "away"}, now=0)  # the beacon was never heard here: proximity isn't really set up
        feature.lock_changed(False, now=500)
        self.assertEqual(self.alerts(), [])

    def test_off_switch(self):
        (self.conf / wty.FLAG).touch()
        self.leave()
        self.feature.lock_changed(False, now=100)
        self.assertEqual(self.alerts(), [])

    def test_journal_followed_only_while_locked_and_away(self):
        self.moments.tick({"state": "near"}, now=0)
        self.moments.lock_changed(True)
        self.assertEqual(self.started, [])
        self.moments.tick({"state": "away"}, now=1)
        self.moments.tick({"state": "away"}, now=30)
        self.assertEqual(self.started, [])  # not away long enough yet
        self.moments.tick({"state": "away"}, now=62)
        self.assertEqual(len(self.started), 1)
        process = self.feature._process
        self.moments.tick({"state": "near"}, now=63)  # you are back: stop following
        self.assertTrue(process.terminated)
        self.assertIsNone(self.feature._process)

    def test_wrong_passwords_are_counted_and_throttled(self):
        self.leave()
        self.feature.failed_login(now=100)
        self.feature.failed_login(now=110)
        self.feature.failed_login(now=120)
        self.feature.failed_login(now=161)
        self.assertEqual([(a["kind"], a["count"]) for a in self.alerts()], [("failed", 1), ("failed", 3)])

    def test_failed_login_lines(self):
        line = "pam_unix(kde:auth): authentication failure; logname=pilot uid=1000 euid=1000 tty= ruser= rhost=  user=pilot"
        self.assertTrue(wty.is_failed_login(line, "pilot"))
        self.assertFalse(wty.is_failed_login(line, "other"))
        self.assertFalse(wty.is_failed_login("pam_unix(sudo:session): session opened for user root", "pilot"))


if __name__ == "__main__":
    unittest.main()
