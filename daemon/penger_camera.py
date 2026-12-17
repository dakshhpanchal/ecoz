"""Take a photo or scan a document with the phone's camera, from the laptop.

`penger photo`, `penger scan` or the buttons on the app's Photos page send a "camera" event; the
phone shows a high-priority notification, and one tap opens its own camera app. The picture comes
back to /v1/camera/result and lands in ~/Pictures/Phone and on the laptop's clipboard.

A scan is straightened here: the page's edges are found and the perspective corrected with OpenCV
(python3-opencv), in a short-lived process. Without OpenCV the photo is kept as it was taken.

The phone can only send a picture the laptop asked for: each request has a random id that expires.
"""
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import penger_relay

MAX_PHOTO = 40 << 20
ASK_SECONDS = 900          # how long a request waits for its picture
MODES = ("photo", "scan")
IMAGING = Path(__file__).resolve().with_name("penger_imaging.py")
SCAN_NO_OPENCV, SCAN_NO_PAGE = 3, 4   # penger_imaging.py scan exit codes


def pictures_dir():
    """~/Pictures/Phone, or the XDG pictures folder's Phone folder."""
    try:
        found = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        found = ""
    pictures = Path(found) if found and found != str(Path.home()) else Path.home() / "Pictures"
    return pictures / "Phone"


def kind_of(head):
    """The image's file extension from its first bytes, or None if it isn't a JPEG or PNG."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


class Camera:
    def __init__(self, publish, copy_png, notify, folder=pictures_dir, run=subprocess.run, clock=time.monotonic):
        self._publish = publish     # Hub.publish
        self._copy_png = copy_png   # PNG bytes -> error string or None
        self._notify = notify
        self._folder = folder
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._pending = {}          # request id -> (mode, asked at)

    def request(self, mode):
        """Ask the phone for a photo or a scan. Returns the delivery status."""
        if mode not in MODES:
            raise ValueError("mode")
        request_id = secrets.token_hex(8)
        status = self._publish({"type": "camera", "value": json.dumps({"id": request_id, "mode": mode})},
                               queue_offline=False)
        if status == "delivered":
            with self._lock:
                now = self._clock()
                self._pending = {k: v for k, v in self._pending.items() if now - v[1] < ASK_SECONDS}
                self._pending[request_id] = (mode, now)
        return status

    # ---- POST /v1/camera (the app and the CLI, local only) ----------------------------
    def handle_request(self, request):
        msg = penger_relay.read_json(request, 1024)
        try:
            status = self.request(msg["mode"])
        except (KeyError, TypeError, ValueError):
            return request._json(400, {"ok": False, "error": "bad request"})
        request._json(200, {"ok": True, "status": status})

    # ---- POST /v1/camera/result?id=... (the phone) -------------------------------------
    def handle_result(self, request):
        request_id = penger_relay.query(request).get("id", "")
        with self._lock:
            entry = self._pending.pop(request_id, None)
        try:
            length = int(request.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if entry is None or self._clock() - entry[1] > ASK_SECONDS:
            return request._json(403, {"ok": False, "error": "nobody asked for a photo"})
        if not 0 < length <= MAX_PHOTO:
            return request._json(400, {"ok": False, "error": "bad length"})
        try:
            path = self._receive(request, entry[0], length)
        except (OSError, ValueError) as e:
            print(f"camera photo refused: {e}", file=sys.stderr, flush=True)
            return request._json(400, {"ok": False, "error": "not a photo"})
        request._json(200, {"ok": True})
        # straightening and converting take a few seconds: not while the phone waits
        threading.Thread(target=self.finish, args=(path, entry[0]), daemon=True).start()

    def _receive(self, request, mode, length):
        folder = self._folder()
        folder.mkdir(parents=True, exist_ok=True)
        part = folder / f".penger-camera-{os.getpid()}-{threading.get_ident()}.part"
        request.connection.settimeout(60)
        remaining, head = length, b""
        try:
            with open(part, "wb") as out:
                while remaining:
                    chunk = request.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        raise OSError("connection ended early")
                    if not head:
                        head = chunk[:16]
                    out.write(chunk)
                    remaining -= len(chunk)
            ext = kind_of(head)
            if ext is None:
                raise ValueError("not a JPEG or PNG")
            stamp = time.strftime("%Y-%m-%d %H.%M.%S")
            final = folder / f"{'Scan' if mode == 'scan' else 'Photo'} {stamp}.{ext}"
            n = 1
            while final.exists():
                final = folder / f"{'Scan' if mode == 'scan' else 'Photo'} {stamp} ({n}).{ext}"
                n += 1
            os.replace(part, final)
            return final
        except (OSError, ValueError):
            part.unlink(missing_ok=True)
            raise

    def finish(self, path, mode):
        """Straighten a scan, put the picture on the clipboard and say where it is."""
        note = ""
        if mode == "scan":
            path, note = self.straighten(path)
        png = penger_photos_png(path, self._run)
        error = self._copy_png(png) if png else "couldn't convert it for the clipboard"
        what = "Scan" if mode == "scan" else "Photo"
        if error:
            self._notify(f"{what} from phone saved", f"{path.name} in {path.parent}. Not copied: {error}.{note}")
        else:
            self._notify(f"{what} from phone copied", f"Saved as {path.name} in {path.parent}.{note}")

    def straighten(self, path):
        """(path of the straightened scan, a note for the notification). Falls back to the photo as taken."""
        target = path.with_name(path.stem + ".straight.jpg")
        try:
            code = self._run([sys.executable, "-I", str(IMAGING), "scan", str(path), str(target)],
                             capture_output=True, timeout=120).returncode
        except (OSError, subprocess.SubprocessError):
            code = 1
        if code == 0 and target.exists():
            final = path.with_suffix(".jpg")
            os.replace(target, final)
            if final != path:
                path.unlink(missing_ok=True)
            return final, ""
        target.unlink(missing_ok=True)
        if code == SCAN_NO_OPENCV:
            return path, " Install python3-opencv to straighten scans."
        if code == SCAN_NO_PAGE:
            return path, " The page's edges weren't clear, so it is kept as taken."
        return path, ""


def penger_photos_png(path, run):
    import penger_photos
    return penger_photos.png_of(path, run)


def camera_cli(mode):
    """`penger photo` / `penger scan`."""
    def command(args, report, ask=None):
        if args:
            sys.exit(f"usage: penger {mode}")
        if ask is None:
            from penger_ui import client

            def ask(body):
                try:
                    code, reply = client.request("POST", "/v1/camera", body, timeout=5)
                except client.ServiceDown:
                    return {"error": "The Penger service isn't running."}
                return reply if code == 200 else {"error": reply.get("error", "refused")}
        reply = ask({"mode": mode})
        if "error" in reply:
            return report(reply["error"], failed=True)
        if reply.get("status") != "delivered":
            return report("The phone isn't connected.", failed=True)
        report("Tap the notification on your phone to open its camera. The "
               f"{'scan' if mode == 'scan' else 'photo'} lands on this clipboard and in {pictures_dir()}.")
    return command

