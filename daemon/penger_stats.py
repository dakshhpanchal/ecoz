"""Today's numbers: desk time, files, texts, replies, to-dos and the streak. Local only.

Everything is counted from events the service already sees (transfers finishing, a text sent, a
reply, a to-do ticked) plus the once-a-second presence tick it already has, so nothing here wakes
the laptop. Counters reset at midnight; the streak (consecutive days with desk time) is kept.
The file is written at most once a minute, and when the service stops.
"""
import json
import os
import threading
import time
from pathlib import Path

COUNTERS = ("files_sent", "files_received", "replies", "texts_sent", "todos_done")
WRITE_EVERY = 60       # seconds between disk writes
ACTIVE_IDLE = 60       # touched within this many seconds: you are using the laptop (as penger_desk)
CHECK_EVERY = 10       # seconds between "are you at the desk" checks (one idle query each)
MAX_CREDIT = 15        # one check never credits more than this, so a suspended laptop adds nothing


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


class Stats:
    def __init__(self, path, idle_seconds=None, is_locked=None, clock=time.time, mono=time.monotonic):
        self._path, self._clock, self._mono = Path(path), clock, mono
        self._idle, self._is_locked = idle_seconds, is_locked
        self._lock = threading.Lock()
        self._dirty = False
        self._written = 0.0
        self._last_check = None
        self.publish = None      # fn(snapshot): tells the phone; set by the service
        self._pushed = None      # (monotonic time, snapshot) of the last push
        self._load()

    def _load(self):
        try:
            data = json.loads(self._path.read_text())
            if not isinstance(data, dict):
                raise ValueError
            self._data = {
                "date": str(data.get("date", "")),
                "desk_seconds": float(data.get("desk_seconds", 0) or 0),
                "streak": int(data.get("streak", 0) or 0),
                "last_desk_day": str(data.get("last_desk_day", "")),
                **{k: int(data.get(k, 0) or 0) for k in COUNTERS},
            }
        except (OSError, ValueError, TypeError):
            self._data = {"date": "", "desk_seconds": 0.0, "streak": 0, "last_desk_day": "",
                          **{k: 0 for k in COUNTERS}}

    def _roll(self, now):
        today = day(now)
        if self._data["date"] != today:
            self._data.update(date=today, desk_seconds=0.0, **{k: 0 for k in COUNTERS})
            self._dirty = True

    # ---- counting ---------------------------------------------------------------------------
    def bump(self, key, n=1):
        if key not in COUNTERS:
            return False
        with self._lock:
            now = self._clock()
            self._roll(now)
            self._data[key] += n
            self._dirty = True
            self._maybe_write(now)
        self.push()
        return True

    def add_desk(self, seconds):
        with self._lock:
            now = self._clock()
            self._roll(now)
            d = self._data
            if d["last_desk_day"] != d["date"]:
                d["streak"] = d["streak"] + 1 if d["last_desk_day"] == day(now - 86400) else 1
                d["last_desk_day"] = d["date"]
            d["desk_seconds"] += seconds
            self._dirty = True
            self._maybe_write(now)
        self.push()

    def on_tick(self, state=None, **_):
        """The once-a-second presence tick (MOMENTS "presence-tick"): credit desk time every CHECK_EVERY s."""
        mono = self._mono()
        if self._last_check is None or mono - self._last_check >= MAX_CREDIT * 4:
            self._last_check = mono  # first tick, or a long gap (suspend): start over without crediting
            return
        if mono - self._last_check < CHECK_EVERY:
            return
        elapsed, self._last_check = mono - self._last_check, mono
        if state != "near" or not self._idle or (self._is_locked and self._is_locked()):
            return
        idle = self._idle()
        if idle is not None and idle < ACTIVE_IDLE:
            self.add_desk(min(elapsed, MAX_CREDIT))

    # ---- reading and writing ----------------------------------------------------------------
    def snapshot(self):
        with self._lock:
            now = self._clock()
            self._roll(now)
            d = self._data
            alive = d["last_desk_day"] in (d["date"], day(now - 86400))
            return {"desk_minutes": int(d["desk_seconds"] // 60), **{k: d[k] for k in COUNTERS},
                    "streak_days": d["streak"] if alive else 0}

    def push(self, force=False):
        """Tell the phone when the numbers changed, at most once a minute (force: it just connected)."""
        if self.publish is None:
            return
        snap, mono = self.snapshot(), self._mono()
        with self._lock:
            last = self._pushed
            if not force and last is not None and (last[1] == snap or mono - last[0] < WRITE_EVERY):
                return
            self._pushed = (mono, snap)
        self.publish(snap)

    def _maybe_write(self, now):
        if self._dirty and now - self._written >= WRITE_EVERY:
            self._write(now)

    def _write(self, now):
        self._written = now  # on failure too: try again in a minute, not on every event
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(json.dumps(self._data))
            os.replace(tmp, self._path)
            self._dirty = False
        except OSError:
            pass

    def flush(self):
        with self._lock:
            if self._dirty:
                self._write(self._clock())


def cli(conf, args, report, fetch=None):
    """`penger stats`: today's numbers, from the running service (or the file when it is stopped)."""
    snap = None
    try:
        if fetch is None:
            from penger_ui import client
            fetch = client.status
        snap = fetch().get("stats")
    except Exception:
        pass
    if snap is None:
        snap = Stats(Path(conf) / "stats.json").snapshot()
    if args and args[0] == "--json":
        return report(json.dumps(snap))
    report(f"Today: {snap['desk_minutes']} min at the desk, {snap['files_sent']} files sent, "
           f"{snap['files_received']} received, {snap['texts_sent']} texts sent, {snap['replies']} replies, "
           f"{snap['todos_done']} to-dos done. Streak: {snap['streak_days']} days.")
