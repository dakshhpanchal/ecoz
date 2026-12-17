"""Hooks and the phone-near target: your own scripts and systemd units react to the phone.

The daemon already knows when the phone arrives or leaves, rings, gets a text or shows a notification.
PhoneEvents turns each of those moments into three things, all cheap when unused:

  * executables in ~/.config/penger/hooks/<event>.d/ run with the details as PENGER_* environment
    variables (never on a command line, never through a shell). The folder is read only when an event
    fires, so no hooks costs nothing. A slow hook is killed after HOOK_TIMEOUT seconds, and an event that
    fires again while its hooks still run is run once more afterwards with the newest details, never piled up;
  * penger-phone-near.target is started when the phone arrives and stopped when it leaves, so a systemd
    user unit with WantedBy= and PartOf= that target runs only while the phone is around;
  * a D-Bus signal on app.penger.Phone, for programs that would rather listen than be started.

Message text (an SMS or notification body) reaches hooks and signals only with `penger hooks content on`.
"""
import collections
import os
import signal
import stat
import subprocess
import threading
import time

EVENTS = ("phone-arrive", "phone-leave", "call-ringing", "call-ended", "sms", "notification")
CONTENT_KEYS = ("text",)   # message bodies: passed on only when the user allowed it
HOOK_TIMEOUT = 30          # seconds a hook may run before it is killed
MAX_VALUE = 1000           # characters per variable
CONNECTION_GRACE = 60      # without Bluetooth: disconnected this long counts as the phone leaving
TARGET = "penger-phone-near.target"
BUS_NAME = INTERFACE = "app.penger.Phone"
OBJECT_PATH = "/app/penger/Phone"


def content_allowed(conf):
    return (conf / "hooks-content-on").exists()


def signal_name(event):
    """phone-arrive -> PhoneArrive, sms -> Sms."""
    return "".join(part.capitalize() for part in event.split("-"))


# ---- hook scripts -------------------------------------------------------------------------
class Hooks:
    def __init__(self, conf, log=print, popen=subprocess.Popen):
        self.dir = conf / "hooks"
        self._log, self._popen = log, popen
        self._lock = threading.Lock()
        self._running = set()   # events whose hooks are running now
        self._pending = {}      # event -> the newest details that arrived meanwhile

    def scripts(self, event):
        """The executables for an event, in name order. Skips anything another user could have changed."""
        folder = self.dir / f"{event}.d"
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            return []
        found = []
        uid = os.getuid()
        for path in entries:
            if path.name.startswith(".") or path.name.endswith("~"):
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or not os.access(path, os.X_OK):
                continue
            if st.st_uid != uid or st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                self._log(f"hooks: skipping {path}: not yours alone")
                continue
            found.append(path)
        return found

    def fire(self, event, env):
        """Run the event's hooks on a short-lived thread. Returns "started", "queued" or "none"."""
        if not self.scripts(event):
            return "none"
        with self._lock:
            if event in self._running:
                self._pending[event] = env  # only the newest counts
                return "queued"
            self._running.add(event)
        threading.Thread(target=self._drain, args=(event, env), daemon=True, name=f"hook-{event}").start()
        return "started"

    def _drain(self, event, env):
        while True:
            try:
                self.run_now(event, env)
            except Exception as e:  # never leave the event marked busy
                self._log(f"hooks: {event} failed: {e}")
            with self._lock:
                env = self._pending.pop(event, None)
                if env is None:
                    self._running.discard(event)
                    return

    def run_now(self, event, env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("PENGER_")}
        full.update(env)
        for script in self.scripts(event):
            try:
                proc = self._popen([str(script)], env=full, stdin=subprocess.DEVNULL, cwd=str(self.dir),
                                   start_new_session=True)
            except OSError as e:
                self._log(f"hooks: {script.name} for {event} would not start: {e}")
                continue
            try:
                code = proc.wait(timeout=HOOK_TIMEOUT)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)  # the hook and anything it started
                except OSError:
                    pass
                proc.wait()
                self._log(f"hooks: {script.name} for {event} took over {HOOK_TIMEOUT}s and was stopped")
                continue
            if code:
                self._log(f"hooks: {script.name} for {event} exited with {code}")


def hook_env(event, data):
    env = {"PENGER_EVENT": event}
    for key, value in data.items():
        if value is None:
            continue
        text = str(value).replace("\0", "")[:MAX_VALUE]
        env["PENGER_" + key.upper().replace("-", "_")] = text
    return env


# ---- D-Bus: the signals and the target ------------------------------------------------------
class SessionBus:
    """The session bus, opened on first use. Every call swallows errors: listeners are optional."""

    def __init__(self, log=print, get_bus=None):
        self._log, self._get_bus = log, get_bus
        self._bus = None
        self._named = False
        self._target_warned = False

    def bus(self):
        if self._bus is None:
            if self._get_bus is None:
                import gi
                gi.require_version("Gio", "2.0")
                from gi.repository import Gio
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            else:
                self._bus = self._get_bus()
        return self._bus

    def emit(self, event, data):
        try:
            from gi.repository import GLib
            bus = self.bus()
            if not self._named:  # a well-known sender, so listeners can match on it
                self._named = True
                bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                              "RequestName", GLib.Variant("(su)", (BUS_NAME, 4)), None, 0, 2000, None)
            bus.emit_signal(None, OBJECT_PATH, INTERFACE, signal_name(event),
                            GLib.Variant("(a{ss})", ({k: str(v) for k, v in data.items() if v is not None},)))
        except Exception as e:
            self._log(f"hooks: D-Bus signal {event} not sent: {e}")

    def target(self, start):
        """Start or stop penger-phone-near.target in the systemd user instance."""
        try:
            from gi.repository import GLib
            self.bus().call_sync("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                 "org.freedesktop.systemd1.Manager", "StartUnit" if start else "StopUnit",
                                 GLib.Variant("(ss)", (TARGET, "replace")), None, 0, 3000, None)
        except Exception as e:
            if not self._target_warned:  # e.g. not installed: say so once, not on every arrival
                self._target_warned = True
                self._log(f"hooks: {TARGET} not {'started' if start else 'stopped'}: {e}")


# ---- when has the phone arrived or left? ------------------------------------------------------
class NearWatch:
    """Turns the Bluetooth reading (or, without Bluetooth, the connection) into arrive and leave.

    It reuses auto-lock's thresholds and timings, so "left" here means what auto-lock means by
    walking away: a phone lying still beside the laptop never counts as gone.
    """

    def __init__(self):
        self.near = None             # None until the first arrival
        self._near_since = None
        self._away_since = None
        self._gone_since = None

    def tick(self, snap, connected, now=None):
        """Call about once a second. Returns ("arrive" | "leave", source) when that just happened."""
        import penger_lock as lk
        now = time.monotonic() if now is None else now
        if snap is not None:
            self._gone_since = None
            rssi, seen = snap.get("rssi"), snap.get("seen_seconds_ago")
            peak = snap.get("peak_rssi", rssi)
            if rssi is not None and rssi >= lk.NEAR_DBM:
                self._near_since = self._near_since or now
            else:
                self._near_since = None
            if self.near is not True:
                if self._near_since is not None and now - self._near_since >= lk.ARM_SECONDS:
                    self.near, self._away_since = True, None
                    return "arrive", "bluetooth"
                return None
            if (peak is not None and peak < lk.LOCK_DBM) or seen is None or seen > lk.SILENCE_SECONDS:
                self._away_since = self._away_since or now
            elif peak is not None and peak > lk.RECOVER_DBM:
                self._away_since = None
            if self._away_since is not None and now - self._away_since >= lk.LOCK_AFTER:
                self.near, self._away_since = False, None
                return "leave", "bluetooth"
            return None
        # no Bluetooth: being connected is the best sign we have
        self._near_since = self._away_since = None
        if connected:
            self._gone_since = None
            if self.near is not True:
                self.near = True
                return "arrive", "connection"
            return None
        self._gone_since = self._gone_since or now
        if self.near and now - self._gone_since >= CONNECTION_GRACE:
            self.near = False
            return "leave", "connection"
        return None


# ---- everything together --------------------------------------------------------------------
class PhoneEvents:
    MAX_SEEN = 300  # notifications remembered, so an update to one doesn't fire again

    def __init__(self, conf, log=print, popen=subprocess.Popen, get_bus=None):
        self.conf = conf
        self._log = log
        self.hooks = Hooks(conf, log, popen)
        self.dbus = SessionBus(log, get_bus)
        self.watch = NearWatch()
        self.listeners = []   # fn(event, data) inside the service: gets everything, text included
        self._lock = threading.Lock()
        self._call = None     # [number, name, answered_at or None]
        self._seen = collections.OrderedDict()  # notification key -> (title, text)
        self.sms_keys = collections.OrderedDict()  # keys of notifications that were texts (for penger status)

    def emit(self, event, data):
        for listener in self.listeners:
            try:
                listener(event, data)
            except Exception as e:
                self._log(f"hooks: listener for {event} failed: {e}")
        shared = data if content_allowed(self.conf) else {k: v for k, v in data.items() if k not in CONTENT_KEYS}
        self.dbus.emit(event, shared)
        self.hooks.fire(event, hook_env(event, shared))

    def changed(self):
        """Something the status bar shows changed, without being a hook event (a call answered, a
        notification dismissed)."""
        for listener in self.listeners:
            try:
                listener("changed", {})
            except Exception as e:
                self._log(f"hooks: listener failed: {e}")

    # ---- the daemon's inputs ------------------------------------------------------------
    def presence_tick(self, snap, connected, now=None):
        change = self.watch.tick(snap, connected, now)
        if change is None:
            return None
        kind, source = change
        self.dbus.target(kind == "arrive")
        self.emit(f"phone-{kind}", {"source": source, "rssi": snap.get("rssi") if snap else None,
                                    "distance": snap.get("state") if snap else None})
        return kind

    def call_state(self, state, number, name, now=None):
        """ringing / active / ended from the phone. call-ended says whether it was answered and for how long."""
        now = time.monotonic() if now is None else now
        with self._lock:
            call = self._call
            if state == "ringing":
                self._call = [number, name, None]
            elif state == "active":
                if call is None:  # a call made from the phone or the laptop
                    self._call = call = [number, name, None]
                call[2] = call[2] or now
            elif state == "ended":
                self._call = None
        self.changed()  # the status bar shows the call
        if state == "ringing":
            self.emit("call-ringing", {"number": number, "name": name})
        elif state == "ended" and call is not None:
            answered = call[2] is not None
            self.emit("call-ended", {"number": number or call[0], "name": name or call[1],
                                     "answered": "yes" if answered else "no",
                                     "duration": str(round(now - call[2])) if answered else "0"})

    def notification(self, key, app, package, title, text, sms=False):
        """A notification mirrored from the phone; repeats of the same one (an update) don't count."""
        with self._lock:
            if self._seen.get(key) == (title, text):
                return
            self._seen.pop(key, None)
            self._seen[key] = (title, text)
            while len(self._seen) > self.MAX_SEEN:
                self._seen.popitem(last=False)
        if sms:
            self.sms_keys[key] = True
            while len(self.sms_keys) > self.MAX_SEEN:
                self.sms_keys.popitem(last=False)
            self.emit("sms", {"key": key, "name": title, "app": app, "text": text})
        self.emit("notification", {"key": key, "app": app, "package": package, "title": title, "text": text})


SMS_PACKAGES = ("com.google.android.apps.messaging", "com.samsung.android.messaging", "com.android.mms",
                "com.android.messaging", "org.fossify.messages", "com.simplemobiletools.smsmessenger",
                "org.thoughtcrime.securesms")


def is_sms(msg):
    """The phone says so (it knows the default SMS app); older phones are judged by the app."""
    return bool(msg.get("sms")) or str(msg.get("package", "")) in SMS_PACKAGES


# ---- `penger hooks` ------------------------------------------------------------------------
def cli(conf, args, report):
    """`penger hooks [content on|off]`: list the hooks, or allow message text in them."""
    import sys
    flag = conf / "hooks-content-on"
    if args[:1] == ["content"]:
        if args[1:] in (["on"], ["off"]):
            conf.mkdir(parents=True, exist_ok=True)
            flag.touch() if args[1] == "on" else flag.unlink(missing_ok=True)
        elif args[1:]:
            sys.exit("usage: penger hooks content [on|off]")
        return report(f"Message text in hooks and D-Bus signals is {'on' if flag.exists() else 'off'}.")
    if args:
        sys.exit("usage: penger hooks [content [on|off]]")
    hooks = Hooks(conf, log=lambda _m: None)
    lines = [f"Hooks folder: {hooks.dir}  (one <event>.d folder per event)"]
    for event in EVENTS:
        names = [p.name for p in hooks.scripts(event)]
        lines.append(f"  {event + '.d':18} {', '.join(names) if names else '-'}")
    lines.append(f"Message text: {'on' if flag.exists() else 'off'}  (penger hooks content on|off)")
    report("\n".join(lines))
