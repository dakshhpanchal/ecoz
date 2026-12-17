"""Accent themes: the CSS they make and the file they live in."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from penger_ui import theme  # noqa: E402


class TestTheme(unittest.TestCase):
    def test_css(self):
        self.assertEqual(theme.css("system", False), "")
        light, dark = theme.css("penger", False), theme.css("penger", True)
        self.assertIn("accent_bg_color #FF8A65", light)
        self.assertIn("accent_color #B3471F", light)   # deeper on a light window, for readable text
        self.assertIn("accent_color #FF8A65", dark)
        self.assertIn("#4FC3F7", theme.css("ice", True))

    def test_choice_is_remembered_and_bad_values_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "theme"
            with patch.object(theme, "FILE", file), patch.object(theme, "apply"):
                self.assertEqual(theme.current(), "penger")
                theme.choose("ice")
                self.assertEqual(theme.current(), "ice")
                theme.choose("neon")
                self.assertEqual(theme.current(), "ice")
                file.write_text("neon")
                self.assertEqual(theme.current(), "penger")


if __name__ == "__main__":
    unittest.main()
