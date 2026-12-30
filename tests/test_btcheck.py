"""A notification when Bluetooth is off while proximity is on (daemon/ecoz_btcheck.py)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import ecoz_btcheck  # noqa: E402


def radio(root, name, kind, soft="0", hard="0"):
    d = root / name
    d.mkdir()
    (d / "type").write_text(kind + "\n")
    (d / "soft").write_text(soft + "\n")
    (d / "hard").write_text(hard + "\n")


class BlockedTest(unittest.TestCase):
    def test_reads_rfkill(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            self.assertIsNone(ecoz_btcheck.bluetooth_blocked(root))
            radio(root, "rfkill0", "wlan", soft="1")
            self.assertIsNone(ecoz_btcheck.bluetooth_blocked(root))  # no Bluetooth radio at all
            radio(root, "rfkill1", "bluetooth", soft="1")
            self.assertTrue(ecoz_btcheck.bluetooth_blocked(root))
            (root / "rfkill1" / "soft").write_text("0\n")
            self.assertFalse(ecoz_btcheck.bluetooth_blocked(root))
            (root / "rfkill1" / "hard").write_text("1\n")
            self.assertTrue(ecoz_btcheck.bluetooth_blocked(root))

    def test_missing_directory(self):
        self.assertIsNone(ecoz_btcheck.bluetooth_blocked(Path("/nonexistent/rfkill")))


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.now, self.off, self.told = 0.0, True, []
        self.check = ecoz_btcheck.BluetoothCheck(lambda *a: self.told.append(a), lambda: self.off,
                                                 clock=lambda: self.now)

    def run_for(self, seconds, wanted=True):
        for _ in range(int(seconds // 5)):
            self.check.tick(wanted)
            self.now += 5

    def test_tells_once_after_the_grace(self):
        self.run_for(25)
        self.assertEqual(self.told, [])
        self.run_for(300)
        self.assertEqual(len(self.told), 1)
        self.assertEqual(self.told[0][0], "Bluetooth is off")

    def test_quick_toggle_is_not_news(self):
        self.run_for(20)
        self.off = False
        self.run_for(5)
        self.off = True
        self.run_for(20)
        self.assertEqual(self.told, [])

    def test_tells_again_after_being_back_on(self):
        self.run_for(40)
        self.off = False
        self.run_for(10)
        self.off = True
        self.run_for(40)
        self.assertEqual(len(self.told), 2)

    def test_silent_while_proximity_is_off(self):
        self.run_for(300, wanted=False)
        self.assertEqual(self.told, [])

    def test_no_radio_is_not_off(self):
        self.off = None
        self.run_for(300)
        self.assertEqual(self.told, [])


if __name__ == "__main__":
    unittest.main()
