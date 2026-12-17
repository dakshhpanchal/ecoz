"""The windows and the tray are separate scripts: a missing import there only shows up when someone clicks.

These tests catch that without opening any window.
"""
import builtins
import symtable
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))


def undefined_globals(path):
    """Names a module reads as globals that it never defines, imports or gets from builtins."""
    top = symtable.symtable(path.read_text(), str(path), "exec")
    defined = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known = defined | set(dir(builtins)) | {"__file__", "__name__", "__doc__"}
    missing = set()

    def walk(table):
        for symbol in table.get_symbols():
            name = symbol.get_name()
            generated = name.startswith("__") and name.endswith("__")  # e.g. Python 3.14's __conditional_annotations__
            if symbol.is_referenced() and (symbol.is_global() or table is top) and name not in known and not generated:
                missing.add(name)
        for child in table.get_children():
            walk(child)

    walk(top)
    return missing


class TestNoUndefinedNames(unittest.TestCase):
    def test_every_daemon_module_defines_what_it_uses(self):
        for path in sorted(DAEMON.glob("*.py")) + sorted((DAEMON / "desktop").glob("*.py")) \
                + sorted((DAEMON / "penger_ui").glob("*.py")):
            with self.subTest(module=path.name):
                self.assertEqual(undefined_globals(path), set())


class TestAppText(unittest.TestCase):
    def test_titles_are_valid_markup(self):
        # Adw reads row and group titles as Pango markup: a bare "&" blanks the title
        import re
        for path in (DAEMON / "penger_ui").glob("*.py"):
            for text in re.findall(r'(?:title|subtitle|description)="([^"]*)"', path.read_text()):
                with self.subTest(file=path.name, title=text):
                    self.assertNotRegex(text, r"&(?!amp;|lt;|gt;|quot;|apos;)")


class TestTrayActions(unittest.TestCase):
    def test_pair_opens_the_app_on_its_pairing_dialog(self):
        import penger_tray
        tray = penger_tray.PengerTray.__new__(penger_tray.PengerTray)
        with patch("subprocess.Popen") as popen:
            tray._app("pair")
        args = popen.call_args[0][0]
        self.assertEqual(Path(args[2]).name, "penger_app.py")
        self.assertEqual(args[3:], ["pair"])


if __name__ == "__main__":
    unittest.main()
