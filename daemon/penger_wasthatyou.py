""""Was that you?": the phone asks when the laptop is unlocked, or a wrong password is typed, while you're away.

An unlock counts when the phone's beacon has been away for AWAY_SECONDS or more at that moment.
The phone gets a notification with "Lock it now" and "It was me"; "Lock it now" comes back as the
alert's one-off ID on POST /v1/was-that-you and the laptop locks at once. Nothing the phone sends
is run: the only thing it can ask for is a lock, and only for an alert the laptop issued.

Wrong passwords: the lock screen's PAM module logs "authentication failure" to your own journal.
While the screen is locked AND the phone is away, the service follows the journal with one
`journalctl --follow` process (a few MB, asleep until a line arrives). It is stopped the moment you
unlock or the phone comes back, so it never runs while you are at the laptop. Where the journal
isn't readable it finds nothing, and only the unlock alert works.

The unlock and lock moments come from penger_moments: a D-Bus signal and the beacon readings the
auto-lock already makes. Nothing here polls. It needs proximity, and stays silent unless the phone's
beacon has been near this laptop in the last HEARD_WITHIN seconds, so a phone that never sends its
beacon doesn't raise an alarm on every unlock.

On by default (it only tells your own phone something about your own laptop); `penger was-that-you off`.
"""
import getpass
import json
import secrets
import subprocess
import threading
import time

AWAY_SECONDS = 60             # the phone must have been away this long when the laptop is unlocked
HEARD_WITHIN = 12 * 3600      # ...and near this laptop at some point in this many seconds
ANSWER_SECONDS = 600          # "Lock it now" works for this long (the event's own lifetime on the stream)
FAILED_REPEAT_SECONDS = 60    # at most one wrong-password alert this often; the count says how many
JOURNAL = ["journalctl", "--follow", "--lines=0", "--output=cat", "SYSLOG_FACILITY=10"]
FLAG = "was-that-you-off"


def is_failed_login(line, user=None):
    """A PAM "authentication failure" line for this user (lock screen, login or sudo)."""
    user = user or getpass.getuser()
    return "pam_" in line and "authentication failure" in line and f"user={user}" in line.split()


class WasThatYou:
    def __init__(self, conf, moments, publish, lock, log=lambda *_: None, journal=JOURNAL, popen=subprocess.Popen):
        self._conf, self._moments, self._publish, self._lock_screen, self._log = conf, moments, publish, lock, log
        self._journal, self._popen = list(journal), popen
        self._mutex = threading.Lock()
        self._pending = {}        # alert id -> issued at (monotonic)
        self._process = None
        self._failures = 0        # wrong passwords seen and not yet reported
        self._last_failed_alert = None
        moments.on("lock", self.lock_changed)
        moments.on("presence", self.presence_changed)
        moments.on("presence-tick", self.presence_tick)

    def enabled(self):
        return not (self._conf / FLAG).exists()

    # ---- the moments ---------------------------------------------------------------------------
    def lock_changed(self, locked, now=None):
        now = time.monotonic() if now is None else now
        if not locked:
            self._stop_journal()
            if self.enabled() and self._away(now):
                self._log(f"unlocked while the phone was away for {self._moments.away_for(now):.0f}s: asking the phone")
                self.alert("unlock", now=now)
        self._sync_journal(now)

    def presence_changed(self, now=None, **_):
        self._sync_journal(now)

    def presence_tick(self, state=None, now=None, **_):
        """Each second with no change: only matters while locked with the phone away and no follower yet,
        because "away for a minute" is reached without a change of state. Two attribute reads otherwise."""
        if state == "away" and self._moments.locked is True and self._process is None:
            self._sync_journal(now)

    def _away(self, now):
        return (self._moments.away_for(now) >= AWAY_SECONDS
                and self._moments.heard_recently(HEARD_WITHIN, now))

    # ---- telling the phone ---------------------------------------------------------------------
    def alert(self, kind, count=1, now=None):
        now = time.monotonic() if now is None else now
        alert_id = secrets.token_hex(8)
        with self._mutex:
            for old in [a for a, t in self._pending.items() if now - t > ANSWER_SECONDS]:
                del self._pending[old]
            self._pending[alert_id] = now
        self._publish({"type": "was-that-you", "value": json.dumps({"id": alert_id, "kind": kind, "count": count})})
        return alert_id

    def answer(self, msg, now=None):
        """POST /v1/was-that-you: {"id": <alert id>, "answer": "lock" | "me"}."""
        now = time.monotonic() if now is None else now
        alert_id, answer = msg.get("id"), msg.get("answer")
        if not isinstance(alert_id, str) or answer not in ("lock", "me"):
            raise ValueError("bad answer")
        with self._mutex:
            issued = self._pending.pop(alert_id, None)
        if issued is None or now - issued > ANSWER_SECONDS:
            raise ValueError("unknown or expired alert")  # a 400: the phone says the laptop refused
        if answer == "me":
            self._log("the phone says it was you")
            return {"locked": False}
        self._log("locking: asked from the phone")
        if not self._lock_screen():
            raise ValueError("the desktop didn't lock")
        return {"locked": True}

    # ---- wrong passwords while away --------------------------------------------------------------
    def _sync_journal(self, now=None):
        now = time.monotonic() if now is None else now
        want = self.enabled() and self._moments.locked is True and self._away(now)
        if want and self._process is None:
            self._start_journal()
        elif not want:
            self._stop_journal()

    def _start_journal(self):
        try:
            process = self._popen(self._journal, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  stdin=subprocess.DEVNULL, text=True)
        except OSError as e:
            self._log(f"can't follow the journal: {e}")
            return
        self._process = process
        self._failures = 0
        threading.Thread(target=self._read, args=(process,), daemon=True, name="was-that-you").start()

    def _stop_journal(self):
        process, self._process = self._process, None
        if process is not None:
            process.terminate()
            self._report_failures(force=True)

    def _read(self, process):
        """Reads the journal until the process is stopped. Only the fact of a failure is kept, never the line."""
        user = getpass.getuser()
        for line in process.stdout:
            if is_failed_login(line, user):
                self.failed_login()
        process.wait()

    def failed_login(self, now=None):
        now = time.monotonic() if now is None else now
        with self._mutex:
            self._failures += 1
        self._report_failures(now=now)

    def _report_failures(self, force=False, now=None):
        now = time.monotonic() if now is None else now
        with self._mutex:
            due = self._last_failed_alert is None or now - self._last_failed_alert >= FAILED_REPEAT_SECONDS
            if not self._failures or not (due or force):
                return
            count, self._failures, self._last_failed_alert = self._failures, 0, now
        self._log(f"{count} wrong password(s) typed while the phone was away")
        self.alert("failed", count=count, now=now)
