"""A break that knows you moved: after a long stretch at the laptop, the phone suggests standing up.

Active time adds up while you use the laptop. At the threshold (50 minutes by default) the phone gets
one soft, low-importance notification. It isn't dismissed by a tap: it goes when the phone has really
been away from the laptop for AWAY_RESET seconds, and the count starts again. Without proximity, five
minutes untouched counts as a break instead. Skipping a break doesn't nag; it just stops counting.

No timer of its own: it rides on the existing once-a-second presence moment (penger_moments) and
asks the desktop for idle time once a CHECK_EVERY, only while switched on. If the phone isn't
connected, the reminder is a desktop notification instead.

Off by default; `penger standup on` or `penger standup <minutes>`.
"""
import json
import time

FLAG = "standup-on"          # present = on; may hold the minutes
DEFAULT_MINUTES = 50
CHECK_EVERY = 60             # seconds between two idle checks
ACTIVE_IDLE = 60             # touched within this: the last minute counts as active
BREAK_IDLE = 300             # untouched this long: a break, even with the phone beside you
AWAY_RESET = 60              # the phone away this long: a break


def minutes(conf):
    try:
        text = (conf / FLAG).read_text().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() and 5 <= int(text) <= 240 else DEFAULT_MINUTES


class StandUp:
    def __init__(self, conf, moments, publish, connected, idle_seconds, notify=None, clock=time.monotonic,
                 log=lambda *_: None):
        self._conf, self._moments, self._publish, self._connected = conf, moments, publish, connected
        self._idle, self._notify, self._clock, self._log = idle_seconds, notify, clock, log
        self.active = 0.0
        self.nudged = False
        self._checked = None
        moments.on("presence-tick", self.tick)
        moments.on("presence", self.tick)

    def tick(self, **_):
        limit = minutes(self._conf)
        if limit is None:
            return self._reset() if self.active or self.nudged else None
        now = self._clock()
        if self._moments.away_for(now) >= AWAY_RESET:
            return self._reset()
        if self._checked is not None and now - self._checked < CHECK_EVERY:
            return
        step = 0 if self._checked is None else now - self._checked
        self._checked = now
        idle = self._idle()
        if idle is None:
            return
        if idle >= BREAK_IDLE:
            return self._reset()
        if idle < ACTIVE_IDLE:
            self.active += step
        if not self.nudged and self.active >= limit * 60:
            self.nudged = True
            self._send("start", limit)

    def _reset(self):
        if self.nudged:
            self._send("done", 0)
        self.active, self.nudged, self._checked = 0.0, False, None

    def _send(self, what, limit):
        if self._connected() or what == "done":
            self._publish({"type": "stand-up", "value": json.dumps({"state": what, "minutes": limit})},
                          queue_offline=False)
        elif self._notify:
            self._notify("Time to stand up", f"{limit} minutes at the laptop. Walk away with your phone for a minute.")
        if what == "start":
            self._log(f"stand-up: {limit} minutes active")


def cli(conf, args, report):
    """`penger standup [on|off|<minutes>]`."""
    import sys
    flag = conf / FLAG
    conf.mkdir(parents=True, exist_ok=True)
    if args == ["on"]:
        flag.write_text(str(minutes(conf) or DEFAULT_MINUTES))
    elif args == ["off"]:
        flag.unlink(missing_ok=True)
    elif len(args) == 1 and args[0].isdigit() and 5 <= int(args[0]) <= 240:
        flag.write_text(args[0])
    elif args:
        sys.exit("usage: penger standup [on|off|<minutes 5-240>]")
    limit = minutes(conf)
    report(f"The stand-up nudge is on, after {limit} minutes at the laptop." if limit
           else "The stand-up nudge is off.")
