#!/usr/bin/env python3
"""The ecoz desktop app. Opened with `ecoz app [texts|files|clipboard|calls|settings|pair]`."""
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

from ecoz_ui.window import EcozApp  # noqa: E402


def main():
    return EcozApp().run([sys.argv[0], *sys.argv[1:2]])


if __name__ == "__main__":
    raise SystemExit(main())
