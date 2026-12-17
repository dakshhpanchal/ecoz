"""Do Not Disturb sync and the phone's reasons to be quiet, with a fake desktop: no D-Bus, no loops."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_focus
from desktop.kde import KdeDesktop, plasma_dnd_until


class FakeDesktop:
    def __init__(self, dnd=False):
        self.dnd = dnd
        self.writes = []
        self.on_change = None

    def get_dnd(self):
        return self.dnd

    def set_dnd(self, on):
        if on == self.dnd:
            return False
        self.dnd = on
        self.writes.append(on)
        return True

    def watch_dnd(self, on_change):
        self.on_change = on_change
        return object()


class TestFocus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.desktop = FakeDesktop()
        self.sent = []
        self.focus = penger_focus.Focus(self.conf, self.desktop, self.publish)

    def tearDown(self):
        self.tmp.cleanup()

    def publish(self, event, queue_offline=True):
        self.sent.append(json.loads(event["value"])["quiet"])
        return "delivered"

    def test_reasons_are_sent_only_when_they_change(self):
        self.focus.set_reason("desk", True)
        self.focus.set_reason("desk", True)
        self.focus.set_reason("meeting", True)
        self.focus.set_reason("desk", False)
        self.assertEqual(self.sent, [["desk"], ["desk", "meeting"], ["meeting"]])

    def test_resend_on_reconnect(self):
        self.focus.set_reason("desk", True)
        self.focus.resend()
        self.assertEqual(self.sent, [["desk"], ["desk"]])

    def test_laptop_dnd_by_user_quiets_the_phone(self):
        self.focus.start()
        self.desktop.on_change(True)
        self.assertEqual(self.sent[-1], ["dnd"])
        self.desktop.on_change(False)
        self.assertEqual(self.sent[-1], [])

    def test_laptop_dnd_already_on_at_start_counts(self):
        self.desktop.dnd = True
        self.focus.start()
        self.assertEqual(self.sent, [["dnd"]])

    def test_phone_dnd_mirrors_to_laptop_without_echo(self):
        self.focus.start()
        self.focus.phone_dnd_changed(True, now=100)
        self.assertEqual(self.desktop.writes, [True])
        self.focus.laptop_dnd_changed(True, now=100.5)  # the desktop's signal for our own write
        self.assertEqual(self.sent, [])  # never bounced back to the phone
        self.focus.phone_dnd_changed(False, now=200)
        self.assertEqual(self.desktop.writes, [True, False])
        self.focus.laptop_dnd_changed(False, now=200.2)
        self.assertEqual(self.sent, [])

    def test_phone_dnd_off_leaves_users_own_laptop_dnd_alone(self):
        self.desktop.dnd = True  # you switched it on yourself
        self.focus.start()
        self.focus.phone_dnd_changed(True)
        self.focus.phone_dnd_changed(False)
        self.assertEqual(self.desktop.writes, [])
        self.assertTrue(self.desktop.dnd)

    def test_user_taking_over_mirrored_dnd(self):
        self.focus.start()
        self.focus.phone_dnd_changed(True, now=0)
        self.focus.laptop_dnd_changed(True, now=0.1)
        self.focus.laptop_dnd_changed(False, now=50)  # you switched it off on the laptop
        self.assertFalse((self.conf / "dnd-mirrored").exists())
        self.focus.phone_dnd_changed(False, now=60)  # nothing left to undo
        self.assertEqual(self.desktop.writes, [True])

    def test_sync_off_does_nothing(self):
        (self.conf / "dnd-sync-off").touch()
        self.focus.start()
        self.focus.phone_dnd_changed(True)
        self.desktop.on_change(True)
        self.assertEqual(self.desktop.writes, [])
        self.assertEqual(self.sent, [])

    def test_switching_sync_off_releases_mirrored_dnd(self):
        self.focus.start()
        self.focus.phone_dnd_changed(True, now=0)
        (self.conf / "dnd-sync-off").touch()
        self.focus.sync_setting_changed()
        self.assertEqual(self.desktop.writes, [True, False])

    def test_no_dnd_on_this_desktop(self):
        self.desktop.dnd = None
        self.focus.start()
        self.assertIsNone(self.desktop.on_change)
        self.focus.phone_dnd_changed(True)
        self.assertEqual(self.desktop.writes, [])

    def test_parse_phone_report(self):
        self.assertTrue(penger_focus.parse_phone_report(b'{"dnd": true}'))
        for bad in (b'{"dnd": "yes"}', b'[]', b'{}'):
            with self.assertRaises(ValueError):
                penger_focus.parse_phone_report(bad)


class TestKdeDnd(unittest.TestCase):
    def test_plasma_until_formats(self):
        self.assertIsNotNone(plasma_dnd_until("[DoNotDisturb]\nUntil=2026,12,2,22,57,0.474\n"))
        self.assertIsNotNone(plasma_dnd_until("[DoNotDisturb]\nUntil=2026-12-02T22:57:00\n"))
        self.assertIsNone(plasma_dnd_until("[Other]\nUntil=2026,12,2,22,57,0\n"))
        self.assertIsNone(plasma_dnd_until("[DoNotDisturb]\nUntil=garbage\n"))

    @patch("desktop.kde._session_bus_call")
    def test_inhibit_and_release(self, call):
        call.return_value.unpack.return_value = (7,)
        kde = KdeDesktop()
        self.assertTrue(kde.set_dnd(True))
        self.assertFalse(kde.set_dnd(True))  # already holding one
        self.assertTrue(kde.set_dnd(False))
        self.assertEqual(call.call_args.args[3], "UnInhibit")
        self.assertEqual(call.call_args.kwargs["args"], ("(u)", (7,)))

    @patch("desktop.kde._session_bus_call", side_effect=Exception("no server"))
    def test_unknown_when_server_missing(self, _call):
        self.assertIsNone(KdeDesktop().get_dnd())


class TestGnomeDnd(unittest.TestCase):
    def test_show_banners_off_is_dnd(self):
        from desktop.gnome import GnomeDesktop
        settings = MagicMock()
        settings.get_boolean.return_value = False
        with patch("desktop.gnome._notification_settings", return_value=settings):
            gnome = GnomeDesktop()
            self.assertTrue(gnome.get_dnd())
            self.assertTrue(gnome.set_dnd(False))
            settings.set_boolean.assert_called_with("show-banners", True)

    def test_missing_schema(self):
        from desktop.gnome import GnomeDesktop
        with patch("desktop.gnome._notification_settings", return_value=None):
            self.assertIsNone(GnomeDesktop().get_dnd())
            self.assertFalse(GnomeDesktop().set_dnd(True))


if __name__ == "__main__":
    unittest.main()
