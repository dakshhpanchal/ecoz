"""Tests for install.sh script and file manager integration idempotency."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class TestInstaller(unittest.TestCase):
    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def _env(self, tmp_home):
        return {
            **os.environ,
            "HOME": str(tmp_home),
            "XDG_DATA_HOME": str(tmp_home / ".local" / "share"),
            "XDG_CONFIG_HOME": str(tmp_home / ".config"),
            "PATH": f"{tmp_home}/.local/bin:{os.environ['PATH']}",
        }

    def _install(self, tmp_home):
        res = subprocess.run([str(self.repo / "install.sh"), "--no-start"], env=self._env(tmp_home),
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Install failed: {res.stderr}")
        return res

    def test_installer_script_no_start_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_home = Path(tmp_dir)
            self._install(tmp_home)

            # Verify binary symlinks
            bin_penger = tmp_home / ".local" / "bin" / "penger"
            self.assertTrue(bin_penger.is_symlink())
            self.assertEqual(bin_penger.resolve(), (self.repo / "bin" / "penger").resolve())

            units = tmp_home / ".config" / "systemd" / "user"
            penger_service = units / "penger.service"
            self.assertTrue(penger_service.exists())
            self.assertIn(str(self.repo), penger_service.read_text())

            applications = tmp_home / ".local" / "share" / "applications"
            self.assertTrue((applications / "penger.desktop").exists())

            # Second run (Idempotency check)
            self._install(tmp_home)
            self.assertTrue(bin_penger.is_symlink())
            self.assertTrue(penger_service.exists())

    @unittest.skipUnless(shutil.which("dolphin") or shutil.which("kioclient"), "only installed where Dolphin is")
    def test_dolphin_menu_is_single_and_executable(self):
        # KIO ignores service menus in the user's folder unless they are executable
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_home = Path(tmp_dir)
            self._install(tmp_home)
            menus = tmp_home / ".local" / "share" / "kio" / "servicemenus"
            self.assertEqual(sorted(p.name for p in menus.iterdir()), ["penger-send-to-phone.desktop"])
            self.assertTrue(os.access(menus / "penger-send-to-phone.desktop", os.X_OK))
            # Dolphin runs it with the desktop session's PATH, which often lacks ~/.local/bin
            exec_line = next(l for l in (menus / "penger-send-to-phone.desktop").read_text().splitlines()
                             if l.startswith("Exec="))
            self.assertEqual(exec_line, f"Exec={tmp_home}/.local/bin/penger send-file %F")

    @unittest.skipUnless(shutil.which("systemctl"), "needs systemctl")
    def test_installed_unit_can_be_enabled(self):
        # Offline enable in a scratch root: the same check `systemctl --user enable penger` makes
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_home = Path(tmp_dir) / "home"
            self._install(tmp_home)
            root = Path(tmp_dir) / "root"
            unit_dir = root / "etc" / "systemd" / "user"
            unit_dir.mkdir(parents=True)
            shutil.copy(tmp_home / ".config" / "systemd" / "user" / "penger.service", unit_dir)
            res = subprocess.run(["systemctl", f"--root={root}", "--global", "enable", "penger.service"],
                                 capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((unit_dir / "graphical-session.target.wants" / "penger.service").is_symlink())


if __name__ == "__main__":
    unittest.main()
