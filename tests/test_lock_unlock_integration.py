"""Tests for AutoLock and Unlocker using the Desktop abstraction."""
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

from desktop.base import DesktopEnvironment, DesktopCapabilities
from desktop import set_desktop
import penger_lock
import penger_unlock


class MockDesktop(DesktopEnvironment):
    def __init__(self, locked=False, idle=5.0):
        self._locked = locked
        self._idle = idle
        self.lock_called = False
        self.unlock_called = False

    def name(self): return "Mock"
    def session_type(self): return "wayland"
    def capabilities(self): return DesktopCapabilities("Mock", "wayland")
    def is_screen_locked(self): return self._locked
    def lock_screen(self):
        self.lock_called = True
        self._locked = True
        return True
    def unlock_session(self):
        self.unlock_called = True
        self._locked = False
        return True
    def idle_seconds(self): return self._idle
    def get_clipboard_text(self): return None
    def set_clipboard_text(self, text): return True
    def watch_clipboard(self, *args, **kwargs): return None
    def install_file_manager_integration(self, *args): return []
    def uninstall_file_manager_integration(self, *args): return []


class TestLockUnlockIntegration(unittest.TestCase):
    def tearDown(self):
        set_desktop(None)

    def test_autolock_uses_desktop_abstraction(self):
        mock_desktop = MockDesktop(locked=False, idle=45.0)
        set_desktop(mock_desktop)

        # Confirm penger_lock.screen_is_locked and idle_seconds delegate to desktop
        self.assertFalse(penger_lock.screen_is_locked())
        self.assertEqual(penger_lock.idle_seconds(), 45.0)

        # Test AutoLock arms when phone is near, locks when away
        presence = MagicMock(return_value={"rssi": -50, "seen_seconds_ago": 1.0})
        guard = penger_lock.AutoLock(
            presence=presence,
            is_locked=penger_lock.screen_is_locked,
            idle_seconds=penger_lock.idle_seconds,
            lock=penger_lock.lock_screen
        )

        now = 100.0
        guard.tick(now)
        # Near for 5 seconds arms it
        guard.tick(now + 6.0)
        self.assertTrue(guard.armed)

        # Phone walks away
        presence.return_value = {"rssi": -90, "seen_seconds_ago": 15.0}
        guard.tick(now + 7.0)
        # Needs 30s of away before locking
        res = guard.tick(now + 40.0)
        self.assertEqual(res, "locked")
        self.assertTrue(mock_desktop.lock_called)
        self.assertTrue(mock_desktop.is_screen_locked())

    def test_autolock_inhibited_when_user_active(self):
        # User is actively typing (idle < 30 seconds)
        mock_desktop = MockDesktop(locked=False, idle=3.0)
        set_desktop(mock_desktop)

        presence = MagicMock(return_value={"rssi": -50, "seen_seconds_ago": 1.0})
        guard = penger_lock.AutoLock(
            presence=presence,
            is_locked=penger_lock.screen_is_locked,
            idle_seconds=penger_lock.idle_seconds,
            lock=penger_lock.lock_screen
        )

        now = 100.0
        guard.tick(now)
        guard.tick(now + 6.0)
        self.assertTrue(guard.armed)

        # Phone away for 15s, but user typing at keyboard
        presence.return_value = {"rssi": -90, "seen_seconds_ago": 15.0}
        guard.tick(now + 7.0)
        res = guard.tick(now + 20.0)
        self.assertIsNone(res)
        self.assertFalse(mock_desktop.lock_called)


if __name__ == "__main__":
    unittest.main()
