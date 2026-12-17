"""Tests for KDE Plasma desktop backend."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

from desktop.kde import KdeDesktop


class TestKdeBackend(unittest.TestCase):
    def setUp(self):
        self.kde = KdeDesktop()

    def test_name_and_session(self):
        self.assertEqual(self.kde.name(), "KDE Plasma")
        self.assertIn(self.kde.session_type(), ("wayland", "x11", "unknown"))

    @patch("desktop.kde._session_bus_call")
    def test_screen_is_locked_true(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = (True,)
        mock_call.return_value = mock_ret

        self.assertTrue(self.kde.is_screen_locked())
        mock_call.assert_called_with(
            "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
            "org.freedesktop.ScreenSaver", "GetActive", reply="(b)"
        )

    @patch("desktop.kde._session_bus_call")
    def test_screen_is_locked_false(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = (False,)
        mock_call.return_value = mock_ret

        self.assertFalse(self.kde.is_screen_locked())

    @patch("desktop.kde._session_bus_call", side_effect=Exception("D-Bus disconnected"))
    def test_screen_is_locked_failure_defaults_to_true_for_safety(self, _mock_call):
        # Security invariant: when unsure, behave as if locked to prevent unintended unlocks
        self.assertTrue(self.kde.is_screen_locked())

    @patch("desktop.kde._session_bus_call")
    def test_lock_screen_success(self, mock_call):
        mock_call.return_value = MagicMock()
        self.assertTrue(self.kde.lock_screen())

    @patch("desktop.kde._session_bus_call", side_effect=Exception("D-Bus fail"))
    @patch("subprocess.run")
    def test_lock_screen_fallback_to_loginctl(self, mock_run, _mock_call):
        mock_run.return_value = MagicMock(returncode=0)
        self.assertTrue(self.kde.lock_screen())
        mock_run.assert_called_with(["loginctl", "lock-session"], check=False)

    @patch("subprocess.run")
    def test_unlock_session(self, mock_run):
        mock_run.side_effect = [
            MagicMock(stdout="3\n"),  # Display session query
            MagicMock(returncode=0),   # unlock-session
        ]
        self.assertTrue(self.kde.unlock_session())

    @patch("desktop.kde._session_bus_call")
    def test_idle_seconds_milliseconds_converted(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = (15000,)  # 15,000 ms
        mock_call.return_value = mock_ret

        self.assertEqual(self.kde.idle_seconds(), 15.0)

    @patch("desktop.wayland_idle.idle_seconds", return_value=None)
    @patch("desktop.kde._session_bus_call", side_effect=Exception("GetSessionIdleTime is not supported"))
    def test_idle_seconds_unsupported_returns_none(self, _mock_call, _mock_wayland):
        # Invariant: Never fabricate 0 or guess when idle monitoring is unsupported
        with patch.object(self.kde, "_session_type", "wayland"):
            self.assertIsNone(self.kde.idle_seconds())

    @patch("desktop.wayland_idle.idle_seconds", return_value=4.5)
    @patch("desktop.kde._session_bus_call", side_effect=Exception("GetSessionIdleTime is not supported on this platform"))
    def test_idle_seconds_wayland_uses_ext_idle_notify(self, _mock_call, mock_wayland):
        # KWin refuses GetSessionIdleTime on Wayland; the compositor's idle protocol answers instead
        with patch.object(self.kde, "_session_type", "wayland"):
            self.assertEqual(self.kde.idle_seconds(), 4.5)
        mock_wayland.assert_called_once()

    @patch("desktop.wayland_idle.idle_seconds", return_value=None)
    @patch("shutil.which", return_value="/usr/bin/xprintidle")
    @patch("subprocess.run")
    @patch("desktop.kde._session_bus_call", side_effect=Exception("not supported"))
    def test_idle_seconds_wayland_never_uses_xwayland_idle(self, _mock_call, mock_run, _which, _wayland):
        # Under Wayland, DISPLAY points at Xwayland, which only sees input to X11 apps: a wrong answer
        with patch.object(self.kde, "_session_type", "wayland"), patch.dict(os.environ, {"DISPLAY": ":0"}):
            self.assertIsNone(self.kde.idle_seconds())
        mock_run.assert_not_called()

    @patch("desktop.kde._session_bus_call")
    def test_clipboard_get_contents(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = ("hello from klipper",)
        mock_call.return_value = mock_ret

        self.assertEqual(self.kde.get_clipboard_text(), "hello from klipper")

    @patch("desktop.kde._session_bus_call")
    def test_clipboard_set_contents(self, mock_call):
        mock_call.return_value = MagicMock()
        self.assertTrue(self.kde.set_clipboard_text("test content"))
        mock_call.assert_called_with(
            "org.kde.klipper", "/klipper", "org.kde.klipper.klipper",
            "setClipboardContents", args=("(s)", ("test content",)), timeout=3000
        )

    def test_dolphin_service_menu_installation_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            repo_dir = Path(__file__).resolve().parent.parent
            data_dir = tmp_path / "share"

            # Install
            installed = self.kde.install_file_manager_integration(repo_dir, data_dir)
            self.assertTrue(len(installed) >= 1)
            service_file = data_dir / "kio" / "servicemenus" / "penger-send-to-phone.desktop"
            self.assertTrue(service_file.exists())

            # Verify contents
            content = service_file.read_text()
            self.assertIn("Name=Send to Phone", content)
            self.assertIn("Exec=penger send-file %F", content)
            self.assertIn("Actions=sendToPhone;", content)

            # Idempotent install
            installed_again = self.kde.install_file_manager_integration(repo_dir, data_dir)
            self.assertTrue(len(installed_again) >= 1)
            self.assertTrue(service_file.exists())

            # Uninstall
            removed = self.kde.uninstall_file_manager_integration(data_dir)
            self.assertIn(str(service_file), removed)
            self.assertFalse(service_file.exists())

            # Idempotent uninstall
            removed_again = self.kde.uninstall_file_manager_integration(data_dir)
            self.assertEqual(removed_again, [])

    def test_capabilities_structure(self):
        caps = self.kde.capabilities()
        d = caps.as_dict()
        self.assertEqual(d["desktop_name"], "KDE Plasma")
        self.assertIn("supports_screen_lock", d)
        self.assertIn("supports_screen_unlock", d)
        self.assertIn("supports_idle_detection", d)
        self.assertIn("supports_clipboard_watch", d)
        self.assertEqual(d["file_manager_name"], "Dolphin")


if __name__ == "__main__":
    unittest.main()
