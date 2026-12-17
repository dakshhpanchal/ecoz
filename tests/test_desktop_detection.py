"""Tests for desktop environment and session type detection."""
import os
import unittest
from unittest.mock import patch

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

from desktop.detect import detect_desktop_name, detect_session_type
from desktop import get_desktop, set_desktop, GnomeDesktop, KdeDesktop, GenericDesktop


class TestDesktopDetection(unittest.TestCase):
    def tearDown(self):
        set_desktop(None)

    def test_kde_detection_from_xdg_current_desktop(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE", "XDG_SESSION_TYPE": "wayland"}):
            self.assertEqual(detect_desktop_name(), "KDE")
            self.assertEqual(detect_session_type(), "wayland")
            set_desktop(None)
            desktop = get_desktop()
            self.assertIsInstance(desktop, KdeDesktop)
            self.assertEqual(desktop.name(), "KDE Plasma")

    def test_kde_plasma_multiple_colon_desktops(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "plasma:KDE", "XDG_SESSION_TYPE": "x11"}):
            self.assertEqual(detect_desktop_name(), "KDE")
            self.assertEqual(detect_session_type(), "x11")
            set_desktop(None)
            desktop = get_desktop()
            self.assertIsInstance(desktop, KdeDesktop)
            self.assertEqual(desktop.session_type(), "x11")

    def test_gnome_detection_from_xdg_current_desktop(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "wayland"}):
            self.assertEqual(detect_desktop_name(), "GNOME")
            set_desktop(None)
            desktop = get_desktop()
            self.assertIsInstance(desktop, GnomeDesktop)
            self.assertEqual(desktop.name(), "GNOME")

    def test_gnome_detection_from_desktop_session(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "", "DESKTOP_SESSION": "gnome-xorg", "DISPLAY": ":0", "WAYLAND_DISPLAY": "", "XDG_SESSION_TYPE": ""}):
            self.assertEqual(detect_desktop_name(), "GNOME")
            self.assertEqual(detect_session_type(), "x11")

    def test_kde_detection_from_kde_full_session(self):
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "", "DESKTOP_SESSION": "", "KDE_FULL_SESSION": "true"}):
            self.assertEqual(detect_desktop_name(), "KDE")

    def test_unknown_desktop_fallback(self):
        # No D-Bus either: Gio caches the session bus, so an earlier test's connection would otherwise answer
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "XFCE", "DESKTOP_SESSION": "xfce4"}, clear=True), \
                patch("gi.repository.Gio.bus_get_sync", side_effect=Exception("no session bus")):
            self.assertEqual(detect_desktop_name(), "generic")
            set_desktop(None)
            desktop = get_desktop()
            self.assertIsInstance(desktop, GenericDesktop)

    def test_session_type_fallbacks(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "", "WAYLAND_DISPLAY": "wayland-0"}, clear=True):
            self.assertEqual(detect_session_type(), "wayland")

        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "", "DISPLAY": ":0"}, clear=True):
            self.assertEqual(detect_session_type(), "x11")

        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "", "DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=True):
            self.assertEqual(detect_session_type(), "unknown")


if __name__ == "__main__":
    unittest.main()
