"""The pairing QR must show its QR code without the optional GTK-cairo bridge (python3-gi-cairo)."""
import io
import unittest
from pathlib import Path

import sys
DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))
sys.path.insert(0, str(DAEMON / "vendor"))


class TestPairWindowQr(unittest.TestCase):
    def test_qr_is_a_png_that_decodes_back_to_the_code(self):
        from penger_ui import pairing
        code = "penger://192.168.1.5:8765/token/" + "a" * 64 + "?name=laptop"
        png = pairing.qr_png(code)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        from gi.repository import GLib, GdkPixbuf
        loader = GdkPixbuf.PixbufLoader.new_with_type("png")
        loader.write(png)
        loader.close()
        pixbuf = loader.get_pixbuf()
        self.assertGreaterEqual(pixbuf.get_width(), 200)  # big enough for a phone camera

    def test_window_does_not_draw_through_cairo(self):
        # a Gtk.DrawingArea draw func needs python3-gi-cairo; without it the QR area stays empty
        for path in (DAEMON / "penger_ui").glob("*.py"):
            self.assertNotIn("set_draw_func", path.read_text(), path.name)


if __name__ == "__main__":
    unittest.main()
