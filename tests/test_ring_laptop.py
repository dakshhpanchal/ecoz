"""Find my laptop: rings until stopped or timed out, restores the volume, and obeys its notification."""
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_ring


class FakeVolume:
    def __init__(self):
        self.calls = []

    def boost(self):
        self.calls.append("boost")

    def restore(self):
        self.calls.append("restore")


def wait_until(check, seconds=3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


class TestLaptopRing(unittest.TestCase):
    def setUp(self):
        self.notes = MagicMock()
        self.notes._call.return_value.unpack.return_value = (41,)
        self.volume = FakeVolume()

    def ring(self, seconds=5):
        return penger_ring.LaptopRing(self.notes, seconds=seconds, volume=self.volume)

    def test_rings_until_stopped_from_the_notification(self):
        ring = self.ring()
        with patch.object(penger_ring, "player_command", return_value=["sleep", "5"]):
            self.assertTrue(ring.start())
            self.assertFalse(ring.start())  # already ringing
            # the id is stored only after Notify returns, a moment after _call is first called
            self.assertTrue(wait_until(lambda: ring.action_invoked(41, "stop")))
            self.assertTrue(wait_until(lambda: not ring.ringing()))
        self.assertEqual(self.volume.calls, ["boost", "restore"])
        self.assertEqual(self.notes._call.call_args_list[-1].args[0], "CloseNotification")

    def test_stops_by_itself(self):
        ring = self.ring(seconds=0.3)
        with patch.object(penger_ring, "player_command", return_value=["sleep", "5"]):
            ring.start()
            self.assertTrue(wait_until(lambda: not ring.ringing(), seconds=3))

    def test_phone_can_stop_it_and_bad_actions_are_refused(self):
        ring = self.ring()
        with patch.object(penger_ring, "player_command", return_value=["sleep", "5"]):
            self.assertEqual(ring.request({"action": "start"}), {"ringing": True})
            ring.request({"action": "stop"})
            self.assertTrue(wait_until(lambda: not ring.ringing()))
        with self.assertRaises(ValueError):
            ring.request({"action": "rm -rf /"})

    def test_others_notifications_are_not_ours(self):
        self.assertFalse(self.ring().action_invoked(99, "stop"))

    def test_without_a_player_it_still_shows_and_ends(self):
        ring = self.ring(seconds=0.2)
        with patch.object(penger_ring, "player_command", return_value=None):
            ring.start()
            self.assertTrue(wait_until(lambda: not ring.ringing()))
        self.assertTrue(self.notes._call.called)


class TestVolume(unittest.TestCase):
    def test_wpctl_boost_and_restore(self):
        runs = []

        def run(args):
            runs.append(args)
            out = MagicMock(returncode=0, stdout="Volume: 0.35 [MUTED]\n")
            return out
        with patch.object(penger_ring, "_run", side_effect=run), \
                patch.object(penger_ring.shutil, "which", return_value="/usr/bin/wpctl"):
            volume = penger_ring.Volume()
            volume.boost()
            volume.restore()
        self.assertIn(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1.0"], runs)
        self.assertIn(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.35"], runs)
        self.assertEqual(runs[-1], ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"])


if __name__ == "__main__":
    unittest.main()
