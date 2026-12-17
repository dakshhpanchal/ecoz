"""Live activities: the phone's ongoing notifications (a delivery, a ride, a timer, directions) on the laptop.

The phone sends an item when an ongoing notification with a progress bar, a running clock or
Android 16's ProgressStyle is posted or updated, and says when it is gone; it never polls, and it
sends at most one update every 2 seconds per item. Here each item is one desktop notification
that is replaced in place (replaces_id), never stacked, and closed when the phone's is dismissed.
The app's sidebar and the tray list them too.

The phone's switch is off by default (it shares notification content). On the laptop you can keep
an app out (live-apps-deny) or allow only some (live-apps-allow): package names, one per line. A
blocked app's items are refused with "blocked", so the phone stops sending them.
"""
import sys
import threading
import time

OFF_FLAG = "live-off"
ALLOW_FILE = "live-apps-allow"
DENY_FILE = "live-apps-deny"
SEEN_FILE = "live-apps-seen"
THROTTLE_SECONDS = 2.0
MAX_ITEMS = 10
MAX_SEEN = 20
MAX_FIELD = 300


def read_list(path):
    try:
        return [line.strip() for line in path.read_text().splitlines() if line.strip()]
    except OSError:
        return []


def write_list(path, names):
    path.parent.mkdir(parents=True, exist_ok=True)
    if names:
        path.write_text("".join(f"{n}\n" for n in names))
    else:
        path.unlink(missing_ok=True)


def clean(msg):
    """The phone's item, checked. Raises ValueError (or KeyError/TypeError) on anything odd."""
    key = str(msg["key"])[:300]
    package = str(msg.get("package", ""))[:200]
    if not key or not package:
        raise ValueError("bad item")
    item = {"key": key, "package": package, "app": str(msg.get("app") or package)[:80],
            "title": str(msg.get("title", ""))[:MAX_FIELD], "text": str(msg.get("text", ""))[:MAX_FIELD]}
    progress = msg.get("progress")
    if progress is not None:
        value, top = progress.get("value", 0), progress.get("max", 0)
        for n in (value, top):
            if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 10 ** 9:
                raise ValueError("bad progress")
        item["progress"] = {"value": min(value, top), "max": top,
                            "indeterminate": bool(progress.get("indeterminate", False))}
    chrono = msg.get("chrono")
    if chrono is not None:
        when = chrono.get("when")
        if isinstance(when, bool) or not isinstance(when, (int, float)) or not 0 < when < 10 ** 14:
            raise ValueError("bad chronometer")
        item["chrono"] = {"when": int(when), "countdown": bool(chrono.get("countdown", False))}
    return item


def percent(item):
    p = item.get("progress")
    if not p or p["indeterminate"] or p["max"] <= 0:
        return None
    return round(100 * p["value"] / p["max"])


def describe(item):
    """One line about the item's state: "45%", "Ends at 10:47", "Since 10:42" or ""."""
    parts = []
    if (pct := percent(item)) is not None:
        parts.append(f"{pct}%")
    chrono = item.get("chrono")
    if chrono:
        at = time.strftime("%H:%M", time.localtime(chrono["when"] / 1000))
        parts.append(f"Ends at {at}" if chrono["countdown"] else f"Since {at}")
    return " · ".join(parts)


class LiveItems:
    """The phone's live items. notify_call is PhoneNotifications._call; hidden() says to hide content."""

    def __init__(self, conf, notify_call, hidden=lambda: False, clock=time.monotonic):
        self._conf = conf
        self._call = notify_call
        self._hidden = hidden
        self._clock = clock
        self._lock = threading.Lock()
        self._items = {}     # phone key -> item, oldest first
        self._shown = {}     # phone key -> (desktop id, monotonic time shown, what was shown)
        self._muted = set()  # keys whose notification you closed here: listed, but not popped up again
        self.version = 0

    def enabled(self):
        return not (self._conf / OFF_FLAG).exists()

    def allowed(self, package):
        allow = read_list(self._conf / ALLOW_FILE)
        return package not in read_list(self._conf / DENY_FILE) and (not allow or package in allow)

    # -- from the phone --
    def report(self, msg):
        """/v1/live: {"removed": true, "key"} or an item. Replies {"blocked": true} for apps kept out."""
        if msg.get("removed"):
            self.remove(str(msg["key"])[:300])
            return {}
        item = clean(msg)
        self._remember_app(item["package"], item["app"])
        if not self.enabled() or not self.allowed(item["package"]):
            self.remove(item["key"])
            return {"blocked": True}
        with self._lock:
            self._items.pop(item["key"], None)
            self._items[item["key"]] = item
            while len(self._items) > MAX_ITEMS:
                self._drop_locked(next(iter(self._items)))
            self.version += 1
            shown = self._shown.get(item["key"])
            muted = item["key"] in self._muted
        body = self._body(item)
        if muted or (shown and (shown[2] == body or self._clock() - shown[1] < THROTTLE_SECONDS)):
            return {}  # already on screen as is, or updated a moment ago: the list has it, the banner waits
        self._show(item, shown[0] if shown else 0, body)
        return {}

    def _body(self, item):
        if self._hidden():
            return ("Live activity", "")
        return (item["title"] or item["app"], " · ".join(p for p in (item["text"], describe(item)) if p))

    def _show(self, item, replaces, body):
        from gi.repository import GLib
        hints = {"urgency": GLib.Variant("y", 0), "suppress-sound": GLib.Variant("b", True),
                 "category": GLib.Variant("s", "x-penger.live"), "resident": GLib.Variant("b", True)}
        if (pct := percent(item)) is not None:
            hints["value"] = GLib.Variant("i", pct)  # KDE draws a progress bar
        try:
            reply = self._call("Notify", (item["app"], replaces, "phone-symbolic",
                                          GLib.markup_escape_text(body[0]), GLib.markup_escape_text(body[1]),
                                          [], hints, 0), "(susssasa{sv}i)", "(u)")
        except Exception as e:  # no notification service
            print(f"live: {e}", file=sys.stderr, flush=True)
            return
        with self._lock:
            if item["key"] in self._items:
                self._shown[item["key"]] = (reply.unpack()[0], self._clock(), body)
                return
        self._close(reply.unpack()[0])  # removed while we were showing it

    def remove(self, key):
        with self._lock:
            desktop_id = self._drop_locked(key)
        if desktop_id:
            self._close(desktop_id)

    def _drop_locked(self, key):
        self._muted.discard(key)
        if self._items.pop(key, None) is not None:
            self.version += 1
        shown = self._shown.pop(key, None)
        return shown[0] if shown else None

    def _close(self, desktop_id):
        try:
            self._call("CloseNotification", (desktop_id,), "(u)", None)
        except Exception:
            pass

    def phone_disconnected(self):
        """Without the phone nothing would tell us when they end: clear them; the phone resends on reconnect."""
        with self._lock:
            keys = list(self._items)
        for key in keys:
            self.remove(key)

    def closed(self, desktop_id, reason):
        """You closed one of ours (reason 2): keep it in the list, stop popping it up."""
        if reason != 2:
            return
        with self._lock:
            for key, shown in list(self._shown.items()):
                if shown[0] == desktop_id:
                    self._muted.add(key)
                    del self._shown[key]

    def snapshot(self):
        """For the app's sidebar and the tray: [{"app", "title", "state"}], newest first."""
        with self._lock:
            items = list(self._items.values())
        hidden = self._hidden()
        return [{"app": i["app"], "title": "" if hidden else i["title"],
                 "state": "" if hidden else " · ".join(p for p in (i["text"], describe(i)) if p)[:120],
                 "percent": percent(i)} for i in reversed(items)]

    def _remember_app(self, package, app):
        """Settings lists apps seen lately, so you know the package names to allow or keep out."""
        path = self._conf / SEEN_FILE
        seen = read_list(path)
        entry = f"{package} {app}"
        if entry in seen:
            return
        seen = [s for s in seen if s.split(" ", 1)[0] != package] + [entry]
        try:
            write_list(path, seen[-MAX_SEEN:])
        except OSError:
            pass


def lines(status, limit=3):
    """The sidebar's and the tray's lines: "Uber: Arriving · 4 min · 60%", at most limit of them."""
    items = (status or {}).get("live") or []
    return [": ".join(p for p in (i.get("app"), i.get("title")) if p) + (f" · {i['state']}" if i.get("state") else "")
            for i in items[:limit]]


def command(conf):
    """`penger live [on|off]`, `penger live allow|deny <package>...`, `penger live clear`."""
    def run(args, report):
        conf.mkdir(parents=True, exist_ok=True)
        flag = conf / OFF_FLAG
        if args and args[0] in ("on", "off"):
            if args[0] == "off":
                flag.touch()
            else:
                flag.unlink(missing_ok=True)
        elif args and args[0] in ("allow", "deny") and len(args) > 1:
            path = conf / (ALLOW_FILE if args[0] == "allow" else DENY_FILE)
            names = read_list(path)
            write_list(path, names + [a for a in args[1:] if a not in names])
        elif args and args[0] == "clear":
            write_list(conf / ALLOW_FILE, [])
            write_list(conf / DENY_FILE, [])
        elif args:
            sys.exit("usage: penger live [on|off] | allow <package>... | deny <package>... | clear")
        allow, deny = read_list(conf / ALLOW_FILE), read_list(conf / DENY_FILE)
        lines = [f"Live activities from the phone are {'off' if flag.exists() else 'on'} here "
                 "(the phone app has its own switch, off by default)."]
        if allow:
            lines.append("Only from: " + ", ".join(allow))
        if deny:
            lines.append("Never from: " + ", ".join(deny))
        seen = read_list(conf / SEEN_FILE)
        if seen:
            lines.append("Seen lately: " + ", ".join(s.split(" ", 1)[0] for s in seen))
        report("\n".join(lines))
    return run
