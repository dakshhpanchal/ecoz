"""Lock and unlock with the laptop's real Bluetooth cadence.

Measured on a KDE laptop with the phone beside it: BlueZ passes on one beacon report every ~6 s,
with gaps of up to ~27 s, at -65 to -68 dBm. The phone also changes its Bluetooth address every
30 s, so reports regularly arrive as a brand-new device. Lock and unlock must work with that.
"""
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_lock
import penger_presence as presence
import penger_unlock

TOKEN = "test-token-for-the-beacon"


def beacon():
    return {presence.COMPANY_ID: list(presence.beacon_payload(presence.beacon_key(TOKEN), presence.ROLE_PHONE))}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestPresence(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        patcher = patch.object(presence.time, "monotonic", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.p = presence.Presence(TOKEN)

    def test_a_new_device_address_counts(self):
        # after the phone's address rotates, its first report arrives as a new BlueZ device
        self.p._device_added("/org/bluez/hci0/dev_65_0B_00", {"ManufacturerData": beacon(), "RSSI": -67})
        snap = self.p.snapshot()
        self.assertEqual(snap["rssi"], -67)
        self.assertEqual(snap["seen_seconds_ago"], 0.0)

    def test_sparse_reports_still_read_as_near(self):
        self.p._note("/dev_a", beacon(), -66)
        self.clock.now += 15  # the next report is a while away: normal here
        snap = self.p.snapshot()
        self.assertEqual(snap["state"], "near")
        self.assertEqual(snap["rssi"], -66)

    def test_peak_keeps_the_strongest_recent_reading(self):
        self.p._note("/dev_a", beacon(), -66)
        for _ in range(6):  # a long fade, one report every ~6 s
            self.clock.now += 6
            self.p._note("/dev_a", beacon(), -92)
        snap = self.p.snapshot()
        self.assertEqual(snap["rssi"], -92)       # the median has faded...
        self.assertEqual(snap["peak_rssi"], -66)  # ...but the phone was clearly here 36 s ago
        self.clock.now += presence.PEAK_SECONDS
        self.p._note("/dev_a", beacon(), -92)
        self.assertEqual(self.p.snapshot()["peak_rssi"], -92)

    def test_long_silence_is_away(self):
        self.p._note("/dev_a", beacon(), -66)
        self.clock.now += presence.AWAY_SECONDS + 1
        self.assertEqual(self.p.snapshot()["state"], "away")


class TestNoFalseLock(unittest.TestCase):
    def test_phone_on_the_desk_with_27s_gaps_never_locks(self):
        locked = []
        reports = {"rssi": -66, "seen_seconds_ago": 0.0}
        guard = penger_lock.AutoLock(presence=lambda: dict(reports), is_locked=lambda: False,
                                     idle_seconds=lambda: 120.0, lock=lambda: locked.append(True))
        t = 0.0
        for _ in range(10):
            guard.tick(t)
        for gap in (6, 27, 6, 21, 27, 6, 27):  # the gaps measured on this laptop
            for second in range(gap):
                reports.update(seen_seconds_ago=float(second))
                guard.tick(t)
                t += 1
        self.assertTrue(guard.armed)
        self.assertEqual(locked, [])

    def test_walking_away_still_locks(self):
        locked = []
        reports = {"rssi": -66, "seen_seconds_ago": 0.0}
        guard = penger_lock.AutoLock(presence=lambda: dict(reports), is_locked=lambda: False,
                                     idle_seconds=lambda: 120.0, lock=lambda: locked.append(True))
        for t in range(10):
            guard.tick(float(t))
        reports.update(rssi=-90, peak_rssi=-88)
        for t in range(10, 60):
            guard.tick(float(t))
        self.assertEqual(locked, [True])

    def test_phone_fading_on_the_desk_never_locks(self):
        """Seen on this laptop: the median dropped to -86..-93 dBm for minutes with the phone beside it.
        One strong reading in the last 45 s means it is still here."""
        locked = []
        reports = {"rssi": -66, "peak_rssi": -66, "seen_seconds_ago": 0.0}
        guard = penger_lock.AutoLock(presence=lambda: dict(reports), is_locked=lambda: False,
                                     idle_seconds=lambda: 120.0, lock=lambda: locked.append(True))
        for t in range(10):
            guard.tick(float(t))
        reports.update(rssi=-93, peak_rssi=-70)
        for t in range(10, 300):
            guard.tick(float(t))
        self.assertTrue(guard.armed)
        self.assertEqual(locked, [])

    def test_phone_vanishing_from_beside_the_laptop_waits_longer(self):
        """Seen: no reports at all for over a minute with the phone in hand beside the laptop."""
        locked = []
        reports = {"rssi": -66, "peak_rssi": -66, "seen_seconds_ago": 0.0}
        guard = penger_lock.AutoLock(presence=lambda: dict(reports), is_locked=lambda: False,
                                     idle_seconds=lambda: 120.0, lock=lambda: locked.append(True))
        for t in range(10):
            guard.tick(float(t))
        for t in range(10, 200):  # silent for 190 s: the median and the peak are gone
            reports.update(rssi=None, peak_rssi=None, seen_seconds_ago=float(t - 10))
            guard.tick(float(t))
        self.assertEqual(locked, [])
        for t in range(200, 240):
            reports.update(seen_seconds_ago=float(t - 10))
            guard.tick(float(t))
        self.assertEqual(locked, [True])  # three minutes of silence still locks

    def test_reading_the_screen_is_still_working(self):
        locked = []
        reports = {"rssi": -66, "seen_seconds_ago": 0.0}
        guard = penger_lock.AutoLock(presence=lambda: dict(reports), is_locked=lambda: False,
                                     idle_seconds=lambda: 15.0, lock=lambda: locked.append(True))
        for t in range(10):
            guard.tick(float(t))
        reports.update(rssi=-90)
        for t in range(10, 120):
            guard.tick(float(t))
        self.assertEqual(locked, [])  # 15 s without a keypress is reading, not gone


class UnlockCase(unittest.TestCase):
    def make(self, rssi=-67, seen=9.0):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "unlock-key.der").write_bytes(b"x")
        (Path(tmp.name) / "unlock-on").touch()
        self.state = {"locked": False, "idle": 100.0}
        self.sent = []
        return penger_unlock.Unlocker(
            tmp.name, "fp", presence=lambda: {"rssi": rssi, "seen_seconds_ago": seen},
            is_locked=lambda: self.state["locked"], idle_seconds=lambda: self.state["idle"],
            do_unlock=lambda: None, send_challenge=self.sent.append)


class TestManualLockStaysLocked(UnlockCase):
    def test_the_keypress_that_locked_does_not_unlock(self):
        unlocker = self.make()
        unlocker.tick(now=100.0)                       # unlocked, phone beside the laptop
        self.state.update(locked=True, idle=0.2)       # Meta+L: locked, keys released just now
        for t in (100.5, 101.0, 102.0, 103.0):
            self.state["idle"] = 0.2 + (t - 100.5)     # nobody touches anything after that
            unlocker.tick(now=t)
        self.assertEqual(self.sent, [])

    def test_coming_back_later_unlocks(self):
        unlocker = self.make()
        unlocker.tick(now=100.0)
        self.state.update(locked=True, idle=0.2)
        unlocker.tick(now=100.5)
        self.state["idle"] = 1.0                       # someone touches the laptop at 109
        unlocker.tick(now=110.0)
        self.assertEqual(len(self.sent), 1)


class TestUnlockWithSparseReports(UnlockCase):
    def test_a_reading_a_few_seconds_old_is_enough_to_ask_the_phone(self):
        unlocker = self.make(rssi=-67, seen=9.0)
        self.state.update(locked=True, idle=100.0)
        unlocker.tick(now=100.0)                       # locked a while ago
        self.state["idle"] = 1.0
        unlocker.tick(now=120.0)
        self.assertEqual(len(self.sent), 1)

    def test_a_far_phone_is_still_refused(self):
        unlocker = self.make(rssi=-88, seen=1.0)
        self.state.update(locked=True, idle=100.0)
        unlocker.tick(now=100.0)
        self.state["idle"] = 1.0
        unlocker.tick(now=120.0)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
