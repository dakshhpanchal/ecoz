"""Walk-away handoff: leave the laptop and the phone offers "Continue on phone: <what you were on>".

Off by default (`penger handoff on`). It follows the phone-leave event (penger_hooks), so it costs
nothing until you actually walk off with the phone, and then it looks once:

  * MPRIS players: a player with a web address in its Metadata (xesam:url) gives the address and
    its Position, so a YouTube video continues where you left it (a ?t= link);
  * the browser extension, if "Continue on phone" is switched on there too: its helper waits on a
    private socket in $XDG_RUNTIME_DIR/penger and answers with the open tab, only when asked here.

Only http(s) addresses are ever sent, and only if you were using the laptop just before you left.
"""
import json
import os
import socket
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
DBUS_TIMEOUT_MS = 1000
ASK_TIMEOUT = 4            # seconds for a browser to say which tab is open
RECENTLY_USED = 300        # seconds: idle longer than this when the phone left, and you weren't here
MAX_TITLE = 120
BROWSERS = ("firefox", "chromium", "chrome", "brave", "edge", "vivaldi", "librewolf", "opera")
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be")


def web_url(value):
    url = str(value or "").strip()
    if not url or len(url) > 4096 or any(c in url for c in "\r\n\0"):
        return None
    parts = urlparse(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def clock(seconds):
    """754 -> "12:34", 3754 -> "1:02:34"."""
    seconds = max(0, int(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def is_youtube(url):
    return (urlparse(url).hostname or "").lower() in YOUTUBE_HOSTS


def deep_link(url, seconds):
    """A link that starts the video at [seconds], for the sites that understand ?t=. Others unchanged."""
    if not is_youtube(url) or seconds < 5:
        return url
    parts = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in ("t", "start")]
    query.append(("t", f"{int(seconds)}s"))
    return urlunparse(parts._replace(query=urlencode(query)))


def short(title, url):
    title = " ".join(str(title or "").split())
    return (title or urlparse(url).netloc)[:MAX_TITLE]


# ---- what is playing ------------------------------------------------------------------------
def _bus_call(name, path, iface, method, args=None, reply=None):
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    result = bus.call_sync(name, path, iface, method, args, GLib.VariantType(reply) if reply else None,
                           Gio.DBusCallFlags.NONE, DBUS_TIMEOUT_MS, None)
    return result.unpack() if result is not None else None


def players(call=_bus_call):
    """[{name, status, url, title, position}] for every MPRIS player that answers."""
    from gi.repository import GLib
    names = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames", None,
                 "(as)")[0]
    found = []
    for name in names:
        if not name.startswith(MPRIS_PREFIX) or name == MPRIS_PREFIX + "penger_phone":
            continue
        try:
            props = call(name, MPRIS_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                         GLib.Variant("(s)", (PLAYER_IFACE,)), "(a{sv})")[0]
        except Exception:  # a player that vanished or doesn't answer
            continue
        meta = props.get("Metadata") or {}
        title = meta.get("xesam:title") or ""
        found.append({"name": name, "status": props.get("PlaybackStatus", ""), "url": meta.get("xesam:url") or "",
                      "title": title if isinstance(title, str) else "",
                      "position": (props.get("Position") or 0) / 1_000_000})
    return found


def from_player(player):
    url = web_url(player["url"])
    title = short(player["title"], url)
    position = player["position"]
    return {"url": deep_link(url, position), "title": f"{title} at {clock(position)}" if position >= 5 else title}


# ---- which tab is open ----------------------------------------------------------------------
def runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "penger"


def ask_browsers(folder=None, timeout=ASK_TIMEOUT):
    """The open tab of each browser whose extension is listening: [{url, title, focused, lastAccessed}]."""
    folder = folder or runtime_dir()
    tabs = []
    for path in sorted(folder.glob("browser-*.sock")):
        try:
            if path.stat().st_uid != os.getuid():
                continue
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(str(path))
                s.sendall(b'{"ask": "tab"}\n')
                data = b""
                while b"\n" not in data and len(data) < 65536:
                    chunk = s.recv(8192)
                    if not chunk:
                        break
                    data += chunk
        except (ConnectionRefusedError, FileNotFoundError):
            path.unlink(missing_ok=True)  # the helper died without cleaning up
            continue
        except OSError:
            continue
        try:
            tab = json.loads(data.split(b"\n", 1)[0] or b"{}")
        except ValueError:
            continue
        url = web_url(tab.get("url")) if isinstance(tab, dict) else None
        if url:
            tabs.append({"url": url, "title": short(tab.get("title"), url), "focused": bool(tab.get("focused")),
                         "lastAccessed": tab.get("lastAccessed") if isinstance(tab.get("lastAccessed"), (int, float))
                         else 0})
    return tabs


def choose(tabs, playing):
    """What to offer: a playing video with an address, else the open tab (with the video's position
    when the browser itself plays it), else something paused. None if there's nothing."""
    with_url = [p for p in playing if web_url(p["url"])]
    for p in with_url:
        if p["status"] == "Playing":
            return from_player(p)
    if tabs:
        tab = max(tabs, key=lambda t: (t["focused"], t["lastAccessed"]))
        if is_youtube(tab["url"]):
            for p in playing:
                browser = any(b in p["name"].lower() for b in BROWSERS)
                if (browser and p["status"] in ("Playing", "Paused") and p["title"]
                        and p["title"].lower() in tab["title"].lower()):
                    return from_player({**p, "url": tab["url"], "title": p["title"]})
        return {"url": tab["url"], "title": tab["title"]}
    for p in with_url:
        if p["status"] == "Paused":
            return from_player(p)
    return None


class Handoff:
    def __init__(self, conf, publish, idle_seconds=lambda: None, log=lambda msg: print(msg, file=sys.stderr),
                 find=None, background=None):
        self.conf, self._publish, self._idle, self._log = conf, publish, idle_seconds, log
        self._find = find or (lambda: choose(ask_browsers(), players()))
        self._background = background or (lambda fn: threading.Thread(target=fn, daemon=True,
                                                                      name="handoff").start())

    def enabled(self):
        return (self.conf / "handoff-on").exists()

    def on_event(self, event, data):
        """A PhoneEvents listener: acts on phone-leave only, measured by Bluetooth (you really walked off)."""
        if event != "phone-leave" or data.get("source") != "bluetooth" or not self.enabled():
            return
        try:
            idle = self._idle()
        except Exception:
            idle = None
        if idle is not None and idle > RECENTLY_USED:
            return  # you weren't at the laptop: nothing you were just doing
        self._background(self.offer)

    def offer(self):
        try:
            item = self._find()
        except Exception as e:  # no session bus, a browser that hung up
            self._log(f"handoff: {e}")
            return None
        if not item:
            return None
        status = self._publish({"type": "continue", "value": json.dumps(item)})
        self._log(f"handoff: offered on the phone ({status})")  # never the address itself
        return status
