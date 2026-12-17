"""Call notes: People/<name>.md opens on ringing and gets a dated line after an answered call."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_callnotes as cn


class FakeEvents:
    def __init__(self):
        self.listeners = []

    def emit(self, name, data):
        for fn in self.listeners:
            fn(name, data)


class TestCallNotes(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.notes = Path(tempfile.mkdtemp())
        (self.notes / "People").mkdir()
        self.note = self.notes / "People" / "Anna Berg.md"
        self.note.write_text("Ref 4411")
        self.opened = []
        self.events = FakeEvents()
        cn.CallNotes(self.conf, self.events, notes_dir=self.notes, opener=self.opened.append, run=lambda fn: fn())

    def test_off_by_default(self):
        self.events.emit("call-ringing", {"name": "Anna Berg"})
        self.assertEqual(self.opened, [])

    def test_opens_and_logs_the_call(self):
        (self.conf / cn.FLAG).touch()
        self.events.emit("call-ringing", {"name": "Anna Berg", "number": "+49"})
        self.assertEqual(self.opened, [self.note])
        self.events.emit("call-ended", {"name": "Anna Berg", "answered": "yes", "duration": "725"})
        lines = self.note.read_text().splitlines()
        self.assertEqual(lines[0], "Ref 4411")
        self.assertRegex(lines[1], r"^- \d\d \w{3} \d{4} \d\d:\d\d, call, 12 min$")
        self.events.emit("call-ended", {"name": "Anna Berg", "answered": "no", "duration": "0"})
        self.assertEqual(len(self.note.read_text().splitlines()), 2)  # missed calls aren't logged

    def test_names_cannot_leave_the_folder(self):
        (self.conf / cn.FLAG).touch()
        (self.notes / "secret.md").write_text("x")
        for name in ("../secret", "..", "", None, "Nobody"):
            self.assertIsNone(cn.note_path(name, self.notes), name)


if __name__ == "__main__":
    unittest.main()
