#!/usr/bin/env python3
"""The Penger desktop app. Opened with `penger app [texts|files|clipboard|calls|settings|pair]`."""
import os
import sys
from pathlib import Path

# GTK's GPU renderer roughly doubles a window's memory (~100 MB vs ~50 MB here) for no visible gain
# in an app made of lists and forms. Respect an explicit choice.
os.environ.setdefault("GSK_RENDERER", "cairo")

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from penger_ui.window import PengerApp  # noqa: E402


def main():
    return PengerApp().run([sys.argv[0], *sys.argv[1:2]])


if __name__ == "__main__":
    raise SystemExit(main())
