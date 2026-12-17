"""The moments that "Was that you?", walk and talk and welcome back react to, in one place.

Three kinds of moment, each from something the service already does:

  * "presence": the phone's distance moved between near, mid and away. The service's existing
    one-second auto-lock loop hands every beacon snapshot to tick(); only a change of state is
    passed on, so the features do nothing between changes.
  * "lock": the screen was locked or unlocked. A D-Bus signal (ActiveChanged), subscribed on the
    service's existing signal loop; nothing is polled.
  * "call" and "notification": the phone reported a call state or a notification, as it already
    does for the call and notification mirroring.

Features subscribe with on(kind, fn). They are called on whichever thread the moment arrived on
(the auto-lock loop, the signal loop or an HTTP request), so they must be quick and thread-safe;
anything slow goes on a short-lived thread of its own.
"""
import sys
import threading
import time

SCREENSAVERS = ("org.freedesktop.ScreenSaver", "org.gnome.ScreenSaver")


class Moments:
    def __init__(self, log=lambda msg: print(msg, file=sys.stderr, flush=True)):
        self._hooks = {}
        self._lock = threading.Lock()
        self._log = log
        self.state = None          # the phone's last presence state: "near", "mid", "away" or None (not measured)
        self.since = None          # monotonic time it entered that state
        self.last_near = None      # monotonic time the phone was last near (None: never, since the service started)
        self.locked = None         # the screen's last known lock state
        self._actions = []         # (fn(desktop_id, button_id) -> bool) for buttons on our desktop notifications

    def on(self, kind, fn):
        self._hooks.setdefault(kind, []).append(fn)

    def emit(self, kind, **data):
        for fn in self._hooks.get(kind, ()):
            try:
                fn(**data)
            except Exception as e:  # one feature's hiccup must not stop the others, or the caller
                self._log(f"{kind} hook {getattr(fn, '__qualname__', fn)} failed: {e}")

    # ---- presence --------------------------------------------------------------------------------
    def tick(self, snap, now=None):
        """Called about once a second with the beacon snapshot (None while proximity is off)."""
        now = time.monotonic() if now is None else now
        state = snap.get("state") if snap else None
        with self._lock:
            if state == "near":
                self.last_near = now
            if state == self.state:
                changed = False
            else:
                old, self.state, self.since, changed = self.state, state, now, True
        if changed:
            self.emit("presence", old=old, new=state, snap=snap or {}, now=now)
        else:
            self.emit("presence-tick", state=state, snap=snap or {}, now=now)

    def away_for(self, now=None):
        """Seconds the phone has been away, or 0 if it isn't (or isn't measured)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            return now - self.since if self.state == "away" and self.since is not None else 0

    def heard_recently(self, seconds, now=None):
        """The phone's beacon has been near this laptop within [seconds]: proximity really works here."""
        now = time.monotonic() if now is None else now
        with self._lock:
            return self.last_near is not None and now - self.last_near <= seconds

    # ---- the lock screen -------------------------------------------------------------------------
    def lock_changed(self, locked):
        """Several services (and two paths on Plasma) report one change: pass each change on once."""
        locked = bool(locked)
        with self._lock:
            if locked == self.locked:
                return
            self.locked = locked
        self.emit("lock", locked=locked)

    def watch_lock(self, context=None):
        """Subscribe to the screensaver's ActiveChanged on this thread's GLib loop."""
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def on_signal(_bus, _sender, _path, _iface, _signal, params):
            self.lock_changed(params.unpack()[0])

        for iface in SCREENSAVERS:
            bus.signal_subscribe(None, iface, "ActiveChanged", None, None, Gio.DBusSignalFlags.NONE, on_signal)
        return bus

    # ---- buttons on our own desktop notifications ---------------------------------------------------
    def on_action(self, fn):
        self._actions.append(fn)

    def action_invoked(self, desktop_id, button_id):
        return any(fn(desktop_id, button_id) for fn in self._actions)


def start(moments, context, conf, publish, notify_call, connected, desktop, open_app, hide=lambda: False,
          log=lambda msg: print(msg, file=sys.stderr, flush=True)):
    """Attach the features that follow the moments. Called once, on the service's signal loop."""
    import penger_walktalk
    import penger_wasthatyou
    import penger_welcome
    try:
        moments.locked = bool(desktop.is_screen_locked())
    except Exception:
        moments.locked = None
    moments.watch_lock(context)
    features = {
        "was_that_you": penger_wasthatyou.WasThatYou(
            conf, moments, publish, lock=desktop.lock_screen, log=lambda m: log(f"was that you: {m}")),
        "walk_talk": penger_walktalk.WalkTalk(
            conf, moments, idle_seconds=desktop.idle_seconds, log=lambda m: log(f"walk and talk: {m}")),
        "welcome": penger_welcome.WelcomeBack(
            conf, moments, notify_call, publish, open_app, hide=hide, log=lambda m: log(f"welcome back: {m}")),
    }
    return features
