#!/usr/bin/env python3
"""ecoz laptop service.

A lightweight, local-first Linux desktop companion connecting Android and Linux.
CLI command: ecoz

  ecoz pair                       show a QR code for the phone to scan
  ecoz serve                      run the background service (default)
  ecoz send [link|text]           push a link or text to the phone
                                    (no argument: sends the current clipboard)
  ecoz pull                       ask the phone to send its clipboard here
  ecoz sync [on|off]              show or switch automatic clipboard sync
  ecoz images [on|off]            also share copied images with the phone (default on)
  ecoz send-file <path>...        send files to the phone (asks first by default)
  ecoz confirm [on|off]           ask before accepting files from the phone (default on)
  ecoz codes [on|off]             copy login codes from the phone without asking (default off)
  ecoz app [page]                 open the ecoz app (texts, notifications, notes, files, ...)
  ecoz settings                   open the app's settings
  ecoz hotspot [on|off|test]      call for a phone hotspot when the laptop has no internet (default off)
  ecoz hotspot network [<name>|auto]
                                    show or pick which saved Wi-Fi is the phone's hotspot
  ecoz datasaver [on|off]         save the phone's data while on its hotspot (default on)
  ecoz share-internet [on|off]    start a hotspot for the phone when it has no internet (default off)
  ecoz dnd-sync [on|off]          keep Do Not Disturb in step on the phone and the laptop (default on)
  ecoz desk [on|off]              phone quiet while you work beside it; notifications show here (default on)
  ecoz meeting [on|off]           phone quiet while the camera or microphone is in use (default off)
  ecoz suspend [on|off|<minutes>] suspend when the phone stays away after auto-lock (default off, 15 min)
  ecoz place [home|trusted|public|forget]
                                    mark the current Wi-Fi network; public locks sooner and hides content
  ecoz call <number>              dial a number from the phone
  ecoz calls                      the phone's recent calls, with names from its contacts
  ecoz photos                     list the phone's recent photos (needs "Recent photos" on in the phone app)
  ecoz screenshots [on|off]       offer "Copy screenshot" when the phone takes one (default on)
  ecoz photo | scan               take a photo or scan a page with the phone; it lands on the clipboard
  ecoz wifi [share [ssid]]        list saved Wi-Fi networks, or send one (default: the current one) to the phone
  ecoz answer|decline|hangup      answer, decline or end the phone's current call
  ecoz audio [connect]            hear calls on the laptop: connect phone's hands-free audio
  ecoz folder [path|reset]        show or choose where files from the phone are saved
  ecoz sms                        open the app's texts page
  ecoz forget                     unpair: the paired phone is refused until it pairs again
  ecoz proximity [on|off]         listen for the phone's Bluetooth beacon (needed for lock/unlock)
  ecoz presence                   show whether the phone is near, with signal strength
  ecoz autolock [on|off]          lock the laptop when the phone walks away (default off)
  ecoz unlock [on|off|forget|status]
                                    unlock the laptop from the registered phone (default off)
  ecoz ring [stop]                make the phone ring (find my phone)
  ecoz tray                       show system tray indicator (KDE Plasma & GNOME)
  ecoz battery [alerts|unplug] [on|off]
                                    both batteries; low-battery alerts (on), 80% unplug reminder (off)
  ecoz notify <text>              show a notification on the phone
  ecoz done -- <command...>       run a command, then tell the phone it finished (and how)
  ecoz timer <20m|1h30m|90s> [label]
                                    set a timer on the phone (one tap on its notification starts it)
  ecoz media [on|off]             pause music and videos during phone calls (default on)
  ecoz live [on|off|allow|deny|clear]
                                    the phone's live activities (deliveries, rides, timers) here (default on)
  ecoz remote [on|off]            media remote both ways: control the phone's and the laptop's music (default on)
  ecoz status [--json|--follow|--short]
                                    the phone's status; --follow prints a JSON line per change (for Waybar)
  ecoz commands [on|off]          commands the phone can run on the laptop (default on: Lock, Suspend, Mute
                                    and your own from ~/.config/ecoz/commands.toml)
  ecoz secrets [<item> on|off|lock]
                                    lock KeePassXC, SSH keys, GPG or the keyring when the phone leaves (default off)
  ecoz hooks [content [on|off]]   list your hook scripts; allow message text in them (default off)
  ecoz handoff [on|off]          offer the open page or video on the phone when you walk away (default off)
  ecoz phone-files [on|off|write on|off|open|close]
                                    browse the phone's shared folder in the file manager (default off)
  ecoz notif-action <key> <index> [text]
                                    press a button on a phone notification (text = reply)

Security model: TLS with a self-signed certificate (the phone pins its SHA-256
fingerprint) plus a random bearer token. Only http/https URLs are ever opened.
"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import queue
import shutil
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

PORT = int(os.environ.get("ECOZ_PORT", "8765"))
CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ecoz"
CERT, KEY, TOKEN_FILE = CONF / "cert.pem", CONF / "key.pem", CONF / "token"
MAX_BODY = 64 * 1024
PROGRESS_MIN_BYTES = 1024 * 1024    # show the progress window for transfers of at least this size
MAX_SMS_BODY = 512 * 1024           # a page of conversations or messages from the phone
MAX_NOTIFICATION_BODY = 768 * 1024  # notifications may carry an app icon and a picture
MAX_IMAGE = 400 * 1024
MAX_NOTES_BODY = 8 << 20            # the phone's whole list of notes, sent on every sync
FILE_CHUNK = 1 << 20           # 1 MiB per read/write while streaming files
MIN_FREE_BYTES = 512 << 20     # never fill the disk: keep at least 512 MiB free
FILE_STALL_SECONDS = 60        # give up on a transfer that stops moving
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ecoz" / "notifications"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from desktop import get_desktop
import ecoz_statusbar  # noqa: E402  (ecoz status --follow: told about changes, never polls)



def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # no packets sent; just picks the LAN route
        return s.getsockname()[0]
    finally:
        s.close()


def ensure_identity():
    CONF.mkdir(parents=True, exist_ok=True)
    os.chmod(CONF, 0o700)
    if not (CERT.exists() and KEY.exists()):
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
             "ec_paramgen_curve:prime256v1", "-nodes", "-days", "3650",
             "-subj", f"/CN={socket.gethostname()}", "-keyout", str(KEY),
             "-out", str(CERT)],
            check=True, capture_output=True)
        os.chmod(KEY, 0o600)
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(32))
        os.chmod(TOKEN_FILE, 0o600)
    return TOKEN_FILE.read_text().strip()


def fingerprint():
    der = ssl.PEM_cert_to_DER_cert(CERT.read_text())
    return hashlib.sha256(der).hexdigest()


def pairing_code(token):
    name = quote(socket.gethostname())
    return f"ecoz://{lan_ip()}:{PORT}/{token}/{fingerprint()}?name={name}"


def open_in_browser(url, activation_token=None):
    """Open an http(s) link in the default browser. Never anything but http(s).

    On Wayland a window may only come to the front if it is given an activation token from
    the click that caused it. A notification button click provides one; without it the page
    opens in a tab behind everything else and looks like nothing happened.
    """
    if urlparse(url).scheme not in ("http", "https"):
        return
    token = activation_token if activation_token and re.fullmatch(r"[\w.:@/+=-]{1,300}", activation_token) else None
    env = [f"--setenv={name}={token}" for name in ("XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID")] if token else []
    # Own transient unit, so the browser isn't part of this service's cgroup. xdg-open exits in
    # milliseconds while the browser launcher is still handing the link to the running browser;
    # with the default KillMode systemd would kill that handoff when xdg-open's unit ends, and
    # the page would never open. KillMode=process stops only xdg-open itself.
    launched = subprocess.run(
        ["systemd-run", "--user", "--collect", "--quiet", "--property=KillMode=process", *env, "xdg-open", url],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not launched:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env={**os.environ, **({"XDG_ACTIVATION_TOKEN": token} if token else {})})


def notify(title, body=""):
    subprocess.run(["notify-send", "-a", "ecoz", title, body], check=False)


def set_clipboard(text):
    get_desktop().set_clipboard_text(text)


# --- automatic clipboard sync -------------------------------------------------------
CLIP_OFF_FLAG = CONF / "clipboard-sync-off"   # file present = sync paused
SENSITIVE_MIMETYPES = ("x-kde-passwordManagerHint",)  # password managers mark their copies
_clip_lock = threading.Lock()
_last_clip = None  # last text synced in either direction; stops echoes and duplicates


CONFIRM_OFF_FLAG = CONF / "confirm-incoming-off"   # file present = accept files from the phone without asking


def confirm_incoming():
    return not CONFIRM_OFF_FLAG.exists() or (PLACES is not None and PLACES.ask_for_files())


PROXIMITY_ON_FLAG = CONF / "proximity-on"   # file present = listen for the phone's beacon (off by default)
AUTOLOCK_ON_FLAG = CONF / "autolock-on"       # file present = lock when the phone walks away (off by default)
PRESENCE = None                              # the running ecoz_presence.Presence, while enabled
FOCUS = None                                 # the running ecoz_focus.FocusService (phone quiet, DND sync)
PLACES = None                                # ecoz_places.Places: Home / Trusted / Public by Wi-Fi network
LOOP_HOOKS = []                              # called with the GLib context of the service's signal loop
CONNECT_HOOKS = []                           # called when a phone connects its event stream
DISCONNECT_HOOKS = []                        # called when the last phone connection closes
MOMENT_FEATURES = {}                         # features that follow MOMENTS (see ecoz_moments), once started
FEATURE_REQUESTS = {}                        # path -> handler(request) for feature modules that read the body themselves
NOTIFICATION_HOOKS = []                      # objects with action_invoked(id, button) -> bool and closed(id, reason)
STATUS_HOOKS = {}                            # extra /v1/status fields: name -> function()


def autolock_enabled():
    return AUTOLOCK_ON_FLAG.exists()


PAIRED_FLAG = CONF / "paired"               # file present = a phone has connected with the current token
CALLS_OFF_FLAG = CONF / "calls-off"           # file present = don't show incoming phone calls
HOTSPOT_TEST_FLAG = CONF / "hotspot-test"     # holds the time until which to pretend to be offline (for testing)
HOTSPOT_ON_FLAG = CONF / "hotspot-on"         # file present = call for a hotspot when offline (off by default)
NETWORK = None                               # the running ecoz_network.NetworkWatch


def proximity_enabled():
    # anything that needs to know where the phone is also needs the beacon listener
    return (PROXIMITY_ON_FLAG.exists() or autolock_enabled() or (CONF / "unlock-on").exists()
            or (CONF / "reverse-hotspot-on").exists())


def clip_sync_enabled():
    return not CLIP_OFF_FLAG.exists()


def remember_clip(text):
    global _last_clip
    with _clip_lock:
        _last_clip = text


def watch_clipboard():
    """Push every local clipboard change to the phone (laptop -> phone half of the sync)."""
    def on_clip_changed(text):
        global _last_clip
        with _clip_lock:
            if text == _last_clip:
                return
            _last_clip = text
        HUB.publish({"type": "clip", "value": text}, queue_offline=False)

    import ecoz_clipimage
    get_desktop().watch_clipboard(on_clip_changed, clip_sync_enabled, max_body=MAX_BODY,
                                  on_image=lambda png: clip_images().laptop_copied(png),
                                  max_image=ecoz_clipimage.MAX_IMAGE)


_CLIP_IMAGES = None


def clip_images():
    """Images on the clipboard, both ways (ecoz_clipimage), made on first use."""
    global _CLIP_IMAGES
    if _CLIP_IMAGES is None:
        import ecoz_clipimage
        _CLIP_IMAGES = ecoz_clipimage.ClipImages(CONF, CACHE.parent / "clipboard", OUTBOX, HUB.publish,
                                                   get_desktop(), notify)
    return _CLIP_IMAGES


class Hub:
    """Fan-out of laptop->phone events with acknowledgement and retry.

    TCP can't tell us a phone has gone until a later write fails, so every event carries
    an id; the phone acks it, and anything unacked after RETRY seconds is sent again.
    The phone drops duplicates by id.
    """
    TTL = 600     # seconds an event stays deliverable
    RETRY = 4     # seconds to wait for an ack before re-sending
    MAX_PENDING = 20

    CLOSE = object()  # put on a listener's queue to end its stream

    def __init__(self):
        self._lock = threading.Lock()
        self._listeners = set()
        self._addresses = {}  # listener queue -> the phone's address
        self._pending = []   # events waiting for a phone to connect
        self._inflight = {}  # id -> (sent_at, event)
        self._unacked = threading.Event()  # set while _inflight holds anything: the reaper sleeps otherwise

    def subscribe(self, address=None):
        q = queue.Queue()
        with self._lock:
            self._listeners.add(q)
            self._addresses[q] = address
            queued, self._pending = self._pending, []
        for event in queued:
            self._deliver(event)
        ecoz_statusbar.FEED.changed()
        if FOCUS is not None:
            FOCUS.phone_connected()  # the phone starts fresh: tell it whether to be quiet
        for hook in CONNECT_HOOKS:
            hook()
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._listeners.discard(q)
            self._addresses.pop(q, None)
        ecoz_statusbar.FEED.changed()
        if FOCUS is not None:
            FOCUS.phone_disconnected()
        if not self.connected():
            for hook in DISCONNECT_HOOKS:
                hook()

    def connected(self):
        with self._lock:
            return bool(self._listeners)

    def address(self):
        """The address of the most recently connected phone, or None."""
        with self._lock:
            return next(reversed(self._addresses.values()), None) if self._addresses else None

    def close_all(self):
        with self._lock:
            for q in self._listeners:
                q.put(self.CLOSE)

    def publish(self, event, queue_offline=True):
        event = {**event, "id": secrets.token_hex(6), "ts": time.time(), "queue": queue_offline}
        return self._deliver(event)

    def ack(self, event_id):
        with self._lock:
            self._inflight.pop(event_id, None)
            if not self._inflight:
                self._unacked.clear()

    def wait_for_unacked(self):
        """Block until some event is waiting for its ack."""
        self._unacked.wait()

    def reap(self):
        """Re-send events the phone never confirmed."""
        now = time.time()
        with self._lock:
            stale = [e for sent, e in self._inflight.values() if now - sent > self.RETRY]
            for e in stale:
                del self._inflight[e["id"]]
            if not self._inflight:
                self._unacked.clear()
        for e in stale:
            if e.get("type") not in ("clip", "unlock-challenge", "sms-req", "call"):  # stale by the next retry
                self._deliver(e)

    def _deliver(self, event):
        with self._lock:
            if time.time() - event["ts"] > self.TTL:
                return "expired"
            if self._listeners:
                self._inflight[event["id"]] = (time.time(), event)
                self._unacked.set()
                for q in self._listeners:
                    q.put(event)
                return "delivered"
            if not event.get("queue", True):
                return "dropped"  # e.g. clipboard changes: stale by the time a phone reconnects
            self._pending.append(event)
            del self._pending[:-self.MAX_PENDING]
            return "queued"


HUB = Hub()

import ecoz_battery  # noqa: E402  (stdlib only until UPower is watched)
import ecoz_sleep  # noqa: E402  (tell the phone before the laptop suspends)
SLEEP = ecoz_sleep.SleepNotice(HUB.publish, HUB.close_all, HUB.connected)
LOOP_HOOKS.append(SLEEP.start)
BATTERY = ecoz_battery.Battery(CONF, publish=lambda e: HUB.publish(e, queue_offline=False),
                                 notify=lambda title, body: notify(title, body))
import ecoz_media  # noqa: E402
MEDIA = ecoz_media.MediaPauser(CONF)
import ecoz_moments  # noqa: E402  (stdlib only; its features are imported when the signal loop starts)
MOMENTS = ecoz_moments.Moments()


class SmsRelay:
    """Asks the phone for texts and waits for its answer.

    The laptop's windows talk to the local service; the service forwards each request to the phone
    over the event stream and hands back whatever the phone posts to /v1/sms/response. Nothing is
    stored here: the phone holds the messages, and a request nobody answers just times out.
    """
    TIMEOUT = 15

    def __init__(self):
        self._lock = threading.Lock()
        self._waiting = {}  # request id -> [event, reply]

    def ask(self, request):
        request_id = secrets.token_hex(6)
        slot = [threading.Event(), None]
        with self._lock:
            self._waiting[request_id] = slot
        try:
            status = HUB.publish({"type": "sms-req", "value": json.dumps({**request, "id": request_id})},
                                 queue_offline=False)
            if status != "delivered":
                return {"ok": False, "error": "The phone isn't connected."}
            if not slot[0].wait(self.TIMEOUT):
                return {"ok": False, "error": "The phone didn't answer."}
            return slot[1]
        finally:
            with self._lock:
                self._waiting.pop(request_id, None)

    def answer(self, request_id, reply):
        with self._lock:
            slot = self._waiting.get(request_id)
        if slot is None:
            return False
        slot[1] = reply
        slot[0].set()
        return True


SMS = SmsRelay()


# --- file transfer -----------------------------------------------------------------
RECEIVE_DIR_FILE = CONF / "receive-dir"   # holds the folder chosen by the user; absent = the default


def default_receive_dir():
    """A "phone" folder inside the XDG download folder."""
    try:
        found = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        found = ""
    downloads = Path(found) if found and found != str(Path.home()) else Path.home() / "Downloads"
    return downloads / "phone"


def receive_dir():
    """Where files from the phone land: the user's choice if they made one, else Downloads/phone."""
    override = os.environ.get("ECOZ_RECEIVE_DIR")
    if override:
        return Path(override)
    try:
        chosen = RECEIVE_DIR_FILE.read_text().strip()
    except OSError:
        chosen = ""
    if chosen:
        path = Path(chosen).expanduser()
        if path.is_absolute():
            return path
    return default_receive_dir()


def open_path(path, show_in_folder=False):
    """Open a file (or reveal it in the file manager) without tying it to this service's lifetime."""
    path = str(path)
    if show_in_folder and subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
             "--object-path", "/org/freedesktop/FileManager1", "--method", "org.freedesktop.FileManager1.ShowItems",
             f"['file://{quote(path)}']", ""], capture_output=True, timeout=5).returncode == 0:
        return
    target = str(Path(path).parent) if show_in_folder else path
    subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--property=KillMode=process", "xdg-open", target],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def safe_filename(raw):
    """A file name from the other device, reduced to a plain base name that is safe to create."""
    name = unquote(raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"|?*').strip(" .")
    if not name or name in (".", ".."):
        return "file"
    if len(name) > 200:  # keep the extension when shortening
        stem, dot, ext = name.rpartition(".")
        name = stem[:200 - len(ext) - 1] + "." + ext if dot and 0 < len(ext) <= 12 else name[:200]
    return name


def unique_path(directory, name):
    """directory/name, or 'name (1).ext', 'name (2).ext'... if that already exists."""
    candidate = directory / name
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    else:
        ext = "." + ext
    n = 1
    while candidate.exists():
        candidate = directory / f"{stem} ({n}){ext}"
        n += 1
    return candidate


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def log_speed(verb, nbytes, seconds):
    """One line per transfer in the journal: size and throughput, never names."""
    if nbytes >= 1 << 20 and seconds > 0:
        print(f"{verb} {human_size(nbytes)} in {seconds:.1f}s = {nbytes / seconds / (1 << 20):.1f} MB/s",
              file=sys.stderr, flush=True)


class TransferLog:
    """The last few transfers in both directions, for the desktop app. Memory only, never written to disk."""

    def __init__(self, limit=20):
        self._lock = threading.Lock()
        self._limit = limit
        self._items = {}  # key -> transfer, oldest first
        self.on_done = []  # called with the direction when a transfer finishes (the daily stats)

    def record(self, key, direction, name, size, state):
        with self._lock:
            self._items.pop(key, None)
            self._items[key] = {"direction": direction, "name": name, "size": size, "state": state,
                                "time": time.time()}
            while len(self._items) > self._limit:
                self._items.pop(next(iter(self._items)))

    def update(self, key, state):
        direction = None
        with self._lock:
            if key in self._items:
                self._items[key] = {**self._items[key], "state": state, "time": time.time()}
                direction = self._items[key]["direction"] if state == "done" else None
        for fn in self.on_done if direction else ():
            fn(direction)

    def snapshot(self):
        with self._lock:
            return [dict(t) for t in reversed(self._items.values())]


TRANSFERS = TransferLog()


class Outbox:
    """Files the laptop has offered to the phone, served only to the authenticated phone."""
    TTL = 7200  # an offer expires after two hours

    def __init__(self):
        self._lock = threading.Lock()
        self._files = {}  # id -> {"path", "name", "size", "expires"}

    def add(self, path, quiet=False):
        """quiet: no "Sent to phone" notification (a copied image, not a file the user sent)."""
        real = os.path.realpath(os.path.expanduser(path))
        if not (os.path.isfile(real) and os.access(real, os.R_OK)):
            raise ValueError("not a readable file")
        # the name you picked, not the symlink target's
        info = {"path": real, "name": safe_filename(os.path.basename(os.path.abspath(os.path.expanduser(path)))),
                "size": os.path.getsize(real), "quiet": quiet,
                "expires": time.time() + self.TTL}
        file_id = secrets.token_urlsafe(16)
        with self._lock:
            now = time.time()
            for stale in [k for k, v in self._files.items() if v["expires"] < now]:
                del self._files[stale]
            self._files[file_id] = info
        return file_id, info

    def get(self, file_id):
        with self._lock:
            info = self._files.get(file_id)
            return info if info and info["expires"] > time.time() else None

    def done(self, file_id):
        with self._lock:
            self._files.pop(file_id, None)


OUTBOX = Outbox()


class Offers:
    """Files the phone wants to send. Nothing is written until the laptop says yes.

    The phone first describes what it wants to send (names and sizes). If confirmation is on,
    a notification with Accept / Decline is shown and the request waits for the answer. Each
    accepted file gets a one-time ticket that the upload must present, so an upload nobody
    approved is refused.
    """
    ASK_SECONDS = float(os.environ.get("ECOZ_ASK_SECONDS", "120"))
    TICKET_SECONDS = 600

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}  # desktop notification id -> offer
        self._tickets = {}  # ticket -> {"name", "size", "expires", "offer"}

    # -- creating and answering an offer
    def request(self, files):
        """Blocks until the offer is answered. Returns the list of tickets if accepted, else None."""
        offer = {"files": files, "event": threading.Event(), "accepted": False, "desktop_id": None,
                 "left": len(files), "done": 0, "failed": 0, "saved": [], "bytes": 0,
                 "total": sum(f["size"] for f in files), "progress": None}
        if confirm_incoming():
            self._ask(offer)
            offer["event"].wait(self.ASK_SECONDS)
            self._close_prompt(offer)
            if not offer["accepted"]:
                for f in files:
                    TRANSFERS.record(secrets.token_hex(6), "from-phone", f["name"], f["size"], "declined")
                return None
        return self._issue_tickets(offer)

    def _ask(self, offer):
        from gi.repository import GLib
        files = offer["files"]
        total = sum(f["size"] for f in files)
        if len(files) == 1:
            summary, body = "Phone wants to send you a file", f"{files[0]['name']}  ({human_size(total)})"
        else:
            shown = ", ".join(f["name"] for f in files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
            summary, body = f"Phone wants to send you {len(files)} files", f"{shown}  ({human_size(total)} in total)"
        body += f"\nSaves to {receive_dir()}"
        try:
            reply = PHONE_NOTIFICATIONS._call(
                "Notify",
                ("ecoz", 0, "document-send-symbolic", GLib.markup_escape_text(summary), GLib.markup_escape_text(body),
                 ["accept", "Accept", "decline", "Decline"],
                 # critical so it shows even in Do Not Disturb; resident so clicking the banner doesn't dismiss
                 # it (which counts as "no"); we close it ourselves when answered
                 {"urgency": GLib.Variant("y", 2), "resident": GLib.Variant("b", True)}, 0),
                "(susssasa{sv}i)", "(u)")
        except Exception as e:  # no notification service: refuse rather than accept unseen
            print(f"could not ask about an incoming file: {e}", file=sys.stderr, flush=True)
            offer["event"].set()
            return
        with self._lock:
            offer["desktop_id"] = reply.unpack()[0]
            self._pending[offer["desktop_id"]] = offer

    def _close_prompt(self, offer):
        desktop_id = offer["desktop_id"]
        with self._lock:
            self._pending.pop(desktop_id, None)
        if desktop_id:
            try:
                PHONE_NOTIFICATIONS._call("CloseNotification", (desktop_id,), "(u)", None)
            except Exception:
                pass

    def action_invoked(self, desktop_id, button_id):
        """Accept/Decline pressed. Returns True if this notification was one of our prompts."""
        with self._lock:
            offer = self._pending.get(desktop_id)
        if offer is None:
            return False
        offer["accepted"] = button_id == "accept"
        offer["event"].set()
        return True

    def closed(self, desktop_id, reason):
        """The prompt was swiped away (reason 2): that counts as a no."""
        with self._lock:
            offer = self._pending.get(desktop_id)
        if offer is not None and reason == 2:
            offer["accepted"] = False
            offer["event"].set()

    # -- tickets
    def _issue_tickets(self, offer):
        tickets = []
        with self._lock:
            now = time.time()
            for stale in [t for t, v in self._tickets.items() if v["expires"] < now]:
                del self._tickets[stale]
            for f in offer["files"]:
                ticket = secrets.token_urlsafe(16)
                self._tickets[ticket] = {"name": f["name"], "size": f["size"], "ticket": ticket,
                                         "expires": now + self.TICKET_SECONDS, "offer": offer}
                TRANSFERS.record(ticket, "from-phone", f["name"], f["size"], "receiving")
                tickets.append(ticket)
        return tickets

    def redeem(self, ticket):
        """One-time use. Returns {"name", "size", "offer"} or None."""
        with self._lock:
            info = self._tickets.pop(ticket, None)
        return info if info and info["expires"] > time.time() else None

    def finished(self, info, ok, saved=None):
        """Called after each file; one summary notification when the whole offer is done."""
        offer = info["offer"]
        TRANSFERS.update(info.get("ticket"), "done" if ok else "failed")
        with self._lock:
            offer["left"] -= 1
            offer["done" if ok else "failed"] += 1
            if ok and saved is not None:
                offer["saved"].append(str(saved))
            last = offer["left"] == 0
            done, failed = offer["done"], offer["failed"]
        if not last:
            return
        if offer["progress"] is not None:
            offer["progress"].close()
        files, saved_paths = offer["files"], offer["saved"]
        if len(files) == 1 and done == 1:
            RECEIPTS.show("Received from phone", f"{files[0]['name']}  ({human_size(files[0]['size'])})", saved_paths)
        elif done:
            RECEIPTS.show("Received from phone",
                          f"{done} file{'s' if done != 1 else ''}" + (f", {failed} failed" if failed else ""), saved_paths)
        elif failed:
            notify("Couldn't receive the file", "The transfer did not finish.")


class Progress:
    """The small window with a bar that shows a file arriving. A separate process, fed over a pipe."""

    def __init__(self, total):
        self._total, self._proc = total, None
        self._last = 0.0

    def update(self, name, done, force=False):
        now = time.monotonic()
        if not force and now - self._last < 0.15:
            return
        self._last = now
        if self._proc is None:
            if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
                return
            self._proc = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).with_name("ecoz_progress.py")), str(self._total)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self._write({"name": name, "done": done})

    def close(self, failed=False):
        self._write({"end": True, "failed": failed})
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _write(self, message):
        if self._proc is None or self._proc.stdin is None:
            return
        try:
            self._proc.stdin.write((json.dumps(message) + "\n").encode())
            self._proc.stdin.flush()
        except (OSError, ValueError):
            self._proc = None  # the window was closed: carry on receiving without it


OFFERS = Offers()


class Receipts:
    """The "received" notification, with buttons to open the file or show it in the file manager."""

    def __init__(self):
        self._lock = threading.Lock()
        self._paths = {}  # desktop notification id -> saved paths

    def show(self, summary, body, paths):
        from gi.repository import GLib
        buttons = []
        if len(paths) == 1:
            buttons += ["open", "Open"]
        if paths:
            buttons += ["folder", "Show in Folder"]
        try:
            reply = PHONE_NOTIFICATIONS._call(
                "Notify", ("ecoz", 0, "folder-download-symbolic", GLib.markup_escape_text(summary),
                           GLib.markup_escape_text(body), buttons, {}, -1),
                "(susssasa{sv}i)", "(u)")
        except Exception as e:
            print(f"receipt notification failed: {e}", file=sys.stderr, flush=True)
            return
        with self._lock:
            self._paths[reply.unpack()[0]] = list(paths)
            if len(self._paths) > 50:
                self._paths.pop(next(iter(self._paths)))

    def action_invoked(self, desktop_id, button_id):
        with self._lock:
            paths = self._paths.get(desktop_id)
        if not paths or button_id not in ("open", "folder"):
            return False
        open_path(paths[0], show_in_folder=(button_id == "folder"))
        return True


RECEIPTS = Receipts()


class Prompts:
    """A one-off Accept / Decline question shown as a (critical) desktop notification."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}  # desktop notification id -> {"event", "accepted"}

    def ask(self, summary, body, seconds=120):
        """Blocks until answered. Unanswered, dismissed or undeliverable counts as no."""
        from gi.repository import GLib
        prompt = {"event": threading.Event(), "accepted": False}
        try:
            reply = PHONE_NOTIFICATIONS._call(
                "Notify",
                ("ecoz", 0, "dialog-question-symbolic", GLib.markup_escape_text(summary), GLib.markup_escape_text(body),
                 ["accept", "Accept", "decline", "Decline"], {"urgency": GLib.Variant("y", 2)}, 0),
                "(susssasa{sv}i)", "(u)")
        except Exception as e:
            print(f"could not show a question: {e}", file=sys.stderr, flush=True)
            return False
        desktop_id = reply.unpack()[0]
        with self._lock:
            self._pending[desktop_id] = prompt
        prompt["event"].wait(seconds)
        with self._lock:
            self._pending.pop(desktop_id, None)
        try:
            PHONE_NOTIFICATIONS._call("CloseNotification", (desktop_id,), "(u)", None)
        except Exception:
            pass
        return prompt["accepted"]

    def action_invoked(self, desktop_id, button_id):
        with self._lock:
            prompt = self._pending.get(desktop_id)
        if prompt is None:
            return False
        prompt["accepted"] = button_id == "accept"
        prompt["event"].set()
        return True

    def closed(self, desktop_id, reason):
        with self._lock:
            prompt = self._pending.get(desktop_id)
        if prompt is not None and reason == 2:  # swiped away: no
            prompt["accepted"] = False
            prompt["event"].set()


PROMPTS = Prompts()
UNLOCKER = None   # the running ecoz_unlock.Unlocker


# --- phone notifications mirrored onto the laptop -------------------------------------
MAX_FIELD = 500


def gmail_url(title, _text, subtext):
    """Gmail on the web, on the account the notification belongs to.

    Gmail's notification title is the sender (or "3 new messages") and its subtext is the
    account address. A search for recent mail from that sender lands on the message; when the
    title isn't a sender, the unread view does.
    """
    account = subtext if re.fullmatch(r"[^@\s]+@[^@\s]+", subtext or "") else None
    sender = (title or "").replace('"', "").strip()
    if sender.lower() == "me":  # Gmail names you "me" on mail you sent yourself; from:me is its own-account search
        query = "from:me newer_than:3d"
    elif sender and not re.match(r"\d+ new", sender):
        query = f'from:"{sender}" newer_than:3d'
    else:
        query = "is:unread"
    base = "https://mail.google.com/mail/" + (f"?authuser={quote(account)}" if account else "u/0/")
    return f"{base}#search/{quote(query, safe='')}"


# Apps whose "Reply" button only opens the phone app (no reply box): open the web app instead.
WEB_REPLY = {"com.google.android.gm": gmail_url}


def title_case(label):
    """'MARK AS READ' / 'mark as read' -> 'Mark As Read'. Words with digits are left alone."""
    return " ".join(w if any(c.isdigit() for c in w) else w[:1].upper() + w[1:].lower()
                    for w in label.split())


class PhoneNotifications:
    """Shows phone notifications through the desktop's notification service."""
    MAX_LISTED = 50  # the desktop app's Notifications tab: the newest ones still on the phone

    def __init__(self):
        self._lock = threading.Lock()
        self._listed = {}  # phone key -> what the app shows, oldest first. Memory only.
        self.version = 0   # bumped on every change, so the app re-reads the list only when it changed
        self._ids = {}  # phone notification key -> desktop notification id
        self._actions = {}  # desktop id -> (phone key, title, routes, app, text, image path)
        self._tokens = {}  # desktop id -> Wayland activation token for the click in progress

    @staticmethod
    def save_image(encoded):
        """Decode a base64 image from the phone into the cache; returns its path or None.

        Only genuine PNG/JPEG data is accepted, and the file name comes from a hash of the
        content, so nothing the phone sends can choose a path or write anything else.
        """
        if not isinstance(encoded, str) or not encoded:
            return None
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            return None
        if not data or len(data) > MAX_IMAGE:
            return None
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            ext = "png"
        elif data.startswith(b"\xff\xd8\xff"):
            ext = "jpg"
        else:
            return None
        CACHE.mkdir(parents=True, exist_ok=True)
        os.chmod(CACHE, 0o700)
        path = CACHE / f"{hashlib.sha256(data).hexdigest()[:32]}.{ext}"
        if not path.exists():
            path.write_bytes(data)
            os.chmod(path, 0o600)
            PhoneNotifications._prune()
        return str(path)

    @staticmethod
    def _prune(keep=300):
        files = sorted(CACHE.iterdir(), key=lambda f: f.stat().st_mtime)
        for old in files[:-keep]:
            old.unlink(missing_ok=True)

    def _bus(self):
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        return Gio.bus_get_sync(Gio.BusType.SESSION)

    def _call(self, method, args, fmt, reply):
        from gi.repository import Gio, GLib
        return self._bus().call_sync(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications", method, GLib.Variant(fmt, args),
            GLib.VariantType(reply) if reply else None, Gio.DBusCallFlags.NONE, 3000, None)

    def show(self, key, app, title, text, app_icon=None, image=None, actions=(), package="", subtext=""):
        from gi.repository import GLib
        # a public place: the banner shows no content (the app's own list still does; you open it yourself)
        hidden = PLACES is not None and PLACES.hide_content()
        with self._lock:
            replaces = self._ids.get(key, 0)
        hints = {"image-path": GLib.Variant("s", image)} if image and not hidden else {}
        # GNOME draws a few buttons: put Reply first, keep the rest in the phone's order.
        usable = sorted((a for a in actions if isinstance(a, dict) and a.get("title")),
                        key=lambda a: not a.get("reply"))[:3]
        buttons, routes = [], {}
        for a in usable:
            button_id = f"a{int(a['index'])}"
            buttons += [button_id, title_case(str(a["title"]))[:30]]
            web_url = None
            if not a.get("reply") and str(a["title"]).strip().lower() == "reply" and package in WEB_REPLY:
                web_url = WEB_REPLY[package](title, text, subtext)
            routes[button_id] = (int(a["index"]), bool(a.get("reply")), web_url)
        reply = self._call(
            "Notify",
            (app[:80], replaces, app_icon or "phone-symbolic",
             GLib.markup_escape_text(app[:80] if hidden else title[:MAX_FIELD]),
             "New notification" if hidden else GLib.markup_escape_text(text[:MAX_FIELD]), buttons, hints, -1),
            "(susssasa{sv}i)", "(u)")
        with self._lock:
            desktop_id = reply.unpack()[0]
            self._ids[key] = desktop_id
            self._actions[desktop_id] = (key, title, routes, app, text, image or app_icon or "")
            if len(self._actions) > 200:
                self._actions.pop(next(iter(self._actions)))
            if len(self._ids) > 200:  # bounded: forget the oldest entries
                self._ids.pop(next(iter(self._ids)))
            self._listed.pop(key, None)
            self._listed[key] = {
                "key": key, "app": app[:80], "title": title[:MAX_FIELD], "text": text[:MAX_FIELD],
                "time": time.time(), "icon": app_icon or "", "image": image or "",
                "actions": [{"index": int(a["index"]), "title": title_case(str(a["title"]))[:30],
                             "reply": bool(a.get("reply"))}
                            for a in actions if isinstance(a, dict) and a.get("title")][:5]}
            while len(self._listed) > self.MAX_LISTED:
                self._listed.pop(next(iter(self._listed)))
            self.version += 1

    def listed(self):
        """The mirrored notifications still on the phone, newest first."""
        with self._lock:
            return [dict(n) for n in reversed(self._listed.values())]

    def remember_token(self, desktop_id, token):
        with self._lock:
            self._tokens[desktop_id] = token
            if len(self._tokens) > 50:
                self._tokens.pop(next(iter(self._tokens)))

    def action_invoked(self, desktop_id, button_id):
        """A button on one of our notifications was pressed: reply window or straight to the phone."""
        with self._lock:
            entry = self._actions.get(desktop_id)
            token = self._tokens.pop(desktop_id, None)
        route = entry[2].get(button_id) if entry else None
        if entry is None and re.fullmatch(r"a\d", button_id):
            # One of our buttons on a notification shown before the service last restarted:
            # the link to the phone's notification is gone, so say so instead of doing nothing.
            print(f"action pressed on an unknown notification id={desktop_id}", file=sys.stderr, flush=True)
            notify("That notification is out of date", "Reply to the newest one instead.")
        if not route:
            return
        print(f"action pressed: button={button_id} reply={route[1]} web={bool(route[2])}", file=sys.stderr, flush=True)
        key, title, _, app, text, picture = entry
        index, is_reply, web_url = route
        if web_url:  # the phone's Reply only opens the phone app; open the web app here instead
            open_in_browser(web_url, token)
        elif is_reply:  # needs text: ask for it
            subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).with_name("ecoz_reply.py")),
                 key, str(index), title, app, text, picture],
                stdin=subprocess.DEVNULL, start_new_session=True)
        else:
            HUB.publish({"type": "notif-action", "value": json.dumps({"key": key, "index": index})},
                        queue_offline=False)

    def dismiss(self, key):
        """Gone on the phone, or hidden from the laptop: off the screen and out of the list."""
        with self._lock:
            desktop_id = self._ids.pop(key, None)
            self._actions.pop(desktop_id, None)
            if self._listed.pop(key, None) is not None:
                self.version += 1
        if desktop_id:
            self._call("CloseNotification", (desktop_id,), "(u)", None)


PHONE_NOTIFICATIONS = PhoneNotifications()

import ecoz_remote  # noqa: E402
REMOTE = ecoz_remote.MediaRemote(CONF, HUB.publish, PhoneNotifications.save_image, HUB.connected)  # media remote, both ways
LOOP_HOOKS.append(REMOTE.loop_hook)


def _now_playing():
    """For the app's Home page: what plays on the laptop (or, failing that, the phone). Cheap: in-memory state."""
    try:
        now = REMOTE.laptop.snapshot(with_art=False)
        if now.get("status") == "Playing" and now.get("title"):
            return {k: now.get(k, "") for k in ("title", "artist", "app")}
        phone = REMOTE.phone.state
        if phone and phone.get("title"):
            return {"title": phone["title"], "artist": phone.get("artist", ""), "app": phone.get("app") or "Phone"}
    except Exception:
        pass
    return None


STATUS_HOOKS["now_playing"] = _now_playing
DISCONNECT_HOOKS.append(REMOTE.phone_disconnected)
import ecoz_live  # noqa: E402
LIVE = ecoz_live.LiveItems(CONF, PHONE_NOTIFICATIONS._call,  # the phone's ongoing notifications, live
                             hidden=lambda: PLACES is not None and PLACES.hide_content())
DISCONNECT_HOOKS.append(LIVE.phone_disconnected)

import ecoz_ring  # noqa: E402
RING = ecoz_ring.LaptopRing(PHONE_NOTIFICATIONS)  # find my laptop


class CallNotice:
    """The desktop notification for the phone's current call: Answer / Decline while it rings, Hang up during it.

    There is only ever one: it is replaced as the call moves from ringing to active, and closed when it ends.
    Pressing a button sends the command to the phone, which does the real work.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._id = 0
        self._state = None
        self._who = ("", "")

    def snapshot(self):
        """The current call for the desktop app, or None."""
        with self._lock:
            return {"state": self._state, "number": self._who[0], "name": self._who[1]} if self._state else None

    def update(self, state, number, name):
        from gi.repository import GLib
        if state == "ended":
            return self.close()
        who = name or number or "Unknown number"
        if state == "ringing":
            summary, buttons = "Incoming call", ["answer", "Answer", "decline", "Decline"]
        elif state == "active":
            summary, buttons = "On a call", ["hangup", "Hang up"]
        else:
            return
        if state == "ringing" and number and FOCUS is not None and FOCUS.in_meeting():
            buttons += ["meeting-reply", "Reply: In a Meeting"]  # see ecoz_meeting
        with self._lock:
            replaces = self._id
            reply = PHONE_NOTIFICATIONS._call(
                "Notify",
                ("ecoz", replaces, "call-start-symbolic", GLib.markup_escape_text(summary), GLib.markup_escape_text(who),
                 buttons, {"urgency": GLib.Variant("y", 2), "resident": GLib.Variant("b", True)}, 0),
                "(susssasa{sv}i)", "(u)")
            self._id = reply.unpack()[0]
            self._state = state
            self._who = (number, name)

    def close(self):
        with self._lock:
            old, self._id, self._state, self._who = self._id, 0, None, ("", "")
        if old:
            try:
                PHONE_NOTIFICATIONS._call("CloseNotification", (old,), "(u)", None)
            except Exception:
                pass

    def action_invoked(self, desktop_id, button_id):
        with self._lock:
            mine = desktop_id == self._id and self._id != 0
        if not mine or button_id not in ("answer", "decline", "hangup", "meeting-reply"):
            return False
        action = "decline" if button_id == "meeting-reply" else button_id
        HUB.publish({"type": "call", "value": json.dumps({"action": action})}, queue_offline=False)
        if button_id == "meeting-reply":
            import ecoz_meeting
            threading.Thread(target=ecoz_meeting.reply_busy, args=(SMS, self._who[0]), daemon=True).start()
        return True


CALLS = CallNotice()
_CODES = None

import ecoz_hooks  # noqa: E402  (stdlib only until an event needs D-Bus)
EVENTS = ecoz_hooks.PhoneEvents(CONF, log=lambda msg: print(msg, file=sys.stderr, flush=True))
EVENTS.listeners.append(ecoz_statusbar.FEED.changed)
import ecoz_secrets  # noqa: E402  (lock the password manager and keys when the phone walks away)
SECRETS = ecoz_secrets.SecretsGuard(CONF, idle_seconds=lambda: get_desktop().idle_seconds(),
                                      log=lambda msg: print(msg, file=sys.stderr, flush=True))
EVENTS.listeners.append(SECRETS.on_event)
import ecoz_handoff  # noqa: E402  (continue on the phone when you walk away; off by default)
EVENTS.listeners.append(ecoz_handoff.Handoff(CONF, HUB.publish, idle_seconds=lambda: get_desktop().idle_seconds(),
                                               log=lambda msg: print(msg, file=sys.stderr, flush=True)).on_event)


def login_codes():
    """The login-code handler (ecoz_codes), made on first use."""
    global _CODES
    if _CODES is None:
        import ecoz_codes
        _CODES = ecoz_codes.LoginCodes(CONF, PHONE_NOTIFICATIONS._call, get_desktop(), remember_clip)
    return _CODES


def watch_notification_actions():
    """Route button presses on mirrored notifications back to the phone."""
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib
    except ImportError:
        return

    def run():
        context = GLib.MainContext()
        context.push_thread_default()
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def on_signal(_bus, _sender, _path, _iface, _signal, params):
            desktop_id, button_id = params.unpack()
            if not (OFFERS.action_invoked(desktop_id, button_id) or PROMPTS.action_invoked(desktop_id, button_id)
                    or CALLS.action_invoked(desktop_id, button_id) or RING.action_invoked(desktop_id, button_id)
                    or login_codes().action_invoked(desktop_id, button_id)
                    or MOMENTS.action_invoked(desktop_id, button_id)
                    or any(hook.action_invoked(desktop_id, button_id) for hook in NOTIFICATION_HOOKS)
                    or RECEIPTS.action_invoked(desktop_id, button_id)):
                PHONE_NOTIFICATIONS.action_invoked(desktop_id, button_id)  # a mirrored phone notification

        def on_closed(_bus, _sender, _path, _iface, _signal, params):
            desktop_id, reason = params.unpack()
            OFFERS.closed(desktop_id, reason)
            PROMPTS.closed(desktop_id, reason)
            RING.closed(desktop_id, reason)
            login_codes().closed(desktop_id)
            LIVE.closed(desktop_id, reason)
            for hook in NOTIFICATION_HOOKS:
                hook.closed(desktop_id, reason)

        def on_token(_bus, _sender, _path, _iface, _signal, params):
            desktop_id, token = params.unpack()  # arrives just before ActionInvoked for the same click
            PHONE_NOTIFICATIONS.remember_token(desktop_id, token)

        for signal, handler in (("ActivationToken", on_token), ("ActionInvoked", on_signal),
                                ("NotificationClosed", on_closed)):
            bus.signal_subscribe(
                "org.freedesktop.Notifications", "org.freedesktop.Notifications", signal,
                "/org/freedesktop/Notifications", None, Gio.DBusSignalFlags.NONE, handler)
        BATTERY.watch_laptop()  # UPower's signals arrive on this same loop
        for hook in LOOP_HOOKS:  # other features' signal watchers share this loop instead of a thread each
            try:
                hook(context)
            except Exception as e:
                print(f"{getattr(hook, '__name__', hook)} failed: {e}", file=sys.stderr, flush=True)
        GLib.MainLoop(context).run()

    threading.Thread(target=run, daemon=True, name="notification-actions").start()


PHONE_NUMBER = re.compile(r"[+0-9][0-9 ()\-]{2,24}")


def check_item(kind, value, allowed=("url", "text")):
    """Return an error string, or None if the item is safe to act on."""
    if kind not in allowed:
        return "unknown type"
    if kind == "code" and not 0 < len(value) <= 300:
        return "bad login code"
    if kind == "wifi":
        import ecoz_wifi
        error = ecoz_wifi.check(value)
        if error:
            return error
    if kind == "wifi-result" and not 0 < len(value) <= 300:
        return "bad Wi-Fi answer"
    if kind == "clip" and not value:
        return "empty clipboard"
    if kind == "ring" and value not in ("start", "stop"):
        return "bad ring command"
    if kind == "files":
        try:
            paths = json.loads(value)
            ok = (isinstance(paths, list) and 0 < len(paths) <= 50
                  and all(isinstance(x, str) and 0 < len(x) <= 4096 and "\0" not in x for x in paths))
        except ValueError:
            ok = False
        if not ok:
            return "bad file list"
    if kind == "notif-action":
        try:
            action = json.loads(value)
            ok = (isinstance(action.get("key"), str) and 0 < len(action["key"]) <= 300
                  and isinstance(action.get("index"), int) and 0 <= action["index"] < 10
                  and len(str(action.get("text", ""))) <= 2000)
        except (ValueError, AttributeError):
            ok = False
        if not ok:
            return "bad notification action"
    if kind == "call":
        try:
            command = json.loads(value)
            ok = (command.get("action") in ("answer", "decline", "hangup", "dial")
                  and (command["action"] != "dial" or PHONE_NUMBER.fullmatch(str(command.get("number", "")))))
        except (ValueError, AttributeError):
            ok = False
        if not ok:
            return "bad call command"
    if kind in ("notify", "timer"):
        import ecoz_tasks
        return ecoz_tasks.check(kind, value)
    if kind == "url":
        parts = urlparse(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return "only http(s) urls"
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "ecoz/0.1"
    token = ""

    def log_message(self, fmt, *args):  # keep journal quiet; never log bodies
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _unlock_register(self):
        """Phone -> laptop: "this is my public key; may it unlock you?" Needs a yes on the unlocked laptop."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            der = base64.b64decode(json.loads(self.rfile.read(length))["public_key"], validate=True)
            if UNLOCKER is None:
                raise ValueError("unlock is not ready")
            import ecoz_lock
            if ecoz_lock.screen_is_locked():
                return self._json(200, {"ok": True, "accepted": False})  # only ever approve while you are at an unlocked laptop
            UNLOCKER._registration_check(der)  # reject a bad key before bothering the user
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        accepted = PROMPTS.ask(
            "Let your phone unlock this laptop?",
            "While your phone is unlocked and right next to the laptop, it will unlock the screen. "
            "Accept only if you just turned this on in the ecoz app.")
        if accepted:
            UNLOCKER.register(der)
            print("unlock: phone registered", file=sys.stderr, flush=True)
        self._json(200, {"ok": True, "accepted": accepted})

    def _unlock_response(self):
        """Phone -> laptop: the signed answer to a challenge."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            nonce, signature = str(msg["nonce"]), str(msg["signature"])
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        result = UNLOCKER.answer(nonce, signature) if UNLOCKER else "unlock is not ready"
        print(f"unlock answer: {result}", file=sys.stderr, flush=True)  # reasons stay in the journal
        self._json(200, {"ok": True, "unlocked": result == "unlocked"})

    def _sms_request(self):
        """Local window -> phone: list threads, read one, or send. Only processes on this laptop may ask."""
        if not self._is_local():
            return self._json(403, {"ok": False, "error": "local only"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            op = msg["op"]
            if op == "threads":
                request = {"op": op}
            elif op == "messages":
                request = {"op": op, "thread_id": int(msg["thread_id"])}
            elif op == "send":
                request = {"op": op, "address": str(msg["address"])[:40], "text": str(msg["text"])[:1600]}
            else:
                raise ValueError("unknown op")
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        reply = SMS.ask(request)
        if op == "send" and reply.get("ok"):
            STATS.bump("texts_sent")
        self._json(200, reply)

    def _sms_response(self):
        """Phone -> laptop: the answer to a text request."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_SMS_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            request_id = str(msg.pop("id"))
        except (ValueError, KeyError, TypeError, AttributeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        self._json(200, {"ok": SMS.answer(request_id, msg)})

    def _sync_notes(self):
        """Phone -> laptop: its whole list of notes; the answer is the merged list it should keep."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_NOTES_BODY:
                raise ValueError("bad length")
            phone_notes = json.loads(self.rfile.read(length))["notes"]
            merged = notes_store().sync(phone_notes)
        except (ValueError, KeyError, TypeError) as e:
            print(f"notes sync refused: {e}", file=sys.stderr, flush=True)
            return self._json(400, {"ok": False, "error": "bad request"})
        except OSError as e:
            print(f"notes sync failed: {e}", file=sys.stderr, flush=True)
            return self._json(500, {"ok": False, "error": "notes folder unavailable"})
        NOTES_STATE["synced_at"] = time.time()
        NOTES_STATE["signature"] = notes_signature()  # what the sync wrote isn't news to the phone
        self._json(200, {"ok": True, "notes": merged})

    def _clip_image(self):
        """Phone -> laptop: a PNG for this clipboard (the body is the image itself)."""
        import ecoz_clipimage
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= ecoz_clipimage.MAX_IMAGE:
                raise ValueError("bad length")
            self.connection.settimeout(FILE_STALL_SECONDS)
            data = self.rfile.read(length)
        except (ValueError, OSError):
            return self._json(400, {"ok": False, "error": "bad request"})
        error = clip_images().from_phone(data)
        self._json(400 if error else 200, {"ok": not error, **({"error": error} if error else {})})
    def _focus_report(self):
        """Phone -> laptop: its owner switched Do Not Disturb on or off."""
        import ecoz_focus
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            on = ecoz_focus.parse_phone_report(self.rfile.read(length))
        except (ValueError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        if FOCUS is not None:
            FOCUS.phone_dnd(on)
        self._json(200, {"ok": True})

    def _hide_notification(self):
        """Local app -> service: take a phone notification off the laptop (it stays on the phone)."""
        if not self._is_local():
            return self._json(403, {"ok": False, "error": "local only"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            key = str(json.loads(self.rfile.read(length))["key"])[:300]
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        try:
            PHONE_NOTIFICATIONS.dismiss(key)
        except Exception:  # the desktop popup may already be gone
            pass
        self._json(200, {"ok": True})

    def _call_state(self):
        """Phone -> laptop: the call is ringing, active, ended, or failed."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            state = str(msg["state"])
            if state not in ("ringing", "active", "ended", "error"):
                raise ValueError("bad state")
            number, name = str(msg.get("number", ""))[:40], str(msg.get("name", ""))[:100]
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        if state != "error":
            MEDIA.on_call_async(state)  # pause music for the call, even when the call itself isn't shown
            MOMENTS.emit("call", state=state, number=number, name=name)  # walk and talk, welcome back
            EVENTS.call_state(state, number, name)  # hooks, D-Bus signals (ecoz_hooks)
        if CALLS_OFF_FLAG.exists():
            return self._json(200, {"ok": True, "shown": False})
        try:
            if state == "error":
                notify("Call didn't go through", str(msg.get("message", ""))[:200])
            else:
                CALLS.update(state, number, name)
        except Exception as e:  # desktop notification service unavailable
            print(f"call notification failed: {e}", file=sys.stderr, flush=True)
            return self._json(502, {"ok": False, "error": "desktop notifications unavailable"})
        self._json(200, {"ok": True, "shown": True})

    def _file_offer(self):
        """Phone -> laptop, step 1: describe the files, wait for the laptop's answer, hand out tickets."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            requested = json.loads(self.rfile.read(length))["files"]
            if not isinstance(requested, list) or not 0 < len(requested) <= 50:
                raise ValueError("bad file list")
            files = [{"name": safe_filename(str(f["name"])), "size": int(f["size"])} for f in requested]
            if any(f["size"] < 0 for f in files):
                raise ValueError("bad size")
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        try:
            # Nothing is created until a file is actually accepted: measure the nearest folder that exists.
            probe = receive_dir()
            while not probe.exists() and probe != probe.parent:
                probe = probe.parent
            if sum(f["size"] for f in files) > shutil.disk_usage(probe).free - MIN_FREE_BYTES:
                return self._json(507, {"ok": False, "error": "not enough disk space"})
        except OSError:
            return self._json(500, {"ok": False, "error": "receive folder unavailable"})
        tickets = OFFERS.request(files)  # may wait while the laptop asks you
        if tickets is None:
            return self._json(200, {"ok": True, "accepted": False})
        self._json(200, {"ok": True, "accepted": True, "tickets": tickets})

    def _receive_file(self):
        """Phone -> laptop, step 2: stream one approved file. Refused without a valid ticket."""
        info = OFFERS.redeem(self.headers.get("X-ecoz-Ticket", ""))
        if info is None:
            return self._json(403, {"ok": False, "error": "no approval for this upload"})
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            OFFERS.finished(info, False)
            return self._json(411, {"ok": False, "error": "length required"})
        if length != info["size"]:  # what was approved is what must arrive
            OFFERS.finished(info, False)
            return self._json(400, {"ok": False, "error": "size differs from the offer"})
        name, folder = info["name"], receive_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            final = unique_path(folder, name)
            part = folder / f".{final.name}.ecoz-part"
            self.connection.settimeout(FILE_STALL_SECONDS)
            remaining = length
            began = time.monotonic()
            offer = info["offer"]
            if offer["progress"] is None and offer["total"] >= PROGRESS_MIN_BYTES:
                offer["progress"] = Progress(offer["total"])
            try:
                with open(part, "wb") as out:
                    while remaining:
                        chunk = self.rfile.read(min(FILE_CHUNK, remaining))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
                        offer["bytes"] += len(chunk)
                        if offer["progress"] is not None:
                            offer["progress"].update(name, offer["bytes"])
                if remaining:
                    raise OSError("connection ended early")
                final = unique_path(folder, name)  # re-check: another transfer may have taken the name
                os.replace(part, final)
            except OSError:
                part.unlink(missing_ok=True)  # never leave a half file behind
                raise
        except OSError as e:
            print(f"receive failed: {e}", file=sys.stderr, flush=True)
            if info["offer"]["progress"] is not None:
                info["offer"]["progress"].close(failed=True)
            OFFERS.finished(info, False)
            return self._json(400, {"ok": False, "error": "transfer failed"})
        log_speed("received", length, time.monotonic() - began)
        OFFERS.finished(info, True, saved=final)
        self._json(200, {"ok": True, "name": final.name})

    def _send_file(self, file_id):
        """Laptop -> phone: serve a file the laptop offered (with Range support for resuming)."""
        info = OUTBOX.get(file_id)
        if not info:
            return self._json(404, {"ok": False, "error": "no such file (expired or already delivered)"})
        size, start = info["size"], 0
        match = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        if match:
            start = int(match.group(1))
            if start >= size:
                return self._json(416, {"ok": False, "error": "range not satisfiable"})
        try:
            with open(info["path"], "rb") as source:
                self.send_response(206 if start else 200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size - start))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.end_headers()
                source.seek(start)
                self.connection.settimeout(FILE_STALL_SECONDS)
                sent = start
                began = time.monotonic()
                while sent < size:
                    chunk = source.read(FILE_CHUNK)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    sent += len(chunk)
        except OSError:
            return  # phone went away; the offer stays so it can retry or resume
        if sent >= size:
            log_speed("sent", size - start, time.monotonic() - began)
            OUTBOX.done(file_id)
            TRANSFERS.update(file_id, "done")
            if not info.get("quiet"):
                notify("Sent to phone", f"{info['name']}  ({human_size(size)})")

    def _authed(self):
        got = self.headers.get("Authorization", "")
        want = f"Bearer {self.token}"
        return hmac.compare_digest(got.encode(), want.encode())

    def _stream_events(self):
        if SLEEP.asleep():  # about to suspend: a new stream would sit there dead for 45 s
            return self._json(503, {"ok": False, "error": "The laptop is going to sleep."})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.flush()
        q = HUB.subscribe(self.client_address[0])
        PAIRED_FLAG.touch(exist_ok=True)
        if NETWORK:
            NETWORK.phone_seen()
        try:
            while True:
                try:
                    event = q.get(timeout=15)
                    if event is Hub.CLOSE:
                        break
                    chunk = f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    chunk = ": keepalive\n\n"
                self.wfile.write(chunk.encode())
                self.wfile.flush()
        except OSError:  # phone went away (includes broken pipe / TLS reset)
            pass
        finally:
            HUB.unsubscribe(q)  # unacked events are re-sent by Hub.reap()

    def do_GET(self):
        if self.path.startswith("/v1/file/"):
            if not self._authed():
                return self._json(401, {"ok": False})
            return self._send_file(self.path[len("/v1/file/"):])
        if self.path in ("/v1/status/bar", "/v1/status/follow"):  # ecoz status (see ecoz_statusbar)
            if not self._authed():
                return self._json(401, {"ok": False})
            if not self._is_local():
                return self._json(403, {"ok": False, "error": "local only"})
            if self.path == "/v1/status/bar":
                return self._json(200, {"ok": True, "bar": statusbar_snapshot()})
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            try:
                ecoz_statusbar.stream(self.wfile, statusbar_snapshot)
            except OSError:  # the bar went away
                pass
            return
        if self.path not in ("/v1/ping", "/v1/events", "/v1/presence", "/v1/status", "/v1/notifications"):
            return self._json(404, {"ok": False})
        if not self._authed():
            return self._json(401, {"ok": False})
        if self.path == "/v1/notifications":
            if not self._is_local():  # the phone's notifications are for this laptop's screen only
                return self._json(403, {"ok": False, "error": "local only"})
            return self._json(200, {"ok": True, "notifications": PHONE_NOTIFICATIONS.listed()})
        if self.path == "/v1/status":
            if not self._is_local():  # for the desktop app on this laptop only
                return self._json(403, {"ok": False, "error": "local only"})
            return self._json(200, {"ok": True, **status_snapshot()})
        if self.path == "/v1/presence":
            if not self._is_local():  # where the phone is, is nobody else's business
                return self._json(403, {"ok": False, "error": "local only"})
            return self._json(200, {"ok": True, "enabled": PRESENCE is not None,
                                    **(PRESENCE.snapshot() if PRESENCE else {})})
        if self.path == "/v1/events":
            return self._stream_events()
        self._json(200, {"ok": True, "name": socket.gethostname()})

    def _phone_notification(self, dismiss):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_NOTIFICATION_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            key = str(msg["key"])[:300]
            if dismiss:
                PHONE_NOTIFICATIONS.dismiss(key)
                EVENTS.changed()
            else:
                PHONE_NOTIFICATIONS.show(
                    key, str(msg.get("app", "Phone")), str(msg.get("title", "")), str(msg.get("text", "")),
                    app_icon=PhoneNotifications.save_image(msg.get("appIcon")),
                    image=PhoneNotifications.save_image(msg.get("image")),
                    actions=msg.get("actions") if isinstance(msg.get("actions"), list) else (),
                    package=str(msg.get("package", ""))[:200], subtext=str(msg.get("subtext", ""))[:200])
                MOMENTS.emit("notification", key=key, app=str(msg.get("app", "Phone"))[:80],
                             package=str(msg.get("package", ""))[:200], title=str(msg.get("title", ""))[:200], text=str(msg.get("text", ""))[:500])  # welcome back
                EVENTS.notification(key, str(msg.get("app", "Phone"))[:80], str(msg.get("package", ""))[:200],
                                    str(msg.get("title", ""))[:MAX_FIELD], str(msg.get("text", ""))[:MAX_FIELD],
                                    sms=ecoz_hooks.is_sms(msg))
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        except Exception as e:  # desktop notification service unavailable
            print(f"notification failed: {e}", file=sys.stderr, flush=True)
            return self._json(502, {"ok": False, "error": "desktop notifications unavailable"})
        self._json(200, {"ok": True})

    def _feature_post(self, handle):
        """Phone -> laptop for a feature kept in its own module: a small JSON object in, a JSON reply out."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            if not isinstance(msg, dict):
                raise ValueError("not an object")
            reply = handle(msg)
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})
        self._json(200, {"ok": True, **(reply or {})})

    def do_POST(self):
        route = self.path.split("?", 1)[0]
        if route in FEATURE_REQUESTS:  # the feature module reads the body and answers itself
            if not self._authed():
                return self._json(401, {"ok": False, "error": "unauthorized"})
            return FEATURE_REQUESTS[route](self)
        if self.path in FEATURE_POSTS:
            if not self._authed():
                return self._json(401, {"ok": False, "error": "unauthorized"})
            return self._feature_post(FEATURE_POSTS[self.path])
        is_decline = self.path.startswith("/v1/file/") and self.path.endswith("/decline")
        if not is_decline and self.path not in ("/v1/handoff", "/v1/push", "/v1/ack", "/v1/notification",
                                                "/v1/notification/dismiss", "/v1/file", "/v1/file/offer",
                                                "/v1/unlock/register", "/v1/unlock/response",
                                                "/v1/sms", "/v1/sms/response", "/v1/call",
                                                "/v1/notifications/hide", "/v1/notes/sync", "/v1/clip/image",
                                                "/v1/focus"):
            return self._json(404, {"ok": False})
        if not self._authed():
            return self._json(401, {"ok": False, "error": "unauthorized"})
        if is_decline:  # the phone said no to a file the laptop offered it
            file_id = self.path[len("/v1/file/"):-len("/decline")]
            info = OUTBOX.get(file_id)
            OUTBOX.done(file_id)
            TRANSFERS.update(file_id, "declined")
            if info:
                notify("Phone declined", info["name"])
            return self._json(200, {"ok": True})
        if self.path == "/v1/file":
            return self._receive_file()
        if self.path == "/v1/file/offer":
            return self._file_offer()
        if self.path == "/v1/call":
            return self._call_state()
        if self.path == "/v1/notifications/hide":
            return self._hide_notification()
        if self.path == "/v1/notes/sync":
            return self._sync_notes()
        if self.path == "/v1/clip/image":
            return self._clip_image()
        if self.path == "/v1/focus":
            return self._focus_report()
        if self.path == "/v1/sms":
            return self._sms_request()
        if self.path == "/v1/sms/response":
            return self._sms_response()
        if self.path == "/v1/unlock/register":
            return self._unlock_register()
        if self.path == "/v1/unlock/response":
            return self._unlock_response()
        if self.path.startswith("/v1/notification"):
            return self._phone_notification(dismiss=self.path.endswith("/dismiss"))
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            msg = json.loads(self.rfile.read(length))
            if self.path == "/v1/ack":
                HUB.ack(str(msg["id"]))
                return self._json(200, {"ok": True})
            kind, value = msg["type"], str(msg["value"])
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"ok": False, "error": "bad request"})

        # "pull" (ask the phone for its clipboard) only makes sense laptop -> phone
        allowed = (("url", "text", "pull", "clip", "ring", "notif-action", "files", "call", "notify", "timer", "wifi")
                   if self.path == "/v1/push" else ("url", "text", "clip", "code", "wifi-result"))
        error = check_item(kind, value, allowed)
        if error:
            return self._json(400, {"ok": False, "error": error})

        if self.path == "/v1/push" and kind == "call":
            # dialing spends money: only a process on this laptop may do it, never something holding just the token
            if not self._is_local():
                return self._json(403, {"ok": False, "error": "call commands are local only"})
            return self._json(200, {"ok": True, "status": HUB.publish({"type": "call", "value": value}, queue_offline=False)})

        if self.path == "/v1/push" and kind == "wifi":
            # a Wi-Fi password: only a process on this laptop may send one, and it is never queued
            if not self._is_local():
                return self._json(403, {"ok": False, "error": "Wi-Fi sharing is local only"})
            return self._json(200, {"ok": True, "status": HUB.publish({"type": "wifi", "value": value}, queue_offline=False)})

        if self.path == "/v1/push" and kind == "files":
            # The token is shared with the phone, so only a process on this laptop may offer a
            # path; otherwise the phone could ask for any file it can name.
            if not self._is_local():
                return self._json(403, {"ok": False, "error": "file offers are local only"})
            offered = []
            for path in json.loads(value):
                try:
                    file_id, info = OUTBOX.add(path)
                except ValueError:
                    return self._json(400, {"ok": False, "error": f"not a readable file: {os.path.basename(path)}"})
                offered.append({"id": file_id, "name": info["name"], "size": info["size"]})
                TRANSFERS.record(file_id, "to-phone", info["name"], info["size"], "waiting")
            return self._json(200, {"ok": True, "files": offered,
                                    "status": HUB.publish({"type": "files", "value": json.dumps({"files": offered})})})

        if self.path == "/v1/push":  # laptop -> phone
            # a ring request is pointless minutes later, so it is never queued for a reconnect
            status = HUB.publish({"type": kind, "value": value}, queue_offline=(kind not in ("ring", "notif-action", "call", "timer")))
            if kind == "notif-action" and status == "delivered" and '"text"' in value:
                STATS.bump("replies")
            return self._json(200, {"ok": True, "status": status})

        if kind == "url":  # phone -> laptop
            open_in_browser(value)
            BROWSER.phone_link(value)  # for the browser extension's "From your phone" list
            notify("Opened from phone", urlparse(value).netloc)
        elif kind == "code":  # a login code the phone found: never logged
            if not login_codes().receive(value):
                return self._json(400, {"ok": False, "error": "not a login code"})
        elif kind == "wifi-result":  # the phone saved (or didn't save) a network the laptop shared
            import ecoz_wifi
            message = ecoz_wifi.result_message(value)
            if message:
                notify(*message)
        elif kind == "clip":  # automatic sync from the phone: silent
            if clip_sync_enabled():
                remember_clip(value)
                set_clipboard(value)
        else:
            remember_clip(value)
            set_clipboard(value)
            notify("Text from phone copied", value[:80])
        self._json(200, {"ok": True})


def _suspend():
    import ecoz_lock
    ecoz_lock.suspend_now()


import ecoz_actions  # noqa: E402  (commands the phone can run, defined on the laptop)
ACTIONS = ecoz_actions.PhoneCommands(CONF, lock=lambda: get_desktop().lock_screen(), suspend=_suspend,
                                       notify=notify, log=lambda msg: print(msg, file=sys.stderr, flush=True))

# Phone -> laptop endpoints whose logic lives in a feature module: path -> handler(msg) -> reply dict.
FEATURE_POSTS = {
    "/v1/commands": ACTIONS.list,
    "/v1/commands/run": ACTIONS.run,
    "/v1/battery": ecoz_statusbar.notifying(BATTERY.phone_report),
    "/v1/laptop/ring": RING.request,
    **REMOTE.posts(),
    "/v1/live": LIVE.report,
    "/v1/was-that-you": lambda msg: MOMENT_FEATURES["was_that_you"].answer(msg),
}

import ecoz_sync  # noqa: E402  (every on/off setting, kept in step with the phone)
SETTINGS = ecoz_sync.SettingsSync(CONF, publish=lambda event, queue_offline=True: HUB.publish(event, queue_offline),
                                  token=lambda: TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else "",
                                  notify=notify, changed=ecoz_statusbar.FEED.changed, check_now=False)
FEATURE_POSTS["/v1/settings"] = SETTINGS.phone_sync
FEATURE_POSTS["/v1/settings/set"] = SETTINGS.phone_set
LOOP_HOOKS.append(lambda context: ecoz_sync.watch(SETTINGS, context))
STATUS_HOOKS["settings"] = SETTINGS.status


def _set_phone_setting(request):
    """The laptop's app changes a phone (or shared) setting: {"id", "on"} -> {"status"}."""
    try:
        length = int(request.headers.get("Content-Length", "0"))
        msg = json.loads(request.rfile.read(length)) if 0 < length <= MAX_BODY else None
        status = SETTINGS.set_phone(str(msg["id"]), bool(msg["on"]))
    except (ValueError, KeyError, TypeError):
        return request._json(400, {"ok": False, "error": "bad request"})
    return request._json(200, {"ok": True, "status": status})


import ecoz_relay  # noqa: E402  (asking the phone for its photos and call log)
RELAY = ecoz_relay.Relay(HUB.publish, CACHE.parent / "from-phone")
FEATURE_REQUESTS.update({"/v1/ask/response": RELAY.handle_answer, "/v1/ask/upload": RELAY.handle_upload})
import ecoz_photos  # noqa: E402
PHOTOS = ecoz_photos.Photos(CONF, RELAY, PHONE_NOTIFICATIONS._call, lambda png: clip_images().from_phone(png), notify)
FEATURE_REQUESTS["/v1/photos"] = ecoz_relay.local_only(PHOTOS.handle)
FEATURE_REQUESTS["/v1/settings/phone"] = ecoz_relay.local_only(_set_phone_setting)
FEATURE_POSTS["/v1/photos/new"] = PHOTOS.phone_new
NOTIFICATION_HOOKS.append(PHOTOS)
STATUS_HOOKS["photos_version"] = lambda: PHOTOS.version
import ecoz_camera  # noqa: E402  (take a photo or scan with the phone)
CAMERA = ecoz_camera.Camera(HUB.publish, lambda png: clip_images().from_phone(png), notify)
FEATURE_REQUESTS["/v1/camera"] = ecoz_relay.local_only(CAMERA.handle_request)
FEATURE_REQUESTS["/v1/camera/result"] = CAMERA.handle_result
import ecoz_recent_calls  # noqa: E402
ecoz_recent_calls.attach(RELAY, FEATURE_REQUESTS)
import ecoz_browser  # noqa: E402  (the browser extension, through its native-messaging host)
BROWSER = ecoz_browser.Browser(HUB.publish)
FEATURE_REQUESTS["/v1/browser"] = ecoz_relay.local_only(BROWSER.handle)
_PHONE_FILES = []  # the phone's files as WebDAV (ecoz_phonefiles), made on first use


def phone_files():
    if not _PHONE_FILES:
        import ecoz_phonefiles
        _PHONE_FILES.append(ecoz_phonefiles.PhoneFiles(CONF, HUB.publish, HUB.connected,
                                                         log=lambda msg: print(msg, file=sys.stderr, flush=True)))
    return _PHONE_FILES[0]


FEATURE_REQUESTS.update({"/v1/phone-files": ecoz_relay.local_only(lambda r: phone_files().handle_local(r)),
                         "/v1/dav/answer": lambda r: phone_files().handle_answer(r),
                         "/v1/dav/data": lambda r: phone_files().handle_data(r),
                         "/v1/dav/pull": lambda r: phone_files().handle_pull(r)})
DISCONNECT_HOOKS.append(lambda: _PHONE_FILES and _PHONE_FILES[0].phone_disconnected())
import ecoz_stats  # noqa: E402  (today's numbers: desk time, files, texts, replies, to-dos, streak)
STATS = ecoz_stats.Stats(CONF / "stats.json", idle_seconds=lambda: get_desktop().idle_seconds(),
                           is_locked=lambda: MOMENTS.locked)
TRANSFERS.on_done.append(lambda direction: STATS.bump("files_sent" if direction == "to-phone" else "files_received"))
MOMENTS.on("presence-tick", STATS.on_tick)
STATUS_HOOKS["stats"] = STATS.snapshot
# The phone can't read /v1/status (local only), so it gets the numbers as a "stats" event: on change at most
# once a minute, and once right after it connects. Never queued: the next connect sends fresh ones.
STATS.publish = lambda snap: HUB.publish({"type": "stats", "value": json.dumps(snap)}, queue_offline=False)
CONNECT_HOOKS.append(lambda: STATS.push(force=True))
FEATURE_POSTS["/v1/stats/bump"] = lambda msg: {"ok": STATS.bump(str(msg.get("key")))}  # the app: a to-do ticked
import atexit  # noqa: E402
atexit.register(STATS.flush)
import ecoz_tagged  # noqa: E402
ecoz_tagged.TICKED.append(lambda: STATS.bump("todos_done"))
import ecoz_around  # noqa: E402  (left behind, last seen, @desk and @out, time zone, call notes, stand-up, reading)
AROUND = ecoz_around.Around(CONF, MOMENTS, EVENTS, HUB.publish, PHONE_NOTIFICATIONS._call, places=lambda: PLACES,
                              token=lambda: Handler.token, battery=BATTERY, connected=HUB.connected,
                              desktop=lambda: get_desktop(), open_app=lambda page=None: open_app(page))
LOOP_HOOKS.append(AROUND.start)
FEATURE_POSTS.update(AROUND.posts())
STATUS_HOOKS.update(AROUND.status())


# --- notes: synced with the phone whenever it is connected -------------------------------
NOTES_STATE = {"synced_at": None, "signature": None}
NOTES_POLL_SECONDS = 3


def notes_store():
    import ecoz_notes
    return ecoz_notes.NoteStore()


def notes_signature():
    """Changes whenever a note file is added, removed or edited (by ecoz or any editor)."""
    import ecoz_notes
    try:
        return tuple(sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                            for p in ecoz_notes.NOTES_DIR.glob("*.md")))
    except OSError:
        return None


def notes_check():
    """While the phone is connected, tell it to sync when the notes change here (every NOTES_POLL_SECONDS)."""
    try:
        if not HUB.connected():
            return
        signature = notes_signature()
        if signature != NOTES_STATE["signature"]:
            NOTES_STATE["signature"] = signature
            HUB.publish({"type": "notes-changed", "value": ""}, queue_offline=False)
    except Exception as e:  # never let a hiccup kill the loop
        print(f"notes watch error: {e}", file=sys.stderr, flush=True)


def status_snapshot():
    """What the desktop app shows: pairing, connection, the current call and recent transfers."""
    return {"paired": PAIRED_FLAG.exists(), "phone_connected": HUB.connected(), "phone_address": HUB.address(),
            "call": CALLS.snapshot(), "transfers": TRANSFERS.snapshot(),
            "notifications_version": PHONE_NOTIFICATIONS.version, "notes_synced": NOTES_STATE["synced_at"],
            "battery": BATTERY.snapshot(HUB.connected()),
            "network": NETWORK.snapshot() if NETWORK else {}, "live": LIVE.snapshot(),
            **{name: field() for name, field in STATUS_HOOKS.items()}}


def statusbar_snapshot():
    """What `ecoz status` shows: counts and sender names, never message text."""
    connected = HUB.connected()
    return ecoz_statusbar.summary(
        PAIRED_FLAG.exists(), connected, EVENTS.watch.near, BATTERY.snapshot(connected)["phone"], CALLS.snapshot(),
        PHONE_NOTIFICATIONS.listed(), EVENTS.sms_keys)


def restart_service():
    """Restart the systemd service so everything it derived from the token starts again. False if it isn't one."""
    try:
        return subprocess.run(["systemctl", "--user", "try-restart", "ecoz"], capture_output=True,
                              timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def forget_phone():
    """Unpair: a new token, so the paired phone is refused until it pairs again. Its unlock key goes too."""
    ensure_identity()
    TOKEN_FILE.write_text(secrets.token_urlsafe(32))
    os.chmod(TOKEN_FILE, 0o600)
    for leftover in (PAIRED_FLAG, CONF / "unlock-key.der", CONF / "unlock-on"):
        leftover.unlink(missing_ok=True)
    import ecoz_sync
    ecoz_sync.SettingsSync(CONF).forget()  # the next phone starts fresh and takes this laptop's settings
    return restart_service()


def publish_mdns():
    """Announce _ecoz._tcp via Avahi so the phone can find us after an IP change.

    The TXT record carries only a fingerprint prefix; the phone still pins the full
    certificate, so a spoofed announcement can't capture the token.
    """
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

        def call(proxy, method, args=None):
            return proxy.call_sync(method, args, 0, -1, None)

        server = Gio.DBusProxy.new_sync(
            bus, 0, None, "org.freedesktop.Avahi", "/",
            "org.freedesktop.Avahi.Server", None)
        path = call(server, "EntryGroupNew").unpack()[0]
        group = Gio.DBusProxy.new_sync(
            bus, 0, None, "org.freedesktop.Avahi", path,
            "org.freedesktop.Avahi.EntryGroup", None)
        txt = [list(f"fp={fingerprint()[:16]}".encode())]
        call(group, "AddService", GLib.Variant(
            "(iiussssqaay)",
            (-1, -1, 0, socket.gethostname(), "_ecoz._tcp", "", "", PORT, txt)))
        call(group, "Commit")
        _MDNS[0] = group  # must stay referenced: Avahi drops the record when we disconnect
        return group
    except Exception as e:  # discovery is a convenience; pairing by IP still works
        print(f"mDNS announce unavailable: {e}", file=sys.stderr, flush=True)
        return None


_MDNS = [None]


def watch_avahi(context=None):
    """A LOOP_HOOKS entry: announce again whenever Avahi restarts (an update does that), since a
    restart forgets every record. Without this the phone can't find the laptop after its address
    changes, such as on joining the phone's hotspot."""
    from gi.repository import Gio
    gone = [False]

    def vanished(*_):
        gone[0] = True
        _MDNS[0] = None

    def appeared(*_):
        if gone[0]:  # the first call only reports that Avahi is already running
            gone[0] = False
            print("mDNS: Avahi restarted, announcing again", flush=True)
            publish_mdns()

    Gio.bus_watch_name(Gio.BusType.SYSTEM, "org.freedesktop.Avahi", Gio.BusNameWatcherFlags.NONE,
                       appeared, vanished)


def autolock_ticker():
    """A tick for the one-second loop: let ecoz_lock decide whether the phone has walked away."""
    import ecoz_lock
    guard = ecoz_lock.AutoLock(
        presence=lambda: PRESENCE.snapshot() if PRESENCE else None,
        is_locked=ecoz_lock.screen_is_locked, idle_seconds=ecoz_lock.idle_seconds, lock=ecoz_lock.lock_screen,
        log=lambda msg: print(f"autolock: {msg}", file=sys.stderr, flush=True),
        lock_after=lambda: PLACES.lock_after(ecoz_lock.LOCK_AFTER) if PLACES else ecoz_lock.LOCK_AFTER)
    sleeper = ecoz_lock.WalkAwaySuspend(
        presence=lambda: PRESENCE.snapshot() if PRESENCE else None, is_locked=ecoz_lock.screen_is_locked,
        suspend=ecoz_lock.suspend_now, minutes=lambda: ecoz_lock.suspend_minutes(CONF / "suspend-on"),
        busy=lambda: FOCUS is not None and FOCUS.in_meeting(),
        log=lambda msg: print(f"autolock: {msg}", file=sys.stderr, flush=True))
    def tick():
        MOMENTS.tick(PRESENCE.snapshot() if PRESENCE else None)  # changes only: see ecoz_moments
        try:  # arrive / leave for hooks and ecoz-phone-near.target, whether or not auto-lock is on
            EVENTS.presence_tick(PRESENCE.snapshot() if PRESENCE else None, HUB.connected())
            SECRETS.tick()
        except Exception as e:
            print(f"phone events error: {e}", file=sys.stderr, flush=True)
        if autolock_enabled():
            try:
                if guard.tick() == "locked":
                    sleeper.autolocked()
                sleeper.tick()
            except Exception as e:  # never let a hiccup kill the loop
                print(f"autolock error: {e}", file=sys.stderr, flush=True)
        else:
            guard.armed = False
    return tick


def unlock_session():
    """Unlock this user's graphical session. Works from a service; it needs no password for your own session."""
    get_desktop().unlock_session()


def send_unlock_challenge(nonce_b64):
    HUB.publish({"type": "unlock-challenge", "value": nonce_b64}, queue_offline=False)


def unlock_ticker():
    """A tick for the one-second loop: let ecoz_unlock decide whether to ask the phone to prove itself."""
    global UNLOCKER
    import ecoz_lock
    import ecoz_unlock
    UNLOCKER = ecoz_unlock.Unlocker(
        CONF, fingerprint(), presence=lambda: PRESENCE.snapshot() if PRESENCE else None,
        is_locked=ecoz_lock.screen_is_locked, idle_seconds=ecoz_lock.idle_seconds, do_unlock=unlock_session,
        send_challenge=send_unlock_challenge, log=lambda msg: print(f"unlock: {msg}", file=sys.stderr, flush=True))
    def tick():
        try:
            if UNLOCKER.enabled():
                UNLOCKER.tick()
        except Exception as e:
            print(f"unlock error: {e}", file=sys.stderr, flush=True)
    return tick


def start_network(token):
    """Follow NetworkManager for the hotspot request and auto-join (ecoz_network). Signal-driven, one thread."""
    global NETWORK
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ecoz_datasaver
    import ecoz_network
    import ecoz_reverse
    NETWORK = ecoz_network.NetworkWatch(
        CONF, token, phone_address=HUB.address, log=lambda msg: print(msg, file=sys.stderr, flush=True),
        features=[lambda w: ecoz_datasaver.DataSaver(CONF, w.nm, w.log),
                  lambda w: ecoz_reverse.ReverseHotspot(CONF, token, w.nm, w.after, w.log)])
    NETWORK.start()


def presence_supervisor(token):
    """The service's one-second loop, on one thread: auto-lock, unlock and moments every second, the
    Bluetooth listener started or stopped as proximity is switched every 5 seconds, and the notes
    checked every NOTES_POLL_SECONDS while the phone is connected. One thread waking once a second
    instead of four threads each waking on their own; every cadence is what it was."""
    global PRESENCE
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ecoz_presence
    autolock_tick, unlock_tick = autolock_ticker(), unlock_ticker()
    import ecoz_btcheck
    bluetooth = ecoz_btcheck.BluetoothCheck(notify)  # off silently stops unlock and lock: say so
    second = 0
    while True:
        try:
            if second % 5 == 0:
                wanted = proximity_enabled()
                if wanted and PRESENCE is None:
                    PRESENCE = ecoz_presence.Presence(token)
                    PRESENCE.on_offline_request = lambda: NETWORK and NETWORK.phone_needs_internet()
                    PRESENCE.start()
                elif not wanted and PRESENCE is not None:
                    PRESENCE.stop()
                    PRESENCE = None
                bluetooth.tick(wanted)
            autolock_tick()
            unlock_tick()
            if second % NOTES_POLL_SECONDS == 0 and second:
                notes_check()
        except Exception as e:  # never let a hiccup stop locking and unlocking
            print(f"presence loop error: {e}", file=sys.stderr, flush=True)
        second += 1
        time.sleep(1)


def start_focus(context):
    """Phone quiet and Do Not Disturb sync, on the signal loop (see ecoz_focus)."""
    global FOCUS, PLACES
    import ecoz_focus
    service = ecoz_focus.FocusService(CONF, context, get_desktop(), HUB.publish,
                                        log=lambda msg: print(f"focus: {msg}", file=sys.stderr, flush=True))
    service.start()
    import ecoz_desk
    ecoz_desk.attach(service, presence=lambda: PRESENCE.snapshot() if PRESENCE else None, connected=HUB.connected)
    import ecoz_meeting
    ecoz_meeting.attach(service, connected=HUB.connected)
    import ecoz_places
    places = ecoz_places.Places(CONF)
    places.watch(log=lambda msg: print(f"places: {msg}", file=sys.stderr, flush=True))
    service.on_settings_changed(places.reload)
    PLACES = places
    FOCUS = service


def start_moments(context):
    """"Was that you?" and the other features that follow presence, lock and phone moments (ecoz_moments)."""
    MOMENT_FEATURES.update(ecoz_moments.start(
        MOMENTS, context, CONF, HUB.publish, PHONE_NOTIFICATIONS._call, HUB.connected, get_desktop(), open_app,
        hide=lambda: PLACES is not None and PLACES.hide_content()))


def serve():
    token = ensure_identity()
    LOOP_HOOKS.append(start_focus)
    LOOP_HOOKS.append(start_moments)
    Handler.token = token
    mdns = publish_mdns()
    LOOP_HOOKS.append(watch_avahi)

    def reaper():  # once a second, but only while an event waits for its ack: no wakeups when all is quiet
        while True:
            HUB.wait_for_unacked()
            time.sleep(1)
            HUB.reap()

    threading.Thread(target=reaper, daemon=True).start()
    watch_clipboard()
    watch_notification_actions()
    threading.Thread(target=presence_supervisor, args=(token,), daemon=True, name="presence-supervisor").start()
    start_network(token)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(CERT, KEY)
    import ecoz_tls_server  # each handshake on its own thread: one silent connection can't block the rest
    httpd = ecoz_tls_server.TLSServer(("0.0.0.0", PORT), Handler, ctx)
    print(f"ecoz listening on :{PORT}"
          f"{' (announced via mDNS)' if mdns else ''}", flush=True)
    # poll_interval only bounds how fast shutdown() is noticed (never called): connections wake select() at
    # once, so a long interval drops the 2 idle wakeups a second the default 0.5 s costs.
    httpd.serve_forever(poll_interval=3600)


def get_clipboard():
    """Current clipboard text via desktop abstraction, or None."""
    return get_desktop().get_clipboard_text()


def report(message, failed=False):
    """Print for terminal use; raise a desktop notification when run from a shortcut."""
    if sys.stdout.isatty():
        print(message, file=sys.stderr if failed else sys.stdout)
    else:
        # the notification's header already says ecoz, so the message itself is the title
        notify("Couldn't send", message) if failed else notify(message)
    if failed:
        sys.exit(1)


def send_to_phone(words):
    """CLI: ask the running service to push a link/text to the phone."""
    value = " ".join(words).strip() or (get_clipboard() or "").strip()
    if not value:
        report("Nothing to send: give a link or text, or copy something first.", failed=True)
    kind = "url" if re.fullmatch(r"https?://\S+", value) else "text"
    push(kind, value)


def flag_setting(label, flag, args, usage):
    """CLI: show or change an on/off setting stored as a flag file (takes effect immediately)."""
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "off":
        flag.touch()
    elif args and args[0] == "on":
        flag.unlink(missing_ok=True)
    elif args:
        sys.exit(f"usage: {usage} [on|off]")
    report(f"{label} is {'off' if flag.exists() else 'on'}.")


def proximity_setting(args):
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        PROXIMITY_ON_FLAG.touch()
    elif args and args[0] == "off":
        PROXIMITY_ON_FLAG.unlink(missing_ok=True)
    elif args:
        sys.exit("usage: ecoz_daemon.py proximity [on|off]")
    report(f"Listening for the phone's Bluetooth beacon is {'on' if proximity_enabled() else 'off'}.")


def autolock_setting(args):
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        AUTOLOCK_ON_FLAG.touch()
    elif args and args[0] == "off":
        AUTOLOCK_ON_FLAG.unlink(missing_ok=True)
    elif args:
        sys.exit("usage: ecoz_daemon.py autolock [on|off]")
    report(f"Locking when the phone walks away is {'on' if autolock_enabled() else 'off'}.")


def unlock_setting(args):
    flag = CONF / "unlock-on"
    key = CONF / "unlock-key.der"
    action = args[0] if args else "status"
    if action == "on":
        if not key.exists():
            return report("No phone is registered yet. Turn it on in the ecoz app on the phone and accept the "
                          "question that appears here.", failed=True)
        flag.touch()
    elif action == "off":
        flag.unlink(missing_ok=True)
    elif action == "forget":
        flag.unlink(missing_ok=True)
        key.unlink(missing_ok=True)
    elif action != "status":
        sys.exit("usage: ecoz_daemon.py unlock [on|off|forget|status]")
    report(f"Unlocking from the phone is {'on' if flag.exists() and key.exists() else 'off'}; "
           f"phone key: {'registered' if key.exists() else 'none'}.")


def show_presence():
    ctx = ssl.create_default_context(cafile=str(CERT))
    ctx.check_hostname = False
    conn = http.client.HTTPSConnection("127.0.0.1", PORT, context=ctx, timeout=5)
    try:
        conn.request("GET", "/v1/presence", headers={"Authorization": f"Bearer {ensure_identity()}"})
        info = json.loads(conn.getresponse().read() or b"{}")
    except OSError as e:
        report(f"service not reachable ({e}); is ecoz.service running?", failed=True)
    if not info.get("enabled"):
        return report("Not listening. Turn it on with: ecoz proximity on")
    if info.get("error"):
        return report(f"Bluetooth problem: {info['error']}", failed=True)
    rssi = f"{info['rssi']:.0f} dBm" if info.get("rssi") is not None else "no recent signal"
    heard = "never heard" if info.get("seen_seconds_ago") is None else f"last heard {info['seen_seconds_ago']}s ago"
    report(f"Phone is {info['state'].upper()}  ({rssi}, {heard})")


def sync_setting(args):
    flag_setting("Clipboard sync", CLIP_OFF_FLAG, args, "ecoz_daemon.py sync")


def images_setting(args):
    import ecoz_clipimage
    flag_setting("Sharing copied images", CONF / ecoz_clipimage.IMAGES_OFF_FLAG, args, "ecoz_daemon.py images")


def confirm_setting(args):
    flag_setting("Asking before accepting files from the phone", CONFIRM_OFF_FLAG, args, "ecoz_daemon.py confirm")


def codes_setting(args):
    """CLI: copy login codes from the phone straight to the clipboard (off: a notification with Copy code)."""
    import ecoz_codes
    flag = CONF / ecoz_codes.AUTOCOPY_FLAG
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        flag.touch()
    elif args and args[0] == "off":
        flag.unlink(missing_ok=True)
    elif args:
        sys.exit("usage: ecoz_daemon.py codes [on|off]")
    report(f"Copying login codes automatically is {'on' if flag.exists() else 'off'}.")


def hotspot_setting(args):
    """CLI: show or switch "ask the phone for a hotspot when the laptop is offline". `test` broadcasts for a minute."""
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "on":
        HOTSPOT_ON_FLAG.touch()
    elif args and args[0] == "off":
        HOTSPOT_ON_FLAG.unlink(missing_ok=True)
    elif args and args[0] == "test":
        HOTSPOT_TEST_FLAG.write_text(str(time.time() + 60))  # the service broadcasts for the next minute
        return report("Broadcasting the hotspot request for a minute, as if the laptop were offline.")
    elif args and args[0] == "network":
        import ecoz_hotspot
        return report(ecoz_hotspot.network_command(CONF, args[1:]))
    elif args:
        sys.exit("usage: ecoz_daemon.py hotspot [on|off|test|network [<name>|auto]]")
    report(f"Asking the phone for a hotspot when offline is {'on' if HOTSPOT_ON_FLAG.exists() else 'off'}.")


def wifi_command(args):
    """CLI: list saved Wi-Fi networks, or share one with the phone (polkit may ask for your password)."""
    import ecoz_wifi
    if args and args[0] not in ("share", "list"):
        sys.exit("usage: ecoz_daemon.py wifi [share [ssid]]")
    try:
        networks = ecoz_wifi.saved_networks()
    except Exception as e:
        return report(f"Couldn't ask NetworkManager for saved networks: {e}", failed=True)
    if not args or args[0] == "list":
        for n in networks:
            note = f"  ({n['problem']})" if n["problem"] else ""
            print(f"{'*' if n['active'] else ' '} {n['ssid']}{note}")
        return
    ssid = " ".join(args[1:]) or None
    network = ecoz_wifi.find(networks, ssid)
    if network is None:
        return report(f"No saved Wi-Fi network called {ssid}." if ssid else
                      "The laptop isn't on Wi-Fi: name the network, e.g. ecoz wifi share MyNetwork", failed=True)
    if network["problem"]:
        return report(f"{network['ssid']} can't be shared: {network['problem']}.", failed=True)
    if sys.stdin.isatty():
        answer = input(f"Send the password for “{network['ssid']}” to your phone? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            return report("Nothing sent.")
    try:
        psk = ecoz_wifi.password(network)
    except PermissionError as e:
        return report(f"Couldn't get the password for {network['ssid']}: {e}", failed=True)
    body = push_raw("wifi", ecoz_wifi.payload(network, psk))
    if body is None:
        return report("The service refused that.", failed=True)
    report(f"Sent {network['ssid']} to the phone. Tap Save on the phone to add it."
           if body["status"] == "delivered" else "Phone isn't connected, so nothing was sent.",
           failed=body["status"] != "delivered")


def open_app(page=None):
    """Open the desktop app (or bring it forward) on a page."""
    subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("ecoz_app.py")), *([page] if page else [])],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)


def pair_phone():
    """CLI: pair a phone. Opens the app's QR code (when there is a screen) and, in a terminal, prints the code as text."""
    code = pairing_code(ensure_identity())
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        open_app("pair")
    if sys.stdout.isatty():
        print(f"Scan the QR code in the window with the ecoz app, or paste this code:\n{code}\n")
        print("This is a password for your laptop: don't share it or a picture of it.")


def phone_bluetooth():
    """The paired Bluetooth device that offers hands-free calling as a phone (its "Handsfree Audio Gateway"), or None."""
    HFP_GATEWAY = "0000111f-0000-1000-8000-00805f9b34fb"
    def bluetoothctl(*args):  # it colours its output even into a pipe
        out = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True, timeout=10).stdout
        return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)

    listed = bluetoothctl("devices", "Paired")
    for line in listed.splitlines():
        parts = line.split(" ", 2)
        if len(parts) < 3 or parts[0] != "Device":
            continue
        info = bluetoothctl("info", parts[1])
        if HFP_GATEWAY in info:
            return {"address": parts[1], "name": parts[2], "connected": "Connected: yes" in info}
    return None


def audio_setup(args):
    """CLI: hear phone calls on the laptop. Needs the phone paired with this laptop over Bluetooth, as a headset would be."""
    phone = phone_bluetooth()
    if phone is None:
        sys.exit("No phone is paired with this laptop over Bluetooth yet.\n"
                 "Open Bluetooth settings on both, pair them once (as you would a headset), then run this again.")
    if args and args[0] == "connect":
        subprocess.run(["bluetoothctl", "trust", phone["address"]], capture_output=True, timeout=10)  # reconnects by itself later
        if not phone["connected"]:
            done = subprocess.run(["bluetoothctl", "connect", phone["address"]], capture_output=True, text=True, timeout=30)
            phone["connected"] = "Connection successful" in done.stdout
    print(f"{phone['name']}: {'connected' if phone['connected'] else 'paired, not connected (run: ecoz audio connect)'}")
    cards = subprocess.run(["pactl", "list", "cards", "short"], capture_output=True, text=True).stdout
    mine = [c for c in cards.splitlines() if phone["address"].replace(":", "_").upper() in c.upper()]
    print("Call audio: " + ("ready. A call on the phone will play through this laptop." if mine and phone["connected"]
                            else "the audio device isn't up yet, connect first."))


def call_command(action, args):
    """CLI: answer, decline or hang up the phone's current call, or dial a number from the phone."""
    command = {"action": action}
    if action == "dial":
        number = "".join(args).strip()
        if not PHONE_NUMBER.fullmatch(number):
            sys.exit("usage: ecoz_daemon.py call <phone number>")
        command["number"] = number
    push("call", json.dumps(command))


def folder_setting(args):
    """CLI: show or change where files from the phone are saved."""
    CONF.mkdir(parents=True, exist_ok=True)
    if args and args[0] == "reset":
        RECEIVE_DIR_FILE.unlink(missing_ok=True)
    elif args:
        path = Path(" ".join(args)).expanduser().resolve()
        if path.exists() and not path.is_dir():
            sys.exit(f"{path} is a file, not a folder.")
        RECEIVE_DIR_FILE.write_text(str(path))
    report(f"Files from the phone are saved in {receive_dir()}.")



def forget_command():
    """CLI: unpair the phone, after asking in a terminal."""
    if sys.stdin.isatty():
        answer = input("Forget the paired phone? It will be refused until you pair it again. [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            return report("Nothing changed.")
    restarted = forget_phone()
    report("Phone forgotten." if restarted else "Phone forgotten. Restart the ecoz service for it to take effect.")


def notification_action(args):
    """CLI: press a button on a phone notification; extra words are the reply text."""
    if len(args) < 2 or not args[1].isdigit():
        sys.exit("usage: ecoz_daemon.py notif-action <key> <index> [reply text]")
    action = {"key": args[0], "index": int(args[1])}
    if len(args) > 2:
        action["text"] = " ".join(args[2:])
    push("notif-action", json.dumps(action))


def send_files(args):
    """CLI: offer files to the phone in one batch. The phone asks its owner, then downloads them."""
    if not args:
        sys.exit("usage: ecoz_daemon.py send-file <path>...")
    paths, problems = [], []
    for raw in args:
        path = os.path.abspath(os.path.expanduser(raw))
        if os.path.isdir(path):
            problems.append(f"{os.path.basename(path)}: folders aren't supported yet")
        elif not os.path.isfile(path):
            problems.append(f"{os.path.basename(path)}: not a file")
        else:
            paths.append(path)
    if paths:
        body = push_raw("files", json.dumps(paths))
        if body is None:
            report("The service refused that.", failed=True)
        files = body["files"]
        names = ", ".join(f"{f['name']} ({human_size(f['size'])})" for f in files[:3]) + (" ..." if len(files) > 3 else "")
        report(f"Offered to the phone, waiting for it to accept: {names}" if body["status"] == "delivered"
               else f"Phone not connected; it will be asked when it is: {names}")
    for problem in problems:
        report(problem, failed=not paths)


def ring_phone(args):
    """CLI: make the phone ring so you can find it; `ring stop` silences it."""
    if args and args[0] not in ("stop", "start"):
        sys.exit("usage: ecoz_daemon.py ring [stop]")
    push("ring", "stop" if args and args[0] == "stop" else "start")


def pull_from_phone():
    """CLI: ask the phone to send its clipboard; it needs one tap on the phone."""
    push("pull", "")


def push_raw(kind, value):
    """POST to the running service; returns its JSON reply, or None if it refused."""
    ctx = ssl.create_default_context(cafile=str(CERT))  # trust only our own certificate
    ctx.check_hostname = False
    conn = http.client.HTTPSConnection("127.0.0.1", PORT, context=ctx, timeout=5)
    try:
        conn.request("POST", "/v1/push", json.dumps({"type": kind, "value": value}),
                     {"Authorization": f"Bearer {ensure_identity()}"})
        resp = conn.getresponse()
        body = json.loads(resp.read() or b"{}")
    except OSError as e:
        report(f"service not reachable ({e}); is ecoz.service running?", failed=True)
    return body if resp.status == 200 else None


def push(kind, value):
    body = push_raw(kind, value)
    if body is None:
        report("The service refused that.", failed=True)
    if kind == "notif-action":
        if body["status"] != "delivered":
            report("Phone isn't connected, so that didn't go through.", failed=True)
        return
    if kind == "call":
        return report("Sent to the phone." if body["status"] == "delivered" else "Phone isn't connected.",
                      failed=body["status"] != "delivered")
    if kind == "ring":
        return report(("Phone is ringing." if value == "start" else "Told the phone to stop.")
                      if body["status"] == "delivered" else "Phone isn't connected, so it can't ring.")
    if kind == "pull":
        return report("Asked the phone. Tap “Send clipboard” on it, then paste here."
                      if body["status"] == "delivered"
                      else "Phone not connected; it will ask when it reconnects.")
    preview = value if len(value) <= 60 else value[:57] + "..."
    report(f"Sent to phone: {preview}" if body["status"] == "delivered"
           else f"Phone not connected; queued for 10 minutes: {preview}")


def main():
    import ecoz_commands
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "send":
        send_to_phone(sys.argv[2:])
    elif cmd == "pull":
        pull_from_phone()
    elif cmd == "ring":
        ring_phone(sys.argv[2:])
    elif cmd == "send-file":
        send_files(sys.argv[2:])
    elif cmd == "notif-action":
        notification_action(sys.argv[2:])
    elif cmd == "sync":
        sync_setting(sys.argv[2:])
    elif cmd == "images":
        images_setting(sys.argv[2:])
    elif cmd == "confirm":
        confirm_setting(sys.argv[2:])
    elif cmd == "proximity":
        proximity_setting(sys.argv[2:])
    elif cmd == "presence":
        show_presence()
    elif cmd == "autolock":
        autolock_setting(sys.argv[2:])
    elif cmd == "unlock":
        unlock_setting(sys.argv[2:])
    elif cmd == "settings":
        open_app("settings")
    elif cmd == "app":
        open_app(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "forget":
        forget_command()
    elif cmd == "codes":
        codes_setting(sys.argv[2:])
    elif cmd == "wifi":
        wifi_command(sys.argv[2:])
    elif cmd == "hotspot":
        hotspot_setting(sys.argv[2:])
    elif cmd == "datasaver":
        flag_setting("Data saver on the phone's hotspot", CONF / "datasaver-off", sys.argv[2:],
                     "ecoz_daemon.py datasaver")
    elif cmd == "share-internet":
        import ecoz_reverse
        report(ecoz_reverse.command(CONF, sys.argv[2:]))
    elif cmd in ecoz_commands.COMMANDS:  # settings of the newer features: see ecoz_commands
        ecoz_commands.COMMANDS[cmd](sys.argv[2:], report)
    elif cmd == "call":
        call_command("dial", sys.argv[2:])
    elif cmd == "audio":
        audio_setup(sys.argv[2:])
    elif cmd in ("answer", "decline", "hangup"):
        call_command(cmd, [])
    elif cmd == "folder":
        folder_setting(sys.argv[2:])
    elif cmd == "sms":
        open_app("texts")
    elif cmd == "pair":
        pair_phone()
    elif cmd == "tray":
        subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("ecoz_tray.py"))],
                         stdin=subprocess.DEVNULL, start_new_session=True)
    elif cmd in ("notify", "done", "timer"):
        import ecoz_tasks
        {"notify": lambda a: ecoz_tasks.notify_cli(a, report), "done": ecoz_tasks.done_cli,
         "timer": lambda a: ecoz_tasks.timer_cli(a, report)}[cmd](sys.argv[2:])
    elif cmd == "media":
        ecoz_media.cli(sys.argv[2:], CONF, report)
    elif cmd == "battery":
        ecoz_battery.cli(sys.argv[2:], CONF, report)
    elif cmd == "serve":
        serve()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
