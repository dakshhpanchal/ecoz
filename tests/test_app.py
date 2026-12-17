"""The desktop app: its non-UI logic, the CLI routes into it, and (with a display) building every page."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))


class TestSendable(unittest.TestCase):
    def test_files_go_folders_and_missing_are_explained(self):
        from penger_ui.files import sendable
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.txt"
            f.write_text("x")
            folder = Path(tmp) / "pics"
            folder.mkdir()
            files, problems = sendable([str(f), str(folder), str(Path(tmp) / "gone.txt")])
        self.assertEqual(files, [str(f)])
        self.assertEqual(problems, ["pics: folders can't be sent yet", "gone.txt: not a file"])


class TestClient(unittest.TestCase):
    def test_no_identity_means_service_down(self):
        from penger_ui import client
        with tempfile.TemporaryDirectory() as tmp, patch.object(client, "CONF", Path(tmp)):
            with self.assertRaises(client.ServiceDown):
                client.status()

    def test_sms_never_raises(self):
        from penger_ui import client
        with tempfile.TemporaryDirectory() as tmp, patch.object(client, "CONF", Path(tmp)):
            reply = client.sms({"op": "threads"})
        self.assertFalse(reply["ok"])
        self.assertIn("isn't running", reply["error"])


class TestCliOpensTheApp(unittest.TestCase):
    def test_settings_sms_pair_and_app_open_pages(self):
        import penger_daemon as d
        cases = {("settings",): ["settings"], ("sms",): ["texts"], ("app",): [], ("app", "files"): ["files"]}
        for argv, page in cases.items():
            with self.subTest(argv=argv), patch.object(sys, "argv", ["penger", *argv]), \
                    patch("subprocess.Popen") as popen:
                d.main()
            args = popen.call_args[0][0]
            self.assertEqual(Path(args[2]).name, "penger_app.py")
            self.assertEqual(args[3:], page)


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"), "needs a display")
class TestPagesBuild(unittest.TestCase):
    def test_every_page_builds_and_takes_status(self):
        os.environ.setdefault("GSK_RENDERER", "cairo")
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw
        from penger_ui import window as w

        Adw.init()
        # a fixed name collides on the shared session bus with another run still holding it
        app = Adw.Application(application_id=f"app.penger.Test{os.getpid()}")
        app.register(None)
        win = w.PengerWindow(app)
        status = {"paired": True, "phone_connected": True, "phone_address": "10.0.0.7",
                  "call": {"state": "ringing", "number": "+15550100", "name": "Alice"},
                  "transfers": [{"direction": "to-phone", "name": "a&b.pdf", "size": 2048, "state": "done",
                                 "time": 0}]}
        import penger_notes
        notes_dir = tempfile.TemporaryDirectory()
        self.addCleanup(notes_dir.cleanup)
        with patch.object(w.client, "run_async"), patch.object(penger_notes, "NOTES_DIR", Path(notes_dir.name)):
            # no service calls, and no notes folder in your home
            for name in w.PAGES:
                with self.subTest(page=name):
                    page = win.page(name)
                    self.assertIsNotNone(page.widget)
                    page.on_status(status)
                    page.on_status(None)
            win._got_status(status)
            win._got_status(RuntimeError("down"))
        self.assertTrue(win._start.get_visible())
        win.destroy()


if __name__ == "__main__":
    unittest.main()
