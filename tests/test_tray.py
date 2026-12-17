"""The tray menu: live status, quick actions, app shortcuts and settings toggles."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_tray


class TrayCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self._tmp.name)
        patcher = patch.object(penger_tray, "CONF", self.conf)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        self.tray = penger_tray.PengerTray(bus=None)

    def labels(self):
        return [item["label"] for item in self.tray.items() if item["kind"] != "separator"]

    def item(self, label):
        return next(i for i in self.tray.items() if i["label"] == label)


class TestTrayMenu(TrayCase):
    def test_status_line_follows_the_service(self):
        self.tray.set_status(None)
        self.assertEqual(self.labels()[0], "Penger service isn't running")
        self.tray.set_status({"paired": True, "phone_connected": True, "phone_address": "10.0.0.7"})
        self.assertEqual(self.labels()[0], "Phone connected (10.0.0.7)")
        self.tray.set_status({"paired": True, "phone_connected": False, "phone_address": None})
        self.assertEqual(self.labels()[0], "Phone not connected")
        self.tray.set_status({"paired": False, "phone_connected": False, "phone_address": None})
        self.assertEqual(self.labels()[0], "No phone paired")

    def test_quick_actions_and_shortcuts_are_there(self):
        for label in ("Open Penger", "Send Clipboard to Phone", "Get Phone's Clipboard", "Ring My Phone",
                      "Texts", "Notifications", "Notes", "Files", "Calls", "Pair a Phone…", "Settings…",
                      "Hide Tray Icon"):
            self.assertIn(label, self.labels())

    def test_phone_actions_are_disabled_while_disconnected(self):
        self.tray.set_status({"paired": True, "phone_connected": False, "phone_address": None})
        self.assertFalse(self.item("Ring My Phone")["enabled"])
        self.tray.set_status({"paired": True, "phone_connected": True, "phone_address": "10.0.0.7"})
        self.assertTrue(self.item("Ring My Phone")["enabled"])

    def test_data_used_on_the_phones_hotspot(self):
        self.tray.set_status({"paired": True, "phone_connected": True, "network": {"tethered": False}})
        self.assertNotIn(3, [i["id"] for i in self.tray.items()])
        self.tray.set_status({"paired": True, "phone_connected": True,
                              "network": {"tethered": True, "data_used": 12_340_000}})
        self.assertEqual(self.labels()[1], "On the phone's hotspot: 12.3 MB used")

    def test_hide_keeps_the_id_the_app_uses(self):
        self.assertEqual(self.item("Hide Tray Icon")["id"], penger_tray.QUIT_ID)


class TestTrayDBus(TrayCase):
    def call(self, method, signature, args):
        from gi.repository import GLib
        replies = []

        class Invocation:
            def return_value(self, value):
                replies.append(value)

        self.tray._menu_method_call(None, None, None, None, method, GLib.Variant(signature, args), Invocation())
        return replies[0]

    def test_every_menu_method_answers(self):
        layout = self.call("GetLayout", "(iias)", (0, -1, [])).unpack()
        revision, (root_id, _props, children) = layout
        self.assertEqual(root_id, 0)
        labels = [c[1].get("label") for c in children]
        self.assertIn("Send Clipboard to Phone", labels)
        toggles = [c for c in children if c[1].get("toggle-type") == "checkmark"]
        self.assertEqual(len(toggles), 3)
        self.assertEqual(len(self.call("GetGroupProperties", "(aias)", ([4, 6], [])).unpack()[0]), 2)
        self.assertEqual(self.call("GetProperty", "(is)", (4, "label")).unpack()[0], "Send Clipboard to Phone")
        self.assertIn(self.call("AboutToShow", "(i)", (0,)).unpack()[0], (True, False))


class TestTrayToggles(TrayCase):
    def test_toggles_read_and_write_the_same_flags_as_the_app(self):
        sync = self.item("Share What I Copy")
        self.assertTrue(sync["checked"])  # no "clipboard-sync-off" file: on
        self.tray.activate(sync["id"])
        self.assertTrue((self.conf / "clipboard-sync-off").exists())
        self.assertFalse(self.item("Share What I Copy")["checked"])

        lock = self.item("Lock When Phone Walks Away")
        self.assertFalse(lock["checked"])  # no "autolock-on" file: off
        self.tray.activate(lock["id"])
        self.assertTrue((self.conf / "autolock-on").exists())

    def test_ring_becomes_stop_ringing(self):
        self.tray.set_status({"paired": True, "phone_connected": True, "phone_address": "10.0.0.7"})
        with patch("subprocess.Popen") as popen:
            self.tray.activate(self.item("Ring My Phone")["id"])
            self.assertEqual(popen.call_args[0][0][1:], ["ring"])
            self.assertIn("Stop Ringing", self.labels())
            self.tray.activate(self.item("Stop Ringing")["id"])
            self.assertEqual(popen.call_args[0][0][1:], ["ring", "stop"])
        self.assertIn("Ring My Phone", self.labels())

    def test_layout_changes_bump_the_revision(self):
        before = self.tray.revision
        self.tray.set_status({"paired": True, "phone_connected": True, "phone_address": "10.0.0.7"})
        self.assertGreater(self.tray.revision, before)
        same = self.tray.revision
        self.tray.set_status({"paired": True, "phone_connected": True, "phone_address": "10.0.0.7"})
        self.assertEqual(self.tray.revision, same)


if __name__ == "__main__":
    unittest.main()
