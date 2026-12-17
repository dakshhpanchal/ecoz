"""Images on the clipboard: offered to the phone only when copied, capped, never bounced back."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))

import penger_clipimage
from desktop import rich_clipboard, wayland_clipboard
from desktop.gnome import GnomeDesktop

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels" * 10


class TestClipImages(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.conf, self.cache = root / "conf", root / "cache" / "clipboard"
        self.conf.mkdir()
        self.outbox = MagicMock()
        self.outbox.add.side_effect = lambda path, quiet: ("id1", {"size": os.path.getsize(path)})
        self.publish = MagicMock(return_value="delivered")
        self.desktop = MagicMock()
        self.notify = MagicMock()
        self.images = penger_clipimage.ClipImages(self.conf, self.cache, self.outbox, self.publish,
                                                  self.desktop, self.notify)

    def test_copied_image_is_offered_quietly_through_the_outbox(self):
        self.assertEqual(self.images.laptop_copied(PNG), "delivered")
        path, = self.cache.glob("*.png")
        self.assertEqual(path.read_bytes(), PNG)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.outbox.add.assert_called_once_with(str(path), quiet=True)
        event = self.publish.call_args[0][0]
        self.assertEqual(event["type"], "clip-image")
        self.assertEqual(json.loads(event["value"]), {"id": "id1", "size": len(PNG)})
        self.assertFalse(self.publish.call_args[1]["queue_offline"])

    def test_same_image_twice_is_sent_once_and_only_the_latest_is_kept(self):
        self.images.laptop_copied(PNG)
        self.assertEqual(self.images.laptop_copied(PNG), "skipped")
        self.images.laptop_copied(PNG + b"more")
        self.assertEqual(len(list(self.cache.glob("*.png"))), 1)
        self.assertEqual(self.publish.call_count, 2)

    def test_switched_off_too_big_or_not_png(self):
        (self.conf / penger_clipimage.IMAGES_OFF_FLAG).touch()
        self.assertEqual(self.images.laptop_copied(PNG), "skipped")
        (self.conf / penger_clipimage.IMAGES_OFF_FLAG).unlink()
        with patch.object(penger_clipimage, "MAX_IMAGE", 10):
            self.assertEqual(self.images.laptop_copied(PNG), "skipped")
        self.assertEqual(self.images.laptop_copied(b"GIF89a..."), "skipped")
        self.publish.assert_not_called()

    def test_image_from_phone_lands_on_the_clipboard_and_isnt_echoed(self):
        self.desktop.set_clipboard_image.return_value = True
        self.assertIsNone(self.images.from_phone(PNG))
        self.desktop.set_clipboard_image.assert_called_once_with(PNG)
        self.assertEqual(self.images.laptop_copied(PNG), "skipped")  # the watcher sees it arrive

    def test_image_from_phone_refused(self):
        self.assertEqual(self.images.from_phone(b"<svg/>"), "not a PNG image")
        self.desktop.set_clipboard_image.return_value = False
        self.assertIsNotNone(self.images.from_phone(PNG))
        self.notify.assert_not_called()


class TestBackends(unittest.TestCase):
    def test_wayland_reads_png_through_data_control(self):
        with patch.object(wayland_clipboard, "read", return_value=PNG) as read:
            self.assertEqual(rich_clipboard.read_png("wayland", 100), PNG)
        read.assert_called_once_with("image/png", 100)
        with patch.object(wayland_clipboard, "read", return_value=b"not png"):
            self.assertIsNone(rich_clipboard.read_png("wayland", 100))

    def test_wayland_without_data_control(self):
        with patch.object(wayland_clipboard, "Offer", side_effect=wayland_clipboard.Unavailable("no")):
            self.assertFalse(rich_clipboard.set_png("wayland", PNG))

    def test_gnome_uses_gsconnect_values(self):
        gnome = GnomeDesktop()
        reply = MagicMock()
        reply.unpack.return_value = (list(PNG),)
        with patch("desktop.gnome._session_bus_call", return_value=reply) as call:
            self.assertEqual(gnome.get_clipboard_image(1000), PNG)
            self.assertEqual(call.call_args[1]["args"], ("(s)", ("image/png",)))
            self.assertIsNone(gnome.get_clipboard_image(5))
            self.assertTrue(gnome.set_clipboard_image(PNG))
            self.assertEqual(call.call_args[1]["args"], ("(ays)", (PNG, "image/png")))


class TestOutboxQuiet(unittest.TestCase):
    def test_quiet_offers_are_marked(self):
        import penger_daemon
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            _, info = penger_daemon.Outbox().add(f.name, quiet=True)
            self.assertTrue(info["quiet"])
            _, info = penger_daemon.Outbox().add(f.name)
            self.assertFalse(info["quiet"])


if __name__ == "__main__":
    unittest.main()
