"""Images on the clipboard, in both directions.

Laptop -> phone: when the clipboard changes to an image (and clipboard sharing is on), the PNG is
written to a private cache file and offered to the phone through the same outbox and /v1/file
download as files; the phone fetches it and puts it on its own clipboard. Only one image is kept,
and nothing moves until something is actually copied.

Phone -> laptop: the phone uploads a PNG (from "Send Clipboard" or the share sheet) and it lands on
this clipboard as image/png.

Both directions remember the last image's hash, so an image never bounces back to where it came from.
"""
import hashlib
import json
import os
import threading

MAX_IMAGE = 10 << 20                   # 10 MB: bigger images are left alone
IMAGES_OFF_FLAG = "clipboard-images-off"  # file present = don't share copied images (on by default)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class ClipImages:
    def __init__(self, conf, cache_dir, outbox, publish, desktop, notify):
        self._conf = conf
        self._cache = cache_dir
        self._outbox = outbox      # Outbox: add(path, quiet=True) -> (id, info)
        self._publish = publish    # Hub.publish
        self._desktop = desktop
        self._notify = notify
        self._lock = threading.Lock()
        self._last = None          # sha256 of the last image shared either way

    def enabled(self):
        return not (self._conf / IMAGES_OFF_FLAG).exists()

    def _is_new(self, png):
        digest = hashlib.sha256(png).hexdigest()
        with self._lock:
            if digest == self._last:
                return None
            self._last = digest
        return digest

    def laptop_copied(self, png):
        """The laptop's clipboard became an image: offer it to the phone."""
        if not self.enabled() or not png.startswith(PNG_MAGIC) or len(png) > MAX_IMAGE:
            return "skipped"
        digest = self._is_new(png)
        if digest is None:
            return "skipped"
        self._cache.mkdir(parents=True, exist_ok=True)
        os.chmod(self._cache, 0o700)
        for old in self._cache.glob("*.png"):  # only the latest copy is ever kept
            old.unlink(missing_ok=True)
        path = self._cache / f"{digest[:16]}.png"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(png)
        file_id, info = self._outbox.add(str(path), quiet=True)
        return self._publish({"type": "clip-image", "value": json.dumps({"id": file_id, "size": info["size"]})},
                             queue_offline=False)

    def from_phone(self, data):
        """An image the phone sent to this clipboard. Returns an error string, or None when copied."""
        if not data.startswith(PNG_MAGIC) or len(data) > MAX_IMAGE:
            return "not a PNG image"
        self._is_new(data)  # remember it, so the clipboard watcher doesn't send it straight back
        if not self._desktop.set_clipboard_image(data):
            return "this desktop can't put images on the clipboard"
        self._notify("Image from phone copied", "Paste it anywhere.")
        return None
