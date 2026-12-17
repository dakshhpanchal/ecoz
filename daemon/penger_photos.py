"""Recent photos: the phone's latest photos and screenshots, one click away on the laptop.

Nothing moves until you look. When the app's Photos page opens it asks the phone (through
penger_relay) for its last photos as small thumbnails; clicking one fetches the full image into a
private cache folder, from where the app copies it, saves it or lets you drag it out. The list is
never written to disk.

The phone only answers when "Recent photos" is switched on in its app (off by default), and it
leaves out the folders you exclude there. While it is on, the phone also says when a new photo
arrives (from Android's own media change callback, not by polling), so the open page refreshes and
a new screenshot can offer "Copy screenshot" here. `penger screenshots off` turns that offer off.
"""
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

MAX_PHOTOS = 30
MAX_THUMB = 200_000                  # base64 characters for one thumbnail
SCREENSHOT_OFF_FLAG = "screenshot-copy-off"   # file present = no "Copy screenshot" notification
FORGET_AFTER = 600                   # seconds a "Copy screenshot" button keeps working
BASE64 = re.compile(r"[A-Za-z0-9+/=]*")
IMAGING = Path(__file__).resolve().with_name("penger_imaging.py")


def clean_photos(data):
    """The phone's list of photos, checked field by field. Anything malformed is dropped."""
    photos = data.get("photos") if isinstance(data, dict) else None
    out = []
    for p in photos if isinstance(photos, list) else []:
        if len(out) >= MAX_PHOTOS:
            break
        try:
            thumb = str(p.get("thumb", ""))
            if len(thumb) > MAX_THUMB or not BASE64.fullmatch(thumb):
                thumb = ""
            out.append({"id": int(p["id"]), "name": str(p.get("name", ""))[:150], "date": int(p.get("date", 0)),
                        "folder": str(p.get("folder", ""))[:100], "width": int(p.get("width", 0)),
                        "height": int(p.get("height", 0)), "size": int(p.get("size", 0)),
                        "screenshot": bool(p.get("screenshot", False)), "thumb": thumb})
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def png_of(path, run=subprocess.run):
    """The image at path as PNG bytes for the clipboard (converted in a separate process), or None."""
    target = f"{path}.clip.png"
    try:
        done = run([sys.executable, "-I", str(IMAGING), "png", str(path), target], capture_output=True, timeout=60)
        if done.returncode != 0:
            return None
        with open(target, "rb") as f:
            return f.read()
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.unlink(target)
        except OSError:
            pass


class Photos:
    def __init__(self, conf, relay, notify_call, copy_png, notify, run=subprocess.run, clock=time.monotonic):
        self._conf = conf
        self._relay = relay
        self._call = notify_call     # PhoneNotifications._call
        self._copy_png = copy_png    # puts a PNG on the clipboard; returns an error string or None
        self._notify = notify
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._shown = {}             # desktop notification id -> (photo id, shown at)
        self.version = 0             # goes up when the phone reports a new photo; the open page refreshes

    # ---- the app's requests (POST /v1/photos, local only) ------------------------------
    def handle(self, request):
        import penger_relay
        msg = penger_relay.read_json(request, 4096)
        if msg is None:
            return request._json(400, {"ok": False, "error": "bad request"})
        request._json(200, self.request(msg))

    def request(self, msg):
        op = msg.get("op")
        try:
            if op == "list":
                return self.list()
            if op == "full":
                return self.full(int(msg["id"]))
            if op == "copy":
                return self.copy(msg.get("path"), msg.get("id"))
        except (KeyError, TypeError, ValueError):
            pass
        return {"ok": False, "error": "bad request"}

    def list(self):
        answer = self._relay.ask({"op": "photos"}, timeout=25)
        if not answer.get("ok"):
            return {"ok": False, "error": str(answer.get("error", "The phone couldn't list photos."))[:300]}
        return {"ok": True, "photos": clean_photos(answer.get("data"))}

    def full(self, photo_id):
        answer = self._relay.ask({"op": "photo", "photo": photo_id}, timeout=120, upload=True)
        if not answer.get("ok") or not self._relay.is_upload(answer.get("path")):
            return {"ok": False, "error": str(answer.get("error", "The photo didn't arrive."))[:300]}
        return {"ok": True, "path": answer["path"], "name": answer.get("name", "")}

    def copy(self, path=None, photo_id=None):
        """Copy a fetched photo (path), or fetch one by id first, onto the clipboard as PNG."""
        if path is None:
            got = self.full(int(photo_id))
            if not got["ok"]:
                return got
            path = got["path"]
        if not self._relay.is_upload(path):  # only files the phone sent, never any path the caller names
            return {"ok": False, "error": "not a photo from the phone"}
        png = png_of(path, self._run)
        if png is None:
            return {"ok": False, "error": "Couldn't convert that photo."}
        error = self._copy_png(png)
        return {"ok": not error, **({"error": error} if error else {})}

    # ---- the phone's news (POST /v1/photos/new) ----------------------------------------
    def phone_new(self, msg):
        """A new photo on the phone: {"id", "screenshot"}. Refresh the page; offer to copy a screenshot."""
        photo_id = int(msg["id"])
        with self._lock:
            self.version += 1
        if msg.get("screenshot") is True and not (self._conf / SCREENSHOT_OFF_FLAG).exists():
            desktop_id = self._show(photo_id)
            if desktop_id:
                with self._lock:
                    now = self._clock()
                    self._shown = {k: v for k, v in self._shown.items() if now - v[1] < FORGET_AFTER}
                    self._shown[desktop_id] = (photo_id, now)
        return {}

    def _show(self, photo_id):
        from gi.repository import GLib
        try:
            reply = self._call(
                "Notify",
                ("Penger", 0, "camera-photo-symbolic", "New screenshot on your phone", "", ["copy", "Copy screenshot"],
                 {"transient": GLib.Variant("b", True), "urgency": GLib.Variant("y", 0)}, 30_000),
                "(susssasa{sv}i)", "(u)")
            return reply.unpack()[0]
        except Exception as e:  # no notification service
            print(f"screenshot notification failed: {type(e).__name__}", file=sys.stderr, flush=True)
            return None

    # NOTIFICATION_HOOKS
    def action_invoked(self, desktop_id, button_id):
        with self._lock:
            entry = self._shown.pop(desktop_id, None)
        if entry is None:
            return False
        if button_id == "copy" and self._clock() - entry[1] < FORGET_AFTER:
            # fetching can take a while: never on the signal loop
            threading.Thread(target=self._copy_screenshot, args=(entry[0],), daemon=True).start()
        return True

    def closed(self, desktop_id, _reason=None):
        with self._lock:
            self._shown.pop(desktop_id, None)

    def _copy_screenshot(self, photo_id):
        result = self.copy(photo_id=photo_id)
        if not result["ok"]:
            self._notify("Couldn't copy the screenshot", result.get("error", ""))


def screenshots_command(conf):
    """`penger screenshots [on|off]`: the "Copy screenshot" notification (on by default)."""
    def command(args, report):
        flag = conf / SCREENSHOT_OFF_FLAG
        conf.mkdir(parents=True, exist_ok=True)
        if args and args[0] == "on":
            flag.unlink(missing_ok=True)
        elif args and args[0] == "off":
            flag.touch()
        elif args:
            sys.exit("usage: penger screenshots [on|off]")
        report(f"Offering to copy new phone screenshots is {'off' if flag.exists() else 'on'}"
               " (needs “Recent photos” on in the phone app).")
    return command


def describe(photo):
    """One line for a photo in `penger photos`."""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(photo["date"] / 1000)) if photo["date"] else "?"
    return f"{when}  {photo['name']}" + (f"  ({photo['folder']})" if photo["folder"] else "")


def photos_cli(args, report, ask=None):
    """`penger photos`: list the phone's recent photos."""
    if ask is None:
        from penger_ui import client

        def ask(body):
            try:
                code, reply = client.request("POST", "/v1/photos", body, timeout=30)
            except client.ServiceDown:
                return {"ok": False, "error": "The Penger service isn't running."}
            return reply if code == 200 else {"ok": False, "error": reply.get("error", "refused")}
    if args:
        sys.exit("usage: penger photos")
    reply = ask({"op": "list"})
    if not reply.get("ok"):
        return report(reply.get("error", "Couldn't list photos."), failed=True)
    report("\n".join(describe(p) for p in reply["photos"]) or "No photos on the phone.")
