"""Media remote: the laptop's players as the phone sees them, and the phone's player on the laptop."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_remote


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestLaptopPlayers(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conf = Path(self._tmp.name)
        self.sent = []
        self.clock = Clock()
        self.art_calls = []

        def art(url):
            self.art_calls.append(url)
            return "QUJD"

        self.players = penger_remote.LaptopPlayers(self.conf, self.sent.append, art=art, clock=self.clock)
        self.players.added(":1.5", "org.mpris.MediaPlayer2.spotify")

    def last(self):
        return json.loads(self.sent[-1]["value"])

    def play(self, title="Song", art="file:///tmp/a.jpg"):
        self.players.properties(":1.5", {"PlaybackStatus": "Playing", "Metadata": {
            "xesam:title": title, "xesam:artist": ["Band"], "mpris:length": 200_000_000,
            "mpris:artUrl": art, "mpris:trackid": "/t/1"}, "CanSeek": True})

    def test_sends_now_playing_with_art_once(self):
        self.play()
        state = self.last()
        self.assertEqual((state["status"], state["title"], state["artist"], state["app"]),
                         ("Playing", "Song", "Band", "Spotify"))
        self.assertTrue(state["can_seek"])
        self.assertEqual(state["art"], "QUJD")
        self.clock.now += 30
        self.players.properties(":1.5", {"PlaybackStatus": "Paused"})
        state = self.last()
        self.assertEqual(state["status"], "Paused")
        self.assertNotIn("art", state)  # same track: no cover again
        self.assertAlmostEqual(state["position"], 30, delta=0.2)
        self.assertEqual(self.art_calls, ["file:///tmp/a.jpg"])

    def test_nothing_sent_when_nothing_changed(self):
        self.play()
        count = len(self.sent)
        self.players.properties(":1.5", {"PlaybackStatus": "Playing", "CanSeek": True})
        self.assertEqual(len(self.sent), count)

    def test_seek_is_always_sent(self):
        self.play()
        count = len(self.sent)
        self.players.seeked(":1.5", 90_000_000)
        self.assertEqual(len(self.sent), count + 1)
        self.assertEqual(self.last()["position"], 90.0)

    def test_player_closing_says_none(self):
        self.play()
        self.players.gone(":1.5")
        self.assertEqual(self.last(), {"status": "none"})

    def test_switched_off_sends_nothing(self):
        (self.conf / "media-remote-off").touch()
        self.play()
        self.assertEqual(self.sent, [])

    def test_control_calls_the_player(self):
        self.play()
        calls = []
        self.players._call = lambda unique, method, args: calls.append((unique, method, args))
        self.assertEqual(self.players.control({"action": "next"}), {"done": True})
        self.players.control({"action": "seek", "position": 42})
        self.assertEqual(calls, [(":1.5", "Next", None), (":1.5", "SetPosition", ("(ox)", ("/t/1", 42_000_000)))])

    def test_control_refuses_unknown_actions(self):
        self.play()
        for bad in ({"action": "Quit"}, {"action": "seek", "position": -1}, {"action": "seek", "position": "1"}):
            with self.assertRaises(ValueError):
                self.players.control(bad)

    def test_state_on_connect_carries_the_cover(self):
        self.play()
        self.players.control({"action": "state"})
        self.assertEqual(self.last()["art"], "QUJD")
        self.assertEqual(len([e for e in self.sent if "art" in e["value"]]), 2)

    def test_newest_playing_player_wins(self):
        self.play()
        self.clock.now += 5
        self.players.added(":1.9", "org.mpris.MediaPlayer2.vlc")
        self.players.properties(":1.9", {"PlaybackStatus": "Playing", "Metadata": {"xesam:title": "Film"}})
        self.assertEqual(self.last()["title"], "Film")

    def test_nothing_built_without_a_phone(self):
        online = [False]
        players = penger_remote.LaptopPlayers(self.conf, self.sent.append, art=lambda u: self.art_calls.append(u),
                                              clock=self.clock, connected=lambda: online[0])
        players.added(":1.5", "org.mpris.MediaPlayer2.spotify")
        players.properties(":1.5", {"PlaybackStatus": "Playing", "Metadata": {"xesam:title": "Song",
                                                                              "mpris:artUrl": "file:///tmp/a.jpg"}})
        self.assertEqual((self.sent, self.art_calls), ([], []))  # no event, no cover decoded
        online[0] = True
        players.control({"action": "state"})  # what the phone asks when it connects
        self.assertEqual(self.last()["title"], "Song")

    def test_thumbnail_is_made_outside_the_service(self):
        import base64
        try:
            import gi
            gi.require_version("GdkPixbuf", "2.0")
            from gi.repository import GdkPixbuf
        except (ImportError, ValueError):
            self.skipTest("no GdkPixbuf")
        cover = self.conf / "cover.png"
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 400, 400).savev(str(cover), "png", [], [])
        data = base64.b64decode(penger_remote.thumbnail(cover.as_uri()))
        self.assertEqual(data[:2], b"\xff\xd8")  # a JPEG

    def test_local_art_only(self):
        self.assertIsNone(penger_remote.thumbnail("https://example.com/cover.jpg"))
        self.assertIsNone(penger_remote.thumbnail("file:///nonexistent/cover.jpg"))


class TestPhonePlayer(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conf = Path(self._tmp.name)
        self.sent = []
        self.clock = Clock()
        self.player = penger_remote.PhonePlayer(self.conf, self.sent.append, lambda b64: "/cache/x.jpg",
                                                clock=self.clock)

    def test_report_is_checked(self):
        for bad in ({"status": "Dancing"}, {"status": "Playing", "length": -1},
                    {"status": "Playing", "position": True}):
            with self.assertRaises(ValueError):
                self.player.report(bad)

    def test_position_moves_while_playing(self):
        self.player.report({"status": "Playing", "title": "Song", "length": 100, "position": 10, "track": "a"})
        self.clock.now += 5
        self.assertEqual(self.player.position_us(), 15_000_000)
        self.player.report({"status": "Paused", "title": "Song", "length": 100, "position": 15, "track": "a"})
        self.clock.now += 50
        self.assertEqual(self.player.position_us(), 15_000_000)

    def test_none_and_disconnect_clear_it(self):
        self.player.report({"status": "Playing", "title": "Song", "track": "a"})
        self.player.report({"status": "none"})
        self.assertIsNone(self.player.state)
        self.player.report({"status": "Playing", "title": "Song", "track": "a"})
        self.player.phone_gone()
        self.assertIsNone(self.player.state)

    def test_desktop_buttons_go_to_the_phone(self):
        self.player.report({"status": "Playing", "title": "Song", "length": 100, "position": 10, "track": "a"})

        class Invocation:
            def return_value(self, _v):
                pass

        class Params:
            def __init__(self, v):
                self.v = v

            def unpack(self):
                return self.v

        self.player._method_call(None, None, None, penger_remote.PLAYER_IFACE, "PlayPause", None, Invocation())
        self.player._method_call(None, None, None, penger_remote.PLAYER_IFACE, "Seek", Params((5_000_000,)),
                                 Invocation())
        cmds = [json.loads(e["value"]) for e in self.sent]
        self.assertEqual(cmds, [{"action": "play_pause"}, {"action": "seek", "position": 15.0}])
        self.assertTrue(all(e["type"] == "media-cmd" for e in self.sent))

    def test_switched_off_shows_nothing(self):
        (self.conf / "media-remote-off").touch()
        self.player.report({"status": "Playing", "title": "Song", "track": "a"})
        self.assertIsNone(self.player.state)


if __name__ == "__main__":
    unittest.main()
