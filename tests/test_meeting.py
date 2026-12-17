"""Meeting guard: reading pw-dump's monitor output, and the reply to a caller."""
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_meeting


def node(node_id, media_class, state):
    return {"id": node_id, "type": "PipeWire:Interface:Node",
            "info": {"state": state, "props": {"media.class": media_class}}}


def dump(objects):
    """pw-dump's layout: a top-level array per update, '[' and ']' on lines of their own."""
    return (json.dumps(objects, indent=2) + "\n").splitlines(keepends=True)


class TestCaptureTracker(unittest.TestCase):
    def feed(self, tracker, objects):
        applied = [tracker.feed_line(line) for line in dump(objects)]
        self.assertEqual(applied.count(True), 1)

    def test_microphone_running_then_idle(self):
        t = penger_meeting.CaptureTracker()
        self.feed(t, [node(60, "Audio/Source", "suspended"), node(58, "Audio/Sink", "running")])
        self.assertFalse(t.in_use())  # music playing is not a meeting
        self.feed(t, [node(60, "Audio/Source", "running")])
        self.assertTrue(t.in_use())
        self.feed(t, [node(60, "Audio/Source", "idle")])
        self.assertFalse(t.in_use())

    def test_camera_and_removal(self):
        t = penger_meeting.CaptureTracker()
        self.feed(t, [node(79, "Video/Source", "running")])
        self.assertTrue(t.in_use())
        self.feed(t, [{"id": 79, "info": None}])
        self.assertFalse(t.in_use())

    def test_partial_and_broken_output(self):
        t = penger_meeting.CaptureTracker()
        self.assertFalse(t.feed_line("noise before any array\n"))
        for line in ["[\n", "  {broken\n", "]\n"]:
            self.assertFalse(t.feed_line(line))
        self.assertFalse(t.in_use())


class TestReply(unittest.TestCase):
    def test_texts_the_caller(self):
        sms = MagicMock()
        sms.ask.return_value = {"ok": True}
        self.assertTrue(penger_meeting.reply_busy(sms, "+15551234567"))
        sms.ask.assert_called_once_with({"op": "send", "address": "+15551234567", "text": penger_meeting.REPLY_TEXT})

    def test_failure_is_logged_not_raised(self):
        sms = MagicMock()
        sms.ask.return_value = {"ok": False, "error": "Texts are off"}
        logged = []
        self.assertFalse(penger_meeting.reply_busy(sms, "123", log=logged.append))
        self.assertIn("Texts are off", logged[0])


if __name__ == "__main__":
    unittest.main()
