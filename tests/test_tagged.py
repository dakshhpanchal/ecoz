"""@desk and @out: tagged items are found, shown at the first keypress after arriving, and ticked off."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_notes
import penger_tagged as tg


class FakeReply:
    def __init__(self, value):
        self.value = value

    def unpack(self):
        return (self.value,)


class FakeEvents:
    def __init__(self):
        self.listeners = []


class TestTagged(unittest.TestCase):
    def setUp(self):
        self.store = penger_notes.NoteStore(tempfile.mkdtemp())
        self.nid = self.store.save(None, "Inbox", "todo",
                                   "- [ ] reply to the landlord @desk\n- [x] old @desk\n- [ ] take the charger @out\n"
                                   "- [ ] email@desk.com\n")

    def test_finds_open_items_by_tag(self):
        notes = self.store.list()
        self.assertEqual(tg.tagged(notes, "desk"), [(self.nid, "reply to the landlord @desk")])
        self.assertEqual(tg.tagged(notes, "out"), [(self.nid, "take the charger @out")])
        self.assertEqual(tg.shown_text("reply to the landlord @desk"), "reply to the landlord")

    def test_tick_off_edits_the_markdown(self):
        self.assertTrue(tg.tick_off(self.store, self.nid, "reply to the landlord @desk"))
        body = self.store.list()[0]["body"]
        self.assertIn("- [x] reply to the landlord @desk", body)
        self.assertFalse(tg.tick_off(self.store, self.nid, "reply to the landlord @desk"))

    def test_arrival_then_keypress_shows_once(self):
        conf = Path(tempfile.mkdtemp())
        moments = penger_moments.Moments(log=lambda *_: None)
        events, sent, shown = FakeEvents(), [], []
        idle = [60.0]
        now = [0.0]

        def notify(_method, args, *_):
            shown.append(args[4])
            return FakeReply(len(shown))

        desk = tg.DeskTodos(conf, moments, events, notify, lambda e, queue_offline=True: sent.append(e),
                            lambda page=None: None, lambda: idle[0], store=self.store, run=lambda fn: fn(),
                            clock=lambda: now[0])
        moments.locked = False
        for listener in events.listeners:
            listener("phone-arrive", {})
        moments.tick(None)
        self.assertEqual(shown, [])          # not touched yet
        idle[0] = 1.0
        moments.tick(None)
        self.assertEqual(shown, ["reply to the landlord"])
        desk.event("phone-arrive", {})       # again within the cooldown: nothing
        moments.tick(None)
        self.assertEqual(len(shown), 1)
        self.assertTrue(moments.action_invoked(1, "done"))
        self.assertEqual(tg.tagged(self.store.list(), "desk"), [])
        desk.event("phone-leave", {})
        self.assertEqual(sent, [{"type": "phone-left", "value": ""}])

    def test_off(self):
        conf = Path(tempfile.mkdtemp())
        (conf / tg.FLAG_OFF).touch()
        moments = penger_moments.Moments(log=lambda *_: None)
        desk = tg.DeskTodos(conf, moments, FakeEvents(), None, lambda *a, **k: None, None, lambda: 0.0,
                            store=self.store, run=lambda fn: self.fail("shown"))
        desk.event("phone-arrive", {})
        moments.tick(None)


if __name__ == "__main__":
    unittest.main()
