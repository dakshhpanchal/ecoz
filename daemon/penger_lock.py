"""Lock the laptop when the paired phone walks away.

Decision logic only depends on four small functions (presence, lock state, idle time, lock), so
it can be tested with simulated phone movements. The rules are deliberately cautious:

  * it arms only after the phone has been seen near for a few seconds while the laptop was
    unlocked, so a dead or absent phone never locks you out of a session you started;
  * the phone must stay clearly away (weak signal) for LOCK_AFTER seconds, so a dip from your
    body shadowing the phone does not trigger it;
  * it never locks while you are actively using the machine (idle shorter than IDLE_BEFORE_LOCK);
  * after locking it disarms until the phone has been near again.
"""
import time

LOCK_DBM = -84            # weaker than this counts as away (the phone is still heard faintly in the next room)
RECOVER_DBM = -78         # stronger than this cancels an away countdown (hysteresis)
NEAR_DBM = -72            # stronger than this arms the lock (a phone beside the laptop can read -68)
ARM_SECONDS = 5           # near for this long before auto-lock is armed
LOCK_AFTER = 30           # away for this long before locking (the Settings page promises about half a minute)
SILENCE_SECONDS = 60      # not heard at all for this long also counts as away (normal gaps reach ~27 s)
SILENCE_AFTER_NEAR = 180  # ...but 3 minutes if it was last heard strong: walking away fades the signal first,
                          # while a phone that vanishes from beside the laptop is the laptop's Wi-Fi/Bluetooth
                          # chip missing it (seen on an Intel AX211 while streaming), not the phone leaving
IDLE_BEFORE_LOCK = 30     # do not lock while the user has touched the machine within this many seconds
                          # (reading a page for 10 s is still working at the laptop)


class AutoLock:
    def __init__(self, presence, is_locked, idle_seconds, lock, log=lambda *_: None, lock_after=lambda: LOCK_AFTER):
        self._presence, self._is_locked, self._idle, self._lock, self._log = presence, is_locked, idle_seconds, lock, log
        self._lock_after = lock_after  # shorter on a public network (penger_places)
        self.armed = False
        self._near_since = None
        self._away_since = None
        self._last_peak = None  # the strongest reading when the phone was last heard

    def tick(self, now=None):
        """Call about once a second. Returns "locked" if it locked the screen this tick."""
        now = time.monotonic() if now is None else now
        snap = self._presence()
        if snap is None or self._is_locked():
            self.armed, self._near_since, self._away_since = False, None, None
            return None
        rssi, seen_ago = snap.get("rssi"), snap.get("seen_seconds_ago")
        # away is judged on the strongest recent reading, not the median: a phone beside the laptop
        # fades to -90 dBm for a while, but one strong reading proves it is still here
        peak = snap.get("peak_rssi", rssi)
        if peak is not None:
            self._last_peak = peak

        # arming: the phone has to be close for a moment while we are unlocked
        if rssi is not None and rssi >= NEAR_DBM:
            self._near_since = self._near_since or now
            if not self.armed and now - self._near_since >= ARM_SECONDS:
                self.armed = True
                self._log("auto-lock armed: phone is near")
        else:
            self._near_since = None
        if not self.armed:
            return None

        weak = peak is not None and peak < LOCK_DBM
        quiet_for = SILENCE_AFTER_NEAR if self._last_peak is not None and self._last_peak >= NEAR_DBM else SILENCE_SECONDS
        silent = seen_ago is None or seen_ago > quiet_for
        if weak or silent:
            self._away_since = self._away_since or now
        elif peak is not None and peak > RECOVER_DBM:
            self._away_since = None
        if self._away_since is None or now - self._away_since < self._lock_after():
            return None

        idle = self._idle()
        if idle is not None and idle < IDLE_BEFORE_LOCK:
            return None  # you are at the keyboard: whatever the phone is doing, you are here
        self._log(f"locking: phone away for {now - self._away_since:.0f}s (signal {rssi}, idle {idle}s)")
        self.armed, self._away_since = False, None
        self._lock()
        return "locked"


# ---- the real inputs (Desktop abstraction) -----------------------------------------------
def _get_desktop():
    try:
        from .desktop import get_desktop
        return get_desktop()
    except (ImportError, ValueError):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from desktop import get_desktop
        return get_desktop()


def screen_is_locked():
    return _get_desktop().is_screen_locked()


def idle_seconds():
    return _get_desktop().idle_seconds()


def lock_screen():
    return _get_desktop().lock_screen()



# ---- suspend after walking away ------------------------------------------------------------
SUSPEND_AFTER_MINUTES = 15   # default wait after an auto-lock, while the phone stays away


class WalkAwaySuspend:
    """After Penger locked the laptop because the phone left, suspend it if you stay away.

    Only an auto-lock starts the countdown, never a lock you did yourself. It is cancelled when the
    screen is unlocked or the phone comes near again, and it suspends only if the phone is still
    away at that moment and nothing is busy (a meeting). Off unless the user switched it on.
    """

    def __init__(self, presence, is_locked, suspend, minutes, busy=lambda: False, log=lambda *_: None):
        self._presence, self._is_locked, self._suspend = presence, is_locked, suspend
        self._minutes, self._busy, self._log = minutes, busy, log
        self.locked_at = None

    def autolocked(self, now=None):
        if self._minutes() is not None:
            self.locked_at = time.monotonic() if now is None else now

    def tick(self, now=None):
        """Call about once a second. Returns "suspended" if it suspended this tick."""
        if self.locked_at is None:
            return None
        now = time.monotonic() if now is None else now
        minutes = self._minutes()
        snap = self._presence()
        if minutes is None or snap is None or snap.get("state") == "near" or not self._is_locked():
            self.locked_at = None  # switched off, or you are back
            return None
        if now - self.locked_at < minutes * 60 or snap.get("state") != "away" or self._busy():
            return None
        self.locked_at = None
        self._log(f"suspending: phone still away {minutes} min after locking")
        self._suspend()
        return "suspended"


def suspend_minutes(flag):
    """The suspend-on flag file: absent = off; it may hold the minutes to wait."""
    try:
        text = flag.read_text().strip()
    except OSError:
        return None
    try:
        return max(1, min(240, int(text)))
    except ValueError:
        return SUSPEND_AFTER_MINUTES


def suspend_now():
    """Ask logind to suspend. Allowed for the active session's user without a password on most systems."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    Gio.bus_get_sync(Gio.BusType.SYSTEM).call_sync(
        "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "Suspend",
        GLib.Variant("(b)", (False,)), None, Gio.DBusCallFlags.NONE, 10000, None)
