"""Last seen: when and where the laptop last saw the phone. Kept only on this laptop.

"Seen" is the phone's verified Bluetooth beacon (with its signal strength) or its connection to the
service. "Where" is the Wi-Fi network the laptop was on then, which Penger already follows for
Places; there is no GPS on a laptop and none is asked of the phone.

It costs nothing extra: it listens to the once-a-second presence moment the service already has
(penger_moments) and keeps the newest sighting in memory. The file (last-seen.json) is written only
when the phone stops being seen, and otherwise at most every SAVE_EVERY seconds, so a phone lying
beside the laptop all day doesn't keep the disk busy.

On by default (it never leaves the laptop); `penger lastseen off` stops recording.
"""
import json
import time

FILE = "last-seen.json"
FLAG_OFF = "last-seen-off"
SAVE_EVERY = 600
SEEN_SECONDS = 30      # a beacon reading this recent counts as seeing the phone now


def load(conf):
    try:
        seen = json.loads((conf / FILE).read_text())
    except (OSError, ValueError):
        return None
    return seen if isinstance(seen, dict) and isinstance(seen.get("at"), (int, float)) else None


def describe(seen, now=None):
    """'Seen 14:02 today on “Home WiFi”, by Bluetooth (-70 dBm)' or 'Never seen'."""
    if not seen:
        return "Not seen yet."
    now = time.time() if now is None else now
    at = seen["at"]
    if seen.get("now"):
        when = "Here now"
    elif now - at < 60:
        when = "Seen just now"
    elif time.strftime("%Y-%m-%d", time.localtime(at)) == time.strftime("%Y-%m-%d", time.localtime(now)):
        when = f"Seen at {time.strftime('%H:%M', time.localtime(at))} today"
    else:
        when = f"Seen {time.strftime('%a %d %b, %H:%M', time.localtime(at))}"
    where = f" on “{seen['ssid']}”" if seen.get("ssid") else " off Wi-Fi"
    how = " by Bluetooth" if seen.get("how") == "bluetooth" else " connected"
    signal = f" ({seen['rssi']} dBm)" if isinstance(seen.get("rssi"), (int, float)) else ""
    return when + where + "," + how + signal + "."


class LastSeen:
    def __init__(self, conf, moments, ssid, connected, clock=time.time):
        self._conf, self._ssid, self._connected, self._clock = conf, ssid, connected, clock
        self.seen = load(conf)
        if self.seen:
            self.seen.pop("now", None)
        self._saved_at = 0.0
        self._here = False
        moments.on("presence-tick", self.tick)
        moments.on("presence", self.tick)

    def enabled(self):
        return not (self._conf / FLAG_OFF).exists()

    def tick(self, snap=None, **_):
        if not self.enabled():
            return
        snap = snap or {}
        age = snap.get("seen_seconds_ago")
        by_bluetooth = age is not None and age <= SEEN_SECONDS
        here = by_bluetooth or self._connected()
        now = self._clock()
        if here:
            rssi = snap.get("rssi") if by_bluetooth else None
            self.seen = {"at": now, "ssid": self._ssid(), "how": "bluetooth" if by_bluetooth else "connection",
                         "rssi": round(rssi) if isinstance(rssi, (int, float)) else None}
            if not self._here or now - self._saved_at >= SAVE_EVERY:
                self._save(now)
        elif self._here:
            self._save(now)  # just stopped seeing it: keep the last sighting
        self._here = here

    def _save(self, now):
        self._saved_at = now
        try:
            self._conf.mkdir(parents=True, exist_ok=True)
            tmp = self._conf / (FILE + ".tmp")
            tmp.write_text(json.dumps(self.seen))
            tmp.replace(self._conf / FILE)
        except OSError:
            pass

    def snapshot(self):
        """For /v1/status: the newest sighting, marked "now" while the phone is still seen."""
        return dict(self.seen, now=self._here) if self.seen else None


def cli(conf, args, report):
    """`penger lastseen [on|off]`: when and where the laptop last saw the phone."""
    import sys
    flag = conf / FLAG_OFF
    if args[:1] in (["on"], ["off"]) and len(args) == 1:
        conf.mkdir(parents=True, exist_ok=True)
        flag.unlink(missing_ok=True) if args[0] == "on" else flag.touch()
    elif args:
        sys.exit("usage: penger lastseen [on|off]")
    seen = None
    try:
        from penger_ui import client
        seen = (client.status() or {}).get("last_seen")
    except Exception:
        pass  # the service isn't running: the file has the last sighting it saved
    seen = seen or load(conf)
    report(f"Phone: {describe(seen)}" + ("" if not flag.exists() else "\nRecording is off (penger lastseen on)."))
