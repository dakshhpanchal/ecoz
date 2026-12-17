"""Travel time zone: only installed zone names are accepted, the laptop asks once, then switches."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_moments
import penger_timezone as tz


class FakeReply:
    def unpack(self):
        return (7,)


class TestTimezone(unittest.TestCase):
    def setUp(self):
        self.zoneinfo = Path(tempfile.mkdtemp())
        (self.zoneinfo / "Europe").mkdir()
        (self.zoneinfo / "Europe" / "Berlin").write_bytes(b"TZif")
        (self.zoneinfo / "UTC").write_bytes(b"TZif")
        self.conf = Path(tempfile.mkdtemp())
        self.moments = penger_moments.Moments(log=lambda *_: None)
        self.asked, self.set = [], []
        self.zone = tz.TravelZone(self.conf, self.moments, self.notify, current=lambda: "UTC",
                                  set_zone=self.set.append, run=lambda fn: fn(), zoneinfo=self.zoneinfo)

    def notify(self, _method, args, *_):
        self.asked.append(args[4])
        return FakeReply()

    def test_valid(self):
        self.assertTrue(tz.valid("Europe/Berlin", self.zoneinfo))
        for bad in ("../etc/passwd", "Europe/../../x", "Mars/Olympus", "", None, "Europe/Berlin; rm", "/UTC"):
            self.assertFalse(tz.valid(bad, self.zoneinfo), bad)

    def test_off_by_default(self):
        self.assertEqual(self.zone.phone_post({"tz": "Europe/Berlin"}), {"enabled": False})
        self.assertEqual(self.asked, [])
        with self.assertRaises(ValueError):
            self.zone.phone_post({"tz": "../../etc/shadow"})

    def test_asks_once_then_switches_on_the_button(self):
        (self.conf / tz.FLAG).touch()
        self.zone.phone_post({"tz": "Europe/Berlin"})
        self.zone.phone_post({"tz": "Europe/Berlin"})
        self.assertEqual(self.asked, ["Switch the laptop from UTC to Europe/Berlin?"])
        self.assertEqual(self.set, [])
        self.assertTrue(self.moments.action_invoked(7, "switch"))
        self.assertEqual(self.set, ["Europe/Berlin"])

    def test_always_switches_without_asking(self):
        (self.conf / tz.FLAG).touch()
        (self.conf / tz.FLAG_AUTO).touch()
        self.zone.phone_post({"tz": "Europe/Berlin"})
        self.zone.phone_post({"tz": "UTC"})  # already there: nothing
        self.assertEqual((self.asked, self.set), ([], ["Europe/Berlin"]))


if __name__ == "__main__":
    unittest.main()
