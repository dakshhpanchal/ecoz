"""`penger status`: the phone in Waybar, Polybar or a shell prompt, updated by events instead of polling.

The service keeps a change counter (FEED) that moves whenever something the bar shows may have
changed: the phone connecting, arriving or leaving, a call, a notification, a battery report.
`penger status --follow` holds one local request open (/v1/status/follow) and the service writes a
JSON line only when the summary actually differs, which is what Waybar's continuous `exec` expects.
Counts and sender names only, never message text.
"""
import http.client
import json
import os
import ssl
import sys
import threading
import time

KEEPALIVE_SECONDS = 60   # a blank line now and then, so a reader that went away is noticed
SETTLE_SECONDS = 0.3     # after a change, wait this long so a burst (and the state it describes) settles
RETRY_SECONDS = 5        # --follow while the service is down: try again this often, only while down


class Feed:
    """A version number that waiters can block on. No thread of its own."""

    def __init__(self):
        self._cond = threading.Condition()
        self.version = 0

    def changed(self, *_):
        with self._cond:
            self.version += 1
            self._cond.notify_all()

    def wait(self, seen, timeout):
        """Block until the version moves past [seen] or [timeout] passes; returns the version."""
        with self._cond:
            self._cond.wait_for(lambda: self.version != seen, timeout)
            return self.version


FEED = Feed()


def notifying(handler, feed=FEED):
    """Wrap a FEATURE_POSTS handler so the bar hears about what it changed."""
    def wrapped(msg):
        try:
            return handler(msg)
        finally:
            feed.changed()
    return wrapped


def summary(paired, connected, near, battery, call, notifications, sms_keys):
    """What the bar shows, as one JSON object with Waybar's keys (text, tooltip, class, percentage) and plain fields."""
    texts = [n for n in notifications if n.get("key") in sms_keys]
    senders = list(dict.fromkeys(n.get("title", "") for n in texts if n.get("title")))
    level = battery.get("level") if connected and battery else None
    charging = bool(battery.get("charging")) if connected and battery else False
    if call and call.get("state"):
        who = call.get("name") or call.get("number") or "Unknown"
        text = f"{'Ringing' if call['state'] == 'ringing' else 'On a call'}: {who}"
    elif not paired:
        text = ""
    elif not connected:
        text = "offline"
    else:
        parts = [f"{level}%" if level is not None else "connected"]
        if texts:
            parts.append(f"{len(texts)} text{'s' if len(texts) != 1 else ''}")
        text = " · ".join(parts)
    tooltip = [("Connected" if connected else "Not connected") if paired else "Not paired"]
    if near is not None:
        tooltip.append("Near the laptop" if near else "Away from the laptop")
    if level is not None:
        tooltip.append(f"Battery {level}%{' (charging)' if charging else ''}")
    if senders:
        tooltip.append("Texts from " + ", ".join(senders[:5]))
    if notifications:
        tooltip.append(f"{len(notifications)} notification{'s' if len(notifications) != 1 else ''}")
    classes = [c for c, on in (("connected", connected), ("offline", paired and not connected),
                               ("near", near is True), ("away", near is False), ("texts", bool(texts)),
                               ("ringing", bool(call and call.get("state") == "ringing")),
                               ("call", bool(call and call.get("state") == "active")),
                               ("charging", charging), ("low", level is not None and level <= 15)) if on]
    out = {"text": text, "tooltip": "\n".join(tooltip), "class": classes, "alt": classes[0] if classes else "unpaired",
           "running": True, "paired": paired, "connected": connected, "near": near, "battery": level,
           "charging": charging, "texts": len(texts), "texts_from": senders,
           "notifications": len(notifications),
           "call": {"state": call["state"], "name": call.get("name") or call.get("number") or ""} if call else None}
    if level is not None:
        out["percentage"] = level
    return out


DOWN = {"text": "", "tooltip": "Penger service not running", "class": ["down"], "alt": "down", "running": False}


def line(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


# ---- the service's side ---------------------------------------------------------------------
def stream(wfile, snapshot, feed=FEED, keepalive=KEEPALIVE_SECONDS, stop=lambda: False, settle=SETTLE_SECONDS):
    """Write a line now and then one per change, until the reader goes away (OSError) or stop() says so."""
    last, seen = None, None
    while not stop():
        seen_now = feed.version
        current = line(snapshot())
        if current != last:
            wfile.write((current + "\n").encode())
            last = current
        else:
            wfile.write(b"\n")  # nothing new: a blank line tells us whether the reader is still there
        wfile.flush()
        seen = feed.wait(seen_now, keepalive)
        if seen != seen_now and settle:
            time.sleep(settle)  # events are announced as they arrive, a moment before the state is stored
    return seen


# ---- `penger status` ------------------------------------------------------------------------
def _connect(conf, timeout):
    port = int(os.environ.get("PENGER_PORT", "8765"))
    token = (conf / "token").read_text().strip()
    ctx = ssl.create_default_context(cafile=str(conf / "cert.pem"))  # trust only the service's own certificate
    ctx.check_hostname = False
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=timeout)
    return conn, {"Authorization": f"Bearer {token}"}


def fetch(conf):
    """The bar's summary once, or DOWN."""
    try:
        conn, headers = _connect(conf, 5)
        conn.request("GET", "/v1/status/bar", headers=headers)
        resp = conn.getresponse()
        body = json.loads(resp.read() or b"{}")
        conn.close()
        return body.get("bar", DOWN) if resp.status == 200 else DOWN
    except (OSError, ValueError, ssl.SSLError, http.client.HTTPException):
        return DOWN


def follow(conf, out=sys.stdout):
    """Print a JSON line per change, for ever. Reconnects (slowly) if the service restarts."""
    last = None
    while True:
        try:
            conn, headers = _connect(conf, KEEPALIVE_SECONDS * 2)
            conn.request("GET", "/v1/status/follow", headers=headers)
            resp = conn.getresponse()
            if resp.status != 200:
                raise OSError(f"status {resp.status}")
            for raw in resp:
                text = raw.decode().strip()
                if text and text != last:
                    print(text, file=out, flush=True)
                    last = text
            raise OSError("closed")
        except (OSError, ValueError, ssl.SSLError, http.client.HTTPException):
            down = line(DOWN)
            if down != last:
                print(down, file=out, flush=True)
                last = down
            time.sleep(RETRY_SECONDS)


def human(bar):
    if not bar.get("running"):
        return "Penger service not running."
    return bar["tooltip"] + (f"\nCall: {bar['call']['state']} {bar['call']['name']}" if bar.get("call") else "")


def cli(conf, args):
    """`penger status [--json | --follow | --short]`. Prints to stdout even when not on a terminal."""
    try:
        if args == ["--follow"]:
            follow(conf)
        elif args == ["--json"]:
            print(line(fetch(conf)))
        elif args == ["--short"]:  # for a shell prompt: a dot while a text is waiting
            print("•" if fetch(conf).get("texts") else "")
        elif not args:
            print(human(fetch(conf)))
        else:
            sys.exit("usage: penger status [--json | --follow | --short]")
    except (BrokenPipeError, KeyboardInterrupt):  # the bar closed the pipe
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass

