"""The browser extension: what the service sends for it, the native host's framing, and the installer."""
import base64
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "daemon"))

import penger_browser


def load_host():
    path = REPO / "integrations" / "browser" / "penger-browser-host"
    loader = importlib.machinery.SourceFileLoader("penger_browser_host", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def frame(obj):
    data = json.dumps(obj).encode()
    return struct.pack("=I", len(data)) + data


class TestBrowser(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.browser = penger_browser.Browser(lambda e: self.events.append(e) or "delivered", clock=lambda: 1000)

    def test_one_tab_is_a_link(self):
        code, reply = self.browser.answer({"op": "tab", "url": "https://example.org/a", "title": "A"})
        self.assertEqual((code, reply["status"]), (200, "delivered"))
        self.assertEqual(self.events, [{"type": "url", "value": "https://example.org/a"}])

    def test_only_web_pages(self):
        for url in ("file:///etc/passwd", "javascript:alert(1)", "about:config", "https://", "https://a/\nb"):
            code, _ = self.browser.answer({"op": "tab", "url": url})
            self.assertEqual(code, 400, url)
        self.assertEqual(self.events, [])

    def test_all_tabs_go_as_one_event_without_internal_pages(self):
        tabs = [{"url": "https://a.example/", "title": "  A\n page "}, {"url": "about:blank", "title": "x"},
                {"url": "http://b.example/x", "title": ""}]
        code, reply = self.browser.answer({"op": "tabs", "tabs": tabs})
        self.assertEqual((code, reply["count"]), (200, 2))
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0]["type"], "tabs")
        sent = json.loads(self.events[0]["value"])["tabs"]
        self.assertEqual(sent, [{"url": "https://a.example/", "title": "A page"},
                                {"url": "http://b.example/x", "title": "b.example"}])

    def test_tabs_are_capped(self):
        tabs = [{"url": f"https://e.example/{i}", "title": str(i)} for i in range(200)]
        self.browser.answer({"op": "tabs", "tabs": tabs})
        self.assertEqual(len(json.loads(self.events[0]["value"])["tabs"]), penger_browser.MAX_TABS)

    def test_a_single_web_tab_is_a_plain_link(self):
        self.browser.answer({"op": "tabs", "tabs": [{"url": "https://a.example/", "title": "A"}]})
        self.assertEqual(self.events, [{"type": "url", "value": "https://a.example/"}])

    def test_selection_is_text_unless_it_is_a_link(self):
        self.browser.answer({"op": "text", "text": "hello there"})
        self.browser.answer({"op": "text", "text": " https://example.org/x "})
        self.assertEqual(self.events, [{"type": "text", "value": "hello there"},
                                       {"type": "url", "value": "https://example.org/x"}])
        self.assertEqual(self.browser.answer({"op": "text", "text": "   "})[0], 400)

    def test_recent_links_newest_first_without_repeats(self):
        for url in ("https://one.example/", "ftp://no.example/", "https://two.example/", "https://one.example/"):
            self.browser.phone_link(url)
        _, reply = self.browser.answer({"op": "recent"})
        self.assertEqual([l["url"] for l in reply["links"]], ["https://one.example/", "https://two.example/"])
        for i in range(40):
            self.browser.phone_link(f"https://n.example/{i}")
        self.assertEqual(len(self.browser.recent()), penger_browser.RECENT)

    def test_unknown_op(self):
        self.assertEqual(self.browser.answer({"op": "rm -rf"})[0], 400)


class TestNativeHost(unittest.TestCase):
    def setUp(self):
        self.host = load_host()

    def test_framing_round_trip(self):
        out = io.BytesIO()
        self.host.write_message(out, {"a": "ü"})
        self.assertEqual(self.host.read_message(io.BytesIO(out.getvalue())), {"a": "ü"})
        self.assertIsNone(self.host.read_message(io.BytesIO(b"")))

    def test_only_known_ops_reach_the_service(self):
        calls = []
        call = lambda msg: calls.append(msg) or {"ok": True}
        self.assertFalse(self.host.answer({"op": "listen-anything"}, call)["ok"])
        self.assertFalse(self.host.answer(["tab"], call)["ok"])
        self.assertTrue(self.host.answer({"op": "recent"}, call)["ok"])
        self.assertEqual(calls, [{"op": "recent"}])

    def test_main_answers_each_message_then_exits_on_eof(self):
        stdin = io.BytesIO(frame({"op": "nope"}) + frame({"op": "nope"}))
        stdout = io.BytesIO()
        self.assertEqual(self.host.main(stdin, stdout), 0)
        replies = io.BytesIO(stdout.getvalue())
        self.assertFalse(self.host.read_message(replies)["ok"])
        self.assertFalse(self.host.read_message(replies)["ok"])

    def test_not_set_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            reply = self.host.call_service({"op": "recent"}, conf=Path(tmp))
        self.assertFalse(reply["ok"])
        self.assertIn("penger pair", reply["error"])


class TestExtension(unittest.TestCase):
    def test_key_gives_the_id_the_installer_allows(self):
        manifest = json.loads((REPO / "integrations" / "browser" / "extension" / "manifest.json").read_text())
        digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
        extension_id = "".join(chr(ord("a") + int(c, 16)) for c in digest)
        self.assertIn(f'EXTENSION_ID="{extension_id}"', (REPO / "install.sh").read_text())
        self.assertNotIn("host_permissions", manifest)  # the extension has no network access of its own
        self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], "penger@penger.app")

    def test_installer_registers_host_for_present_browsers(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".mozilla").mkdir()
            (home / ".config" / "chromium").mkdir(parents=True)
            env = {**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share"),
                   "XDG_CONFIG_HOME": str(home / ".config")}
            res = subprocess.run([str(REPO / "install.sh"), "--no-start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            firefox = json.loads((home / ".mozilla" / "native-messaging-hosts" / "app.penger.browser.json").read_text())
            chromium = json.loads((home / ".config" / "chromium" / "NativeMessagingHosts"
                                   / "app.penger.browser.json").read_text())
            self.assertEqual(firefox["allowed_extensions"], ["penger@penger.app"])
            self.assertTrue(chromium["allowed_origins"][0].startswith("chrome-extension://"))
            self.assertTrue(os.access(firefox["path"], os.X_OK))
            self.assertFalse((home / ".config" / "google-chrome").exists())  # absent browsers are left alone


if __name__ == "__main__":
    unittest.main()
