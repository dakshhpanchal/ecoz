"""Tests for notification action routing and interactive handlers."""
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_daemon


class TestNotificationActionRouting(unittest.TestCase):
    def setUp(self):
        self.pn = penger_daemon.PhoneNotifications()

    @patch("penger_daemon.HUB.publish")
    def test_action_invoked_regular_button(self, mock_publish):
        # Register a notification with action button
        actions = [{"index": 0, "title": "Archive", "reply": False}]
        with patch.object(self.pn, "_call") as mock_call:
            mock_call.return_value = MagicMock(unpack=lambda: (101,))
            self.pn.show(
                key="msg-1", app="WhatsApp", title="Alice",
                text="Hello", actions=actions
            )

        # Trigger button invocation
        self.pn.action_invoked(101, "a0")
        mock_publish.assert_called_once()
        published = mock_publish.call_args[0][0]
        self.assertEqual(published["type"], "notif-action")
        self.assertIn('"key": "msg-1"', published["value"])
        self.assertIn('"index": 0', published["value"])

    @patch("subprocess.Popen")
    def test_action_invoked_reply_button(self, mock_popen):
        actions = [{"index": 1, "title": "Reply", "reply": True}]
        with patch.object(self.pn, "_call") as mock_call:
            mock_call.return_value = MagicMock(unpack=lambda: (102,))
            self.pn.show(
                key="msg-2", app="Messages", title="Bob",
                text="Are you there?", actions=actions
            )

        # Trigger reply button
        self.pn.action_invoked(102, "a1")
        mock_popen.assert_called_once()
        cmd = mock_popen.call_args[0][0]
        self.assertIn("penger_reply.py", cmd[2])
        self.assertEqual(cmd[3], "msg-2")
        self.assertEqual(cmd[4], "1")

    def test_dismiss_closes_notification(self):
        with patch.object(self.pn, "_call") as mock_call:
            mock_call.return_value = MagicMock(unpack=lambda: (103,))
            self.pn.show(key="msg-3", app="App", title="T", text="B", actions=[])
            self.assertIn("msg-3", self.pn._ids)

            self.pn.dismiss("msg-3")
            self.assertNotIn("msg-3", self.pn._ids)
            mock_call.assert_called_with("CloseNotification", (103,), "(u)", None)


if __name__ == "__main__":
    unittest.main()
