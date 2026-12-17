"""Recent calls from the phone: what the laptop accepts and shows, and that it is never stored."""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import penger_recent_calls as rc
from test_photos import FakeRequest


class TestRecentCalls(unittest.TestCase):
    def test_clean(self):
        cleaned = rc.clean_calls({"calls": [
            {"number": "+1 555 0100", "name": "Alice", "type": "missed", "date": 1700000000000, "duration": 0},
            {"number": "$(reboot)", "name": "x", "type": "weird", "date": "nope"},   # dropped: bad date
            {"number": "-1", "name": "", "type": "incoming", "date": 1, "duration": -5},  # hidden number
            "junk"]})
        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0]["number"], "+1 555 0100")
        self.assertEqual(cleaned[1], {"number": "", "name": "", "type": "incoming", "date": 1, "duration": 0})
        self.assertEqual(rc.clean_calls({"calls": [{"type": "other"}] * 80}).__len__(), rc.MAX_CALLS)
        self.assertEqual(rc.clean_calls(None), [])

    def test_fetch_and_errors(self):
        relay = MagicMock()
        relay.ask.return_value = {"ok": True, "data": {"calls": [{"number": "123", "type": "outgoing", "date": 5}]}}
        reply = rc.RecentCalls(relay).fetch()
        self.assertEqual(reply["calls"][0]["type"], "outgoing")
        relay.ask.assert_called_once_with({"op": "calls"}, timeout=20)
        relay.ask.return_value = {"ok": False, "error": "Calls are switched off in the Penger app on the phone."}
        self.assertEqual(rc.RecentCalls(relay).fetch()["error"], "Calls are switched off in the Penger app on the phone.")

    def test_endpoint_is_local_only(self):
        routes = {}
        rc.attach(MagicMock(), routes)
        req = FakeRequest("/v1/calls/recent", b"{}", local=False)
        routes["/v1/calls/recent"](req)
        self.assertEqual(req.replies[0][0], 403)

    def test_cli(self):
        said = []
        rc.calls_cli([], lambda m, failed=False: said.append(m), ask=lambda: {"ok": True, "calls": [
            {"number": "+15550100", "name": "Alice", "type": "missed", "date": 0, "duration": 0},
            {"number": "", "name": "", "type": "incoming", "date": 0, "duration": 3}]})
        self.assertIn("Alice  +15550100", said[0])
        self.assertIn("Hidden number", said[0])


class TestRecentCallsGroup(unittest.TestCase):
    def test_rows(self):
        try:
            import gi
            gi.require_version("Gtk", "4.0")
            gi.require_version("Adw", "1")
            from gi.repository import Adw
            Adw.init()
        except (ImportError, ValueError) as e:
            self.skipTest(f"no GTK: {e}")
        from penger_ui import recent_calls
        window = MagicMock()
        group = recent_calls.RecentCallsGroup(window)
        with patch.object(recent_calls.client, "run_async") as run:
            group.load()
            run.assert_called_once()
        group._show({"ok": True, "calls": [
            {"number": "+15550100", "name": "Alice <b>", "type": "missed", "date": 1700000000000, "duration": 0},
            {"number": "", "name": "", "type": "incoming", "date": 0, "duration": 75}]})
        self.assertEqual(len(group._rows), 2)
        self.assertFalse(group._note.get_visible())
        group.forget()
        self.assertEqual(group._rows, [])
        group._show({"ok": False, "error": "The phone isn't connected."})
        self.assertTrue(group._note.get_visible())


if __name__ == "__main__":
    unittest.main()
