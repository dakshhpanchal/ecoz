"""penger status: the bar's summary and the change-only stream."""
import io
import json
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_statusbar as sb


def summary(**kw):
    args = dict(paired=True, connected=True, near=True, battery={"level": 64, "charging": False}, call=None,
                notifications=[], sms_keys={})
    args.update(kw)
    return sb.summary(**args)


class TestSummary(unittest.TestCase):
    def test_battery_and_texts(self):
        notes = [{"key": "a", "title": "Mum", "text": "secret"}, {"key": "b", "title": "Mum", "text": "x"},
                 {"key": "c", "title": "Slack", "text": "y"}]
        bar = summary(notifications=notes, sms_keys={"a": True, "b": True})
        self.assertEqual(bar["text"], "64% · 2 texts")
        self.assertEqual(bar["texts_from"], ["Mum"])
        self.assertEqual(bar["notifications"], 3)
        self.assertEqual(bar["percentage"], 64)
        self.assertIn("near", bar["class"])
        self.assertNotIn("secret", json.dumps(bar))  # never message text

    def test_call_wins(self):
        bar = summary(call={"state": "ringing", "number": "+1", "name": "Ravi"})
        self.assertEqual(bar["text"], "Ringing: Ravi")
        self.assertIn("ringing", bar["class"])

    def test_offline_and_unpaired(self):
        self.assertEqual(summary(connected=False)["text"], "offline")
        self.assertNotIn("percentage", summary(connected=False))  # an old level would mislead
        self.assertEqual(summary(paired=False, connected=False)["text"], "")


class TestFeedAndStream(unittest.TestCase):
    def test_wait_returns_on_change_without_timeout(self):
        feed = sb.Feed()
        threading.Timer(0.05, feed.changed).start()
        start = time.monotonic()
        self.assertEqual(feed.wait(0, 5), 1)
        self.assertLess(time.monotonic() - start, 2)

    def test_stream_writes_only_changes(self):
        feed = sb.Feed()
        state = {"n": 1}
        out = io.BytesIO()
        steps = iter([lambda: None, lambda: state.update(n=2), lambda: None])
        stops = {"count": 0}

        def stop():
            stops["count"] += 1
            if stops["count"] > 1:
                step = next(steps, None)
                if step is None:
                    return True
                step()
                feed.changed()
            return False

        sb.stream(out, lambda: dict(state), feed=feed, keepalive=1, stop=stop)
        lines = out.getvalue().decode().split("\n")
        self.assertEqual([json.loads(l)["n"] for l in lines if l.strip()], [1, 2])

    def test_follow_prints_each_line_once_and_down_when_unreachable(self):
        out = io.StringIO()

        class Stop(Exception):
            pass

        def no_sleep(_s):
            raise Stop

        old_sleep, old_connect = sb.time.sleep, sb._connect
        sb.time.sleep = no_sleep
        sb._connect = lambda conf, timeout: (_ for _ in ()).throw(OSError("refused"))
        try:
            with self.assertRaises(Stop):
                sb.follow(Path("/nonexistent"), out)
        finally:
            sb.time.sleep, sb._connect = old_sleep, old_connect
        self.assertFalse(json.loads(out.getvalue())["running"])

    def test_notifying_wrapper(self):
        feed = sb.Feed()
        self.assertEqual(sb.notifying(lambda m: {"x": m}, feed)(1), {"x": 1})
        self.assertEqual(feed.version, 1)


if __name__ == "__main__":
    unittest.main()
