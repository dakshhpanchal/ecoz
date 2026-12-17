"""Welcome back: one card after you were away, built from the notifications and calls that arrived meanwhile."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_welcome as wb

SMS = "com.google.android.apps.messaging"


class FakeReply:
    def __init__(self, value):
        self.value = value

    def unpack(self):
        return (self.value,)


class TestMissed(unittest.TestCase):
    def test_summary(self):
        m = wb.Missed()
        m.notification("Messages", SMS, "Mum", "Dinner?", "k1")
        m.notification("Messages", SMS, "Mum", "Dinner?", "k1")      # the same update again: once
        m.notification("Messages", SMS, "Mum", "Call me", "k1")      # a new message in the conversation
        for i in range(9):
            m.notification("Slack" if i < 6 else "Gmail", "x", f"t{i}", "", f"n{i}")
        m.notification("Phone", "com.google.android.dialer", "Missed call", "", "d1")  # counted from the call
        m.call("ringing", "+441234567", "Ravi")
        m.call("ended", "", "")
        m.call("ringing", "+449999", "Sam")
        m.call("active", "", "")                                     # answered: not missed
        m.call("ended", "", "")
        self.assertEqual(m.summary(40), "While you were away (40 min): 2 texts from Mum, a missed call from Ravi, "
                                        "9 notifications from Slack and Gmail.")
        self.assertEqual(m.summary(40, hide_names=True),
                         "While you were away (40 min): 2 texts, a missed call, 9 notifications from Slack and Gmail.")
        self.assertEqual(m.call_back(), ("Ravi", "+441234567"))

    def test_text_is_kept_only_for_ollama(self):
        m = wb.Missed()
        m.notification("Messages", SMS, "Mum", "secret", "k1")
        self.assertEqual(m.text_lines, [])
        m.notification("Messages", SMS, "Mum", "hello", "k1", keep_text=True)
        self.assertEqual(m.text_lines, [("Mum", "hello")])


class TestWelcomeBack(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.cards, self.published, self.opened, self.ollama = [], [], [], []

        def notify(method, args, fmt, reply):
            self.cards.append(args)
            return FakeReply(len(self.cards))

        def ask(lines, model):
            self.ollama.append((lines, model))
            return "Mum wants to know about dinner."

        self.feature = wb.WelcomeBack(self.conf, self.moments, notify, lambda e, **_: self.published.append(e),
                                      self.opened.append, ask_ollama=ask, run=lambda fn: fn())

    def away(self, minutes=40):
        self.feature.lock_changed(True, now=0)
        self.moments.emit("notification", app="Messages", package=SMS, title="Mum", text="Dinner?", key="k1")
        self.moments.emit("call", state="ringing", number="+441234567", name="Ravi")
        self.moments.emit("call", state="ended", number="", name="")
        return self.feature.lock_changed(False, now=minutes * 60)

    def test_one_card_after_a_long_absence(self):
        self.away()
        [card] = self.cards
        self.assertEqual(card[3], "Welcome back")
        self.assertIn("a text from Mum, a missed call from Ravi", card[4])
        self.assertIn("Open Texts", card[5])
        self.assertIn("Call Ravi back", card[5])
        self.assertEqual(self.ollama, [])  # off by default

    def test_buttons(self):
        self.away()
        self.assertTrue(self.feature.action_invoked(1, "texts"))
        self.assertEqual(self.opened, ["texts"])
        self.assertTrue(self.moments.action_invoked(1, "call-back"))
        self.assertEqual(json.loads(self.published[0]["value"]), {"action": "dial", "number": "+441234567"})
        self.assertFalse(self.feature.action_invoked(99, "texts"))  # someone else's notification

    def test_nothing_for_a_short_absence_or_when_nothing_happened(self):
        self.away(minutes=2)
        self.feature.lock_changed(True, now=0)
        self.feature.lock_changed(False, now=3600)
        self.assertEqual(self.cards, [])

    def test_presence_starts_and_ends_an_absence_while_unlocked(self):
        self.moments.locked = False
        self.moments.tick({"state": "near"}, now=0)
        self.moments.tick({"state": "away"}, now=10)
        self.moments.emit("notification", app="Slack", package="com.slack", title="#general", text="hi", key="s")
        self.moments.tick({"state": "near"}, now=10 + 600)
        self.assertEqual(len(self.cards), 1)
        self.assertIn("a notification from Slack", self.cards[0][4])

    def test_off_switch(self):
        (self.conf / wb.FLAG_OFF).touch()
        self.away()
        self.assertEqual(self.cards, [])

    def test_ollama_line_when_switched_on(self):
        (self.conf / wb.FLAG_OLLAMA).write_text("llama3.2")
        self.away()
        self.assertEqual(self.ollama, [([("Mum", "Dinner?")], "llama3.2")])
        self.assertEqual(len(self.cards), 2)
        self.assertEqual(self.cards[1][1], 1)  # replaces the first card
        self.assertTrue(self.cards[1][4].endswith("Mum wants to know about dinner."))

    def test_ollama_unreachable_means_no_line(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            self.assertIsNone(wb.ollama_line([("Mum", "hi")]))


if __name__ == "__main__":
    unittest.main()
