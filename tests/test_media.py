"""Pausing media for phone calls: only playing players are paused, and only those are resumed."""
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_media


class FakePlayers(penger_media.MediaPauser):
    """MediaPauser with the D-Bus calls replaced by a dict of player -> status."""

    def __init__(self, conf, players):
        super().__init__(conf, bus=object())
        self.state = dict(players)
        self.commands = []

    def players(self):
        return list(self.state)

    def status(self, name):
        return self.state[name]

    def _command(self, name, method):
        self.commands.append((name, method))
        self.state[name] = {"Pause": "Paused", "Play": "Playing"}[method]


class TestMediaPause(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.conf = Path(self._tmp.name)
        self.media = FakePlayers(self.conf, {"org.mpris.MediaPlayer2.spotify": "Playing",
                                             "org.mpris.MediaPlayer2.vlc": "Paused"})

    def test_pauses_playing_and_resumes_only_those(self):
        self.media.on_call("ringing")
        self.media.on_call("active")
        self.assertEqual(self.media.commands, [("org.mpris.MediaPlayer2.spotify", "Pause")])
        self.media.on_call("ended")
        self.assertEqual(self.media.commands[-1], ("org.mpris.MediaPlayer2.spotify", "Play"))
        self.assertEqual(self.media.state["org.mpris.MediaPlayer2.vlc"], "Paused")

    def test_leaves_a_player_you_changed_during_the_call(self):
        self.media.on_call("ringing")
        self.media.state["org.mpris.MediaPlayer2.spotify"] = "Stopped"
        self.media.on_call("ended")
        self.assertEqual(len(self.media.commands), 1)

    def test_switched_off(self):
        (self.conf / "media-pause-off").touch()
        self.media.on_call("ringing")
        self.media.on_call("ended")
        self.assertEqual(self.media.commands, [])

    def test_a_vanished_player_does_not_stop_the_rest(self):
        self.media.state["org.mpris.MediaPlayer2.gone"] = "Playing"
        real = self.media.status

        def status(name):
            if name.endswith("gone"):
                raise RuntimeError("no such name")
            return real(name)
        self.media.status = status
        self.media.on_call("ringing")
        self.assertIn(("org.mpris.MediaPlayer2.spotify", "Pause"), self.media.commands)

    def test_lists_only_mpris_names(self):
        from unittest.mock import MagicMock
        from gi.repository import GLib
        bus = MagicMock()
        bus.call_sync.return_value = GLib.Variant("(as)", (["org.mpris.MediaPlayer2.mpv", ":1.4", "org.kde.foo"],))
        self.assertEqual(penger_media.MediaPauser(self.conf, bus=bus).players(), ["org.mpris.MediaPlayer2.mpv"])


if __name__ == "__main__":
    unittest.main()
