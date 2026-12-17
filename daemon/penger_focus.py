"""Keep the phone quiet when it should be, and Do Not Disturb in step on both devices.

The laptop decides *why* the phone should be quiet and sends the list of reasons as a "focus"
event: "desk" (desk mode), "dnd" (you switched on the laptop's Do Not Disturb) and "meeting"
(the camera or microphone is in use). The phone owns its own Do Not Disturb: it saves its state
when the first reason arrives and puts it back exactly when the last one goes.

The other direction: when you switch on the phone's Do Not Disturb, the phone tells the laptop
(POST /v1/focus) and the laptop's banners go quiet too, until you switch it off again.

Feedback loops are avoided on both sides the same way: a change one side made itself is
recognised when it comes back as a signal and is not reported to the other side. Only changes
made by a person travel.

Everything here runs on the service's existing GLib main loop (the notification-actions thread),
driven by D-Bus and GSettings signals. Nothing is polled.
"""
import json
import time

ECHO_SECONDS = 5  # a desktop change matching what we just wrote, this soon, is our own echo


def timer(seconds, fn, context=None):
    """Call fn on this thread's GLib loop after a delay; it repeats while fn returns True.

    Not GLib.timeout_add: that attaches to the process-wide default context, which the service's
    signal loop never runs. Cancel with .destroy() on the returned source.
    """
    from gi.repository import GLib
    source = GLib.timeout_source_new(int(seconds * 1000))
    source.set_callback(lambda *_: fn())
    source.attach(context or GLib.MainContext.get_thread_default())
    return source


class Focus:
    def __init__(self, conf, desktop, publish, log=lambda *_: None):
        self._conf = conf
        self._desktop = desktop
        self._publish = publish
        self._log = log
        self.reasons = {}         # reason -> on; only reasons the user allowed on this laptop
        self._sent = None         # the list last delivered to the phone
        self._laptop_dnd = None   # the desktop's Do Not Disturb as last seen
        self._applied = None      # (value, time) of our own last write to the desktop's Do Not Disturb
        self._watch = None
        self.phone_dnd = False    # the phone's Do Not Disturb, as switched by its owner

    # ---- settings (flag files shared with the app, the tray and the CLI) ---------------------
    def dnd_sync_enabled(self):
        return not (self._conf / "dnd-sync-off").exists()

    @property
    def _mirror_flag(self):
        # Survives a restart: the laptop's Do Not Disturb is on only because the phone's is.
        return self._conf / "dnd-mirrored"

    def _mirrored(self):
        return self._mirror_flag.exists()

    def _set_mirrored(self, on):
        if on:
            self._conf.mkdir(parents=True, exist_ok=True)
            self._mirror_flag.touch()
        else:
            self._mirror_flag.unlink(missing_ok=True)

    # ---- the phone's reasons to be quiet ----------------------------------------------------
    def set_reason(self, name, on):
        if bool(on) == self.reasons.get(name, False):
            return
        self.reasons[name] = bool(on)
        self._log(f"{name} {'on' if on else 'off'}")
        self._send()

    def _send(self, force=False):
        quiet = sorted(n for n, on in self.reasons.items() if on)
        if quiet == self._sent and not force:
            return
        status = self._publish({"type": "focus", "value": json.dumps({"quiet": quiet})}, queue_offline=False)
        self._sent = quiet if status == "delivered" else None

    def resend(self):
        """The phone (re)connected: it forgot everything, so tell it again."""
        self._send(force=True)

    # ---- the laptop's Do Not Disturb ----------------------------------------------------------
    def start(self):
        """Read the current state and start following the desktop's Do Not Disturb."""
        self._laptop_dnd = self._desktop.get_dnd()
        if self._laptop_dnd is None:
            return  # this desktop has no Do Not Disturb we can see
        if self._laptop_dnd and not self._mirrored():
            self.set_reason("dnd", self.dnd_sync_enabled())
        elif not self._laptop_dnd:
            self._set_mirrored(False)  # someone switched it off while we were away
        self._watch = self._desktop.watch_dnd(self.laptop_dnd_changed)

    def laptop_dnd_changed(self, on, now=None):
        now = time.monotonic() if now is None else now
        if on == self._laptop_dnd:
            return  # several signals for one change
        self._laptop_dnd = on
        if self._applied is not None and self._applied[0] == on and now - self._applied[1] < ECHO_SECONDS:
            self._applied = None
            return  # our own change coming back: the phone already knows
        self._applied = None
        if self._mirrored():
            self._set_mirrored(False)  # you took over: it is your Do Not Disturb now
        self.set_reason("dnd", on and self.dnd_sync_enabled())

    def _write(self, on, now=None):
        if self._desktop.set_dnd(on):
            self._applied = (on, time.monotonic() if now is None else now)
            return True
        return False

    def phone_dnd_changed(self, on, now=None):
        """The phone's owner switched its Do Not Disturb (never Penger: the phone filters its own echoes)."""
        self.phone_dnd = bool(on)
        if not self.dnd_sync_enabled():
            return
        current = self._desktop.get_dnd()
        if current is None:
            return
        if on and not current:
            if self._write(True, now):
                self._set_mirrored(True)
                self._log("laptop banners off: the phone is in Do Not Disturb")
        elif not on and self._mirrored():
            if current:
                self._write(False, now)
            self._set_mirrored(False)
            self._log("laptop banners back on")

    def sync_setting_changed(self):
        """dnd-sync was switched: start or stop counting the laptop's Do Not Disturb."""
        enabled = self.dnd_sync_enabled()
        self.set_reason("dnd", bool(enabled and self._laptop_dnd and not self._mirrored()))
        if not enabled and self._mirrored():
            self._write(False)
            self._set_mirrored(False)


def parse_phone_report(raw):
    """Body of POST /v1/focus: {"dnd": true|false}. Returns the bool, or raises ValueError."""
    msg = json.loads(raw)
    if not isinstance(msg, dict) or not isinstance(msg.get("dnd"), bool):
        raise ValueError("bad focus report")
    return msg["dnd"]


class FocusService:
    """Runs Focus on the service's GLib main loop and lets other threads hand it work safely.

    Settings live in flag files that the app, the tray and the CLI change behind the service's
    back, so one file monitor on the settings folder (inotify, no polling) re-reads them.
    """

    def __init__(self, conf, context, desktop, publish, log=lambda *_: None):
        self.conf, self.context, self.desktop, self.log = conf, context, desktop, log
        self.focus = Focus(conf, desktop, publish, log)
        self._settings_hooks = [self.focus.sync_setting_changed]
        self._connected_hooks = [self.focus.resend]
        self._disconnected_hooks = []
        self._monitor = None
        self._pending = None

    def start(self):
        from gi.repository import Gio
        self.focus.start()
        self.conf.mkdir(parents=True, exist_ok=True)
        self._monitor = Gio.File.new_for_path(str(self.conf)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self._monitor.connect("changed", self._conf_changed)

    def on_settings_changed(self, hook):
        self._settings_hooks.append(hook)

    def on_phone_connected(self, hook):
        self._connected_hooks.append(hook)

    def on_phone_disconnected(self, hook):
        self._disconnected_hooks.append(hook)

    def _conf_changed(self, *_):
        if self._pending:
            return
        self._pending = timer(0.3, self._settings_changed, self.context)  # one re-read per burst of writes

    def _settings_changed(self):
        self._pending = None
        for hook in self._settings_hooks:
            try:
                hook()
            except Exception as e:  # one feature's hiccup must not stop the others
                self.log(f"settings error: {e}")
        return False

    def call_soon(self, fn, *args):
        """Run fn(*args) on the main loop's thread. Safe to call from any thread."""
        from gi.repository import GLib

        def run():
            try:
                fn(*args)
            except Exception as e:
                self.log(f"error: {e}")
            return False

        source = GLib.idle_source_new()
        source.set_callback(run)
        source.attach(self.context)

    # ---- entry points for the service's other threads ------------------------------------------
    def phone_connected(self):
        for hook in self._connected_hooks:
            self.call_soon(hook)

    def phone_disconnected(self):
        for hook in self._disconnected_hooks:
            self.call_soon(hook)

    def in_meeting(self):
        return bool(self.focus.reasons.get("meeting"))

    def phone_dnd(self, on):
        self.call_soon(self.focus.phone_dnd_changed, on)
