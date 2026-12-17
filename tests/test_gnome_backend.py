"""Tests for GNOME desktop backend to ensure zero regressions."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

from desktop.gnome import GnomeDesktop


class TestGnomeBackend(unittest.TestCase):
    def setUp(self):
        self.gnome = GnomeDesktop()

    def test_name(self):
        self.assertEqual(self.gnome.name(), "GNOME")

    @patch("desktop.gnome._session_bus_call")
    def test_screen_is_locked(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = (False,)
        mock_call.return_value = mock_ret

        self.assertFalse(self.gnome.is_screen_locked())
        mock_call.assert_called_with(
            "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver", "GetActive", reply="(b)"
        )

    @patch("desktop.gnome._session_bus_call", side_effect=Exception("D-Bus down"))
    def test_screen_is_locked_exception_safe(self, _mock_call):
        self.assertTrue(self.gnome.is_screen_locked())

    @patch("desktop.gnome._session_bus_call")
    def test_lock_screen(self, mock_call):
        mock_call.return_value = MagicMock()
        self.assertTrue(self.gnome.lock_screen())
        mock_call.assert_called_with(
            "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
            "org.gnome.ScreenSaver", "Lock"
        )

    @patch("desktop.gnome._session_bus_call")
    def test_idle_seconds_mutter(self, mock_call):
        mock_ret = MagicMock()
        mock_ret.unpack.return_value = (8500,)  # 8500 ms
        mock_call.return_value = mock_ret

        self.assertEqual(self.gnome.idle_seconds(), 8.5)

    @patch("subprocess.run")
    def test_set_clipboard_text(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        self.assertTrue(self.gnome.set_clipboard_text("gnome clip"))
        self.assertTrue(mock_run.called)

    def test_nautilus_script_installation_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            repo_dir = Path(__file__).resolve().parent.parent
            data_dir = tmp_path / "share"

            installed = self.gnome.install_file_manager_integration(repo_dir, data_dir)
            self.assertEqual(len(installed), 1)
            target = data_dir / "nautilus" / "scripts" / "Send to Phone"
            self.assertTrue(target.exists())

            removed = self.gnome.uninstall_file_manager_integration(data_dir)
            self.assertEqual(len(removed), 1)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
