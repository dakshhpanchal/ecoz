"""The command palette's matching."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from penger_ui.palette import score, search  # noqa: E402

ITEMS = [("Go to Clipboard", "Page", None), ("Send clipboard", "Action", None),
         ("Lock when my phone walks away", "Setting", None), ("Go to Texts", "Page", None)]


class TestPalette(unittest.TestCase):
    def test_score(self):
        self.assertIsNone(score("zzz", "Go to Texts"))
        self.assertGreater(score("clip", "Clipboard"), score("clip", "Send clipboard"))
        self.assertIsNotNone(score("clpb", "Clipboard"))       # letters in order
        self.assertIsNone(score("send zzz", "Send clipboard"))  # every word must match

    def test_search_orders_best_first(self):
        found = [t for t, _k, _r in search(ITEMS, "clip")]
        self.assertEqual(sorted(found), ["Go to Clipboard", "Send clipboard"])

    def test_empty_query_hides_settings(self):
        kinds = {k for _t, k, _r in search(ITEMS, "")}
        self.assertNotIn("Setting", kinds)
        self.assertEqual([t for t, *_ in search(ITEMS, "walks")], ["Lock when my phone walks away"])


if __name__ == "__main__":
    unittest.main()
