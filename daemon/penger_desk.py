"""Desk mode: you are at the laptop with your phone beside it, so the phone keeps quiet.

The phone goes into Do Not Disturb (see penger_focus) and its notifications show up on the laptop
instead, through notification mirroring. "At the laptop" means both:

  * the phone's beacon says it is near (penger_presence), and
  * the laptop is in use: unlocked, and touched within the last minute.

Leaving is deliberately slower than entering, so a pause to read or think doesn't flip the phone
back and forth: desk mode ends when the phone is away, the screen locks, the laptop has been
untouched for five minutes, or the phone disconnects.

There is no signal for "phone near", so this re-checks every DESK_TICK seconds, and only while
desk mode is on and the phone is connected. Each check reads the beacon's last reading and, only
when the phone is close, asks the desktop for idle time: one D-Bus call.
"""
ACTIVE_IDLE = 60       # touched within this many seconds: you are using the laptop
AWAY_IDLE = 300        # untouched for this long: you have stepped away even if the phone stayed
DESK_TICK = 10


class Desk:
    def __init__(self, presence, idle_seconds, is_locked):
        self._presence, self._idle, self._is_locked = presence, idle_seconds, is_locked
        self.active = False

    def evaluate(self):
        """Returns whether desk mode should be on now."""
        snap = self._presence()
        state = snap.get("state") if snap else None
        if state is None or state == "away" or self._is_locked():
            self.active = False
            return False
        idle = self._idle()
        if idle is None:  # unknown: never assume you are here
            self.active = False
        elif state == "near" and idle < ACTIVE_IDLE:
            self.active = True
        elif idle >= AWAY_IDLE:
            self.active = False
        return self.active  # in between: stay as we were


def attach(service, presence, connected, idle_seconds=None, is_locked=None):
    """Drive the "desk" reason of a penger_focus.FocusService."""
    from penger_focus import timer
    if idle_seconds is None or is_locked is None:
        import penger_lock
        idle_seconds = idle_seconds or penger_lock.idle_seconds
        is_locked = is_locked or penger_lock.screen_is_locked
    desk = Desk(presence, idle_seconds, is_locked)
    state = {"timer": None}

    def wanted():
        return not (service.conf / "desk-off").exists() and connected()

    def tick():
        keep = wanted()
        service.focus.set_reason("desk", keep and desk.evaluate())
        if not keep:
            desk.active = False
            state["timer"] = None
        return keep

    def kick():
        """A phone connected or a setting changed: check now, and keep checking while it matters."""
        if tick() and not state["timer"]:
            state["timer"] = timer(DESK_TICK, tick, service.context)

    service.on_settings_changed(kick)
    service.on_phone_connected(kick)
    return desk
