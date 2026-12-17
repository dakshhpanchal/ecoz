"""The list of mirrored phone notifications the desktop app shows. Memory only."""
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_daemon as d


class TestNotificationList(unittest.TestCase):
    def setUp(self):
        self.pn = d.PhoneNotifications()
        self._call = patch.object(self.pn, "_call")
        call = self._call.start()
        call.return_value.unpack.return_value = (41,)
        self.addCleanup(self._call.stop)

    def test_shown_notifications_are_listed_newest_first(self):
        self.pn.show("k1", "WhatsApp", "Alice", "hi", actions=[{"index": 0, "title": "Reply", "reply": True}])
        self.pn.show("k2", "Gmail", "Bob", "lunch?")
        listed = self.pn.listed()
        self.assertEqual([n["key"] for n in listed], ["k2", "k1"])
        self.assertEqual(listed[1]["actions"], [{"index": 0, "title": "Reply", "reply": True}])
        self.assertEqual(listed[1]["app"], "WhatsApp")

    def test_an_update_replaces_and_moves_to_top(self):
        self.pn.show("k1", "WhatsApp", "Alice", "hi")
        self.pn.show("k2", "Gmail", "Bob", "lunch?")
        self.pn.show("k1", "WhatsApp", "Alice", "hi\nare you there?")
        listed = self.pn.listed()
        self.assertEqual([n["key"] for n in listed], ["k1", "k2"])
        self.assertEqual(listed[0]["text"], "hi\nare you there?")

    def test_dismissed_on_the_phone_or_hidden_here_leaves_the_list(self):
        self.pn.show("k1", "WhatsApp", "Alice", "hi")
        version = self.pn.version
        self.pn.dismiss("k1")
        self.assertEqual(self.pn.listed(), [])
        self.assertGreater(self.pn.version, version)

    def test_bounded(self):
        for i in range(d.PhoneNotifications.MAX_LISTED + 5):
            self.pn.show(f"k{i}", "App", "t", "x")
        self.assertEqual(len(self.pn.listed()), d.PhoneNotifications.MAX_LISTED)

    def test_status_carries_the_list_version(self):
        with patch.object(d, "PHONE_NOTIFICATIONS", self.pn):
            before = d.status_snapshot()["notifications_version"]
            self.pn.show("k1", "App", "t", "x")
            self.assertGreater(d.status_snapshot()["notifications_version"], before)


if __name__ == "__main__":
    unittest.main()
