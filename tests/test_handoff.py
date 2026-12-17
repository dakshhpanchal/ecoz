"""Walk-away handoff: off by default, only on a Bluetooth leave, the right item, and the helper's socket."""
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "daemon"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import penger_handoff
from test_browser import load_host


def player(name="org.mpris.MediaPlayer2.mpv", status="Playing", url="", title="", position=0):
    return {"name": name, "status": status, "url": url, "title": title, "position": position}


class TestLinks(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(penger_handoff.clock(754), "12:34")
        self.assertEqual(penger_handoff.clock(3754), "1:02:34")

    def test_youtube_deep_link_replaces_t(self):
        self.assertEqual(penger_handoff.deep_link("https://www.youtube.com/watch?v=abc&t=3s", 754.9),
                         "https://www.youtube.com/watch?v=abc&t=754s")
        self.assertEqual(penger_handoff.deep_link("https://youtu.be/abc", 60), "https://youtu.be/abc?t=60s")
        self.assertEqual(penger_handoff.deep_link("https://example.org/v", 60), "https://example.org/v")
        self.assertEqual(penger_handoff.deep_link("https://youtu.be/abc", 2), "https://youtu.be/abc")


class TestChoose(unittest.TestCase):
    def test_playing_media_with_an_address_wins(self):
        item = penger_handoff.choose(
            [{"url": "https://news.example/", "title": "News", "focused": True, "lastAccessed": 5}],
            [player(url="https://www.youtube.com/watch?v=x", title="Talk", position=754)])
        self.assertEqual(item, {"url": "https://www.youtube.com/watch?v=x&t=754s", "title": "Talk at 12:34"})

    def test_local_files_are_never_offered(self):
        self.assertIsNone(penger_handoff.choose([], [player(url="file:///home/me/film.mkv", title="Film")]))

    def test_focused_tab(self):
        tabs = [{"url": "https://a.example/", "title": "A", "focused": False, "lastAccessed": 99},
                {"url": "https://b.example/", "title": "B", "focused": True, "lastAccessed": 1}]
        self.assertEqual(penger_handoff.choose(tabs, []), {"url": "https://b.example/", "title": "B"})

    def test_youtube_tab_gets_the_browser_players_position(self):
        tabs = [{"url": "https://www.youtube.com/watch?v=k", "title": "Great talk - YouTube", "focused": True,
                 "lastAccessed": 1}]
        playing = [player(name="org.mpris.MediaPlayer2.firefox.instance_1_23", title="Great talk", position=61)]
        self.assertEqual(penger_handoff.choose(tabs, playing),
                         {"url": "https://www.youtube.com/watch?v=k&t=61s", "title": "Great talk at 1:01"})

    def test_paused_media_only_without_a_tab(self):
        paused = [player(status="Paused", url="https://v.example/x", title="Clip", position=10)]
        tab = [{"url": "https://a.example/", "title": "A", "focused": True, "lastAccessed": 1}]
        self.assertEqual(penger_handoff.choose(tab, paused)["url"], "https://a.example/")
        self.assertEqual(penger_handoff.choose([], paused), {"url": "https://v.example/x", "title": "Clip at 0:10"})


class TestPlayers(unittest.TestCase):
    def test_reads_url_title_and_position_and_skips_the_phone(self):
        def call(name, path, iface, method, args=None, reply=None):
            if method == "ListNames":
                return (["org.mpris.MediaPlayer2.mpv", "org.mpris.MediaPlayer2.penger_phone", "org.kde.foo",
                         "org.mpris.MediaPlayer2.gone"],)
            if name.endswith("gone"):
                raise RuntimeError("no reply")
            self.assertEqual(name, "org.mpris.MediaPlayer2.mpv")
            return ({"PlaybackStatus": "Playing", "Position": 754_000_000,
                     "Metadata": {"xesam:url": "https://youtu.be/q", "xesam:title": "Q"}},)

        self.assertEqual(penger_handoff.players(call),
                         [player(url="https://youtu.be/q", title="Q", position=754.0)])


class TestHandoff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.events = []
        self.idle = 3
        self.handoff = penger_handoff.Handoff(
            self.conf, lambda e: self.events.append(e) or "delivered", idle_seconds=lambda: self.idle,
            log=lambda _m: None, find=lambda: {"url": "https://a.example/", "title": "A"},
            background=lambda fn: fn())

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default(self):
        self.handoff.on_event("phone-leave", {"source": "bluetooth"})
        self.assertEqual(self.events, [])

    def test_bluetooth_leave_sends_one_item(self):
        (self.conf / "handoff-on").touch()
        self.handoff.on_event("phone-arrive", {"source": "bluetooth"})
        self.handoff.on_event("phone-leave", {"source": "connection"})  # phone gone from the network: too late
        self.handoff.on_event("phone-leave", {"source": "bluetooth"})
        self.assertEqual(self.events, [{"type": "continue", "value": json.dumps({"url": "https://a.example/",
                                                                                 "title": "A"})}])

    def test_not_when_you_werent_using_the_laptop(self):
        (self.conf / "handoff-on").touch()
        self.idle = 3600
        self.handoff.on_event("phone-leave", {"source": "bluetooth"})
        self.assertEqual(self.events, [])


class TestBrowserSocket(unittest.TestCase):
    """The real helper in listen mode, with a fake browser on the other end of its pipes."""

    def test_service_asks_helper_answers_with_the_tab(self):
        host = load_host()
        with tempfile.TemporaryDirectory() as tmp:
            conf, runtime = Path(tmp) / "conf", Path(tmp) / "run"
            conf.mkdir()
            (conf / "handoff-on").touch()
            to_host_r, to_host_w = os.pipe()
            from_host_r, from_host_w = os.pipe()
            stdin, stdout = os.fdopen(to_host_r, "rb", buffering=0), os.fdopen(from_host_w, "wb")
            browser_in, browser_out = os.fdopen(from_host_r, "rb", buffering=0), os.fdopen(to_host_w, "wb")
            result = {}
            thread = threading.Thread(target=lambda: result.setdefault("code", host.main(stdin, stdout, conf, runtime)))
            thread.start()
            host.write_message(browser_out, {"op": "listen"})
            self.assertEqual(host.read_message(browser_in), {"listening": True})
            folder = runtime / "penger"
            self.assertEqual(oct(folder.stat().st_mode & 0o777), "0o700")

            def browser():
                ask = host.read_message(browser_in)
                host.write_message(browser_out, {"id": ask["id"], "url": "https://a.example/p", "title": "Page",
                                                 "focused": True, "lastAccessed": 7})

            answering = threading.Thread(target=browser)
            answering.start()
            tabs = penger_handoff.ask_browsers(folder)
            answering.join(5)
            self.assertEqual(tabs, [{"url": "https://a.example/p", "title": "Page", "focused": True,
                                     "lastAccessed": 7}])
            browser_out.close()  # the browser quits
            thread.join(5)
            for f in (stdin, stdout, browser_in):
                f.close()
            self.assertEqual(result.get("code"), 0)
            self.assertEqual(list(folder.glob("browser-*.sock")), [])

    def test_helper_does_not_listen_when_off(self):
        host = load_host()
        with tempfile.TemporaryDirectory() as tmp:
            import io
            data = json.dumps({"op": "listen"}).encode()
            out = io.BytesIO()
            code = host.main(io.BytesIO(struct.pack("=I", len(data)) + data), out, Path(tmp), Path(tmp))
            self.assertEqual(code, 0)
            self.assertEqual(host.read_message(io.BytesIO(out.getvalue())), {"listening": False})
            self.assertFalse((Path(tmp) / "penger").exists())

    def test_stale_socket_is_removed(self):
        import socket
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "browser-1.sock"
            s = socket.socket(socket.AF_UNIX)
            s.bind(str(path))
            s.close()  # bound but nobody listening: connection refused
            self.assertEqual(penger_handoff.ask_browsers(Path(tmp), timeout=1), [])
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
