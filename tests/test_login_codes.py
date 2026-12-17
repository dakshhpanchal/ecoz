"""Login codes from the phone: shown with a Copy button or copied straight away, cleared later, never logged."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))

import penger_codes
from desktop import rich_clipboard, wayland_clipboard
from desktop.base import DesktopEnvironment
from desktop.kde import KdeDesktop


class FakeTimer:
    made = []

    def __init__(self, seconds, action):
        self.seconds, self.action, self.started = seconds, action, False
        FakeTimer.made.append(self)

    def start(self):
        self.started = True


def message(code, app="Bank"):
    return json.dumps({"code": code, "app": app})


class TestParse(unittest.TestCase):
    def test_accepts_digit_and_mixed_codes(self):
        self.assertEqual(penger_codes.parse(message("123456")), ("123456", "Bank"))
        self.assertEqual(penger_codes.parse(message("AB12CD")), ("AB12CD", "Bank"))

    def test_refuses_anything_else(self):
        for bad in ("12", "12345678901", "ABCDEF", "12 34", "12;rm", "", "12\n34"):
            self.assertIsNone(penger_codes.parse(message(bad)), bad)
        self.assertIsNone(penger_codes.parse("not json"))
        self.assertIsNone(penger_codes.parse(json.dumps(["123456"])))

    def test_missing_app_name(self):
        self.assertEqual(penger_codes.parse(json.dumps({"code": "4821"})), ("4821", "your phone"))


class TestLoginCodes(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.call = MagicMock()
        self.call.return_value.unpack.return_value = (77,)
        self.desktop = MagicMock()
        self.clear = MagicMock()
        self.desktop.set_clipboard_secret.return_value = self.clear
        self.remembered = []
        FakeTimer.made = []
        self.codes = penger_codes.LoginCodes(self.conf, self.call, self.desktop, self.remembered.append,
                                             timer=FakeTimer)

    def shown(self):
        args = self.call.call_args[0][1]
        return {"summary": args[3], "body": args[4], "buttons": args[5], "hints": args[6]}

    def test_default_asks_with_a_copy_button(self):
        self.assertTrue(self.codes.receive(message("482193")))
        self.desktop.set_clipboard_secret.assert_not_called()
        shown = self.shown()
        self.assertEqual(shown["buttons"], ["copy", "Copy code"])
        self.assertIn("482193", shown["body"])
        self.assertTrue(shown["hints"]["transient"].unpack())  # kept out of notification history

    def test_copy_button_copies_as_secret_and_clears_after_a_minute(self):
        self.codes.receive(message("482193"))
        self.assertTrue(self.codes.action_invoked(77, "copy"))
        self.desktop.set_clipboard_secret.assert_called_once_with("482193")
        self.assertEqual(self.remembered, ["482193"])  # the clipboard sync won't echo it to the phone
        timer = FakeTimer.made[-1]
        self.assertEqual((timer.seconds, timer.started), (60, True))
        timer.action()
        self.clear.assert_called_once()

    def test_button_works_once_and_only_on_our_notifications(self):
        self.codes.receive(message("482193"))
        self.assertFalse(self.codes.action_invoked(5, "copy"))
        self.assertTrue(self.codes.action_invoked(77, "copy"))
        self.assertFalse(self.codes.action_invoked(77, "copy"))

    def test_autocopy_copies_without_asking(self):
        (self.conf / penger_codes.AUTOCOPY_FLAG).touch()
        self.codes.receive(message("482193"))
        self.desktop.set_clipboard_secret.assert_called_once_with("482193")
        self.assertEqual(self.shown()["buttons"], [])

    def test_autocopy_falls_back_to_asking_when_the_clipboard_fails(self):
        (self.conf / penger_codes.AUTOCOPY_FLAG).touch()
        self.desktop.set_clipboard_secret.return_value = None
        self.codes.receive(message("482193"))
        self.assertEqual(self.shown()["buttons"], ["copy", "Copy code"])

    def test_bad_message_is_refused(self):
        self.assertFalse(self.codes.receive(message("hello")))
        self.call.assert_not_called()

    def test_codes_are_never_logged(self):
        self.call.side_effect = RuntimeError("no notification service for 482193")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.codes.receive(message("482193"))
        self.assertNotIn("482193", out.getvalue() + err.getvalue())


class TestSecretClipboard(unittest.TestCase):
    def test_base_falls_back_to_plain_text_and_clears_only_its_own_code(self):
        desktop = DesktopEnvironment()
        clipboard = {"text": "old"}
        desktop.set_clipboard_text = lambda t: clipboard.update(text=t) or True
        desktop.get_clipboard_text = lambda: clipboard["text"]
        clear = desktop.set_clipboard_secret("4821")
        self.assertEqual(clipboard["text"], "4821")
        clear()
        self.assertEqual(clipboard["text"], "")
        clear = desktop.set_clipboard_secret("4821")
        clipboard["text"] = "copied since"
        clear()
        self.assertEqual(clipboard["text"], "copied since")

    def test_kde_wayland_marks_the_code_secret(self):
        kde = KdeDesktop()
        kde._session_type = "wayland"
        offer = MagicMock()
        with patch.object(wayland_clipboard, "Offer", return_value=offer) as made, \
                patch("desktop.kde._session_bus_call") as klipper:
            clear = kde.set_clipboard_secret("4821")
        contents = made.call_args[0][0]
        self.assertEqual(contents["x-kde-passwordManagerHint"], b"secret")
        self.assertEqual(contents["text/plain;charset=utf-8"], b"4821")
        klipper.assert_not_called()  # Klipper's setClipboardContents would put it in the history
        clear()
        offer.withdraw.assert_called_once()

    def test_kde_without_data_control_uses_klipper(self):
        kde = KdeDesktop()
        kde._session_type = "wayland"
        with patch.object(wayland_clipboard, "Offer", side_effect=wayland_clipboard.Unavailable("none")), \
                patch("desktop.kde._session_bus_call") as klipper:
            self.assertIsNotNone(kde.set_clipboard_secret("4821"))
        self.assertEqual(klipper.call_args[0][3], "setClipboardContents")

    def test_no_wayland_socket_is_unavailable(self):
        with self.assertRaises(wayland_clipboard.Unavailable):
            wayland_clipboard.clipboard_types(env={"WAYLAND_DISPLAY": "/nonexistent/wayland-9"})
        self.assertIsNone(rich_clipboard.set_secret("x11"))


if __name__ == "__main__":
    unittest.main()
