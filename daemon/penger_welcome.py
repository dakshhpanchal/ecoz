"""Welcome back: one card when you sit down again, saying what you missed while you were away.

"Away" starts when the screen locks, or when the phone's beacon goes away while the laptop is
unlocked. It ends when you unlock, or when the phone comes near again on an unlocked laptop. If you
were gone at least MIN_AWAY_SECONDS and something happened, one desktop notification sums it up:

    While you were away (40 min): 2 texts from Mum, a missed call from Ravi,
    9 notifications from Slack and Gmail.

with **Open Texts** and **Call Ravi back** where they apply. Everything comes from what already
flows to the laptop (mirrored notifications and call states); nothing new is asked of the phone.
While away it keeps only small counters (no message text, unless the Ollama line is switched on).

The optional Ollama line: with `penger welcome-ollama on` (off by default) and a local Ollama
answering on 127.0.0.1:11434, the texts you missed are summed up in one sentence by a model on this
laptop, added to the card when it's ready. Nothing leaves the laptop, and without Ollama the card
simply has no such line. On a Public network (penger_places) the card names nobody and Ollama isn't
asked.

On by default; `penger welcome off`.
"""
import json
import re
import threading
import time

MIN_AWAY_SECONDS = 5 * 60
FLAG_OFF = "welcome-off"
FLAG_OLLAMA = "welcome-ollama-on"   # present = ask a local Ollama; it may hold the model name
OLLAMA = "http://127.0.0.1:11434"
MAX_KEPT = 200                      # bound on what is remembered while away
SMS_APPS = {"com.google.android.apps.messaging", "com.android.messaging", "com.samsung.android.messaging",
            "com.android.mms", "org.fossify.messages", "com.simplemobiletools.smsmessenger"}
DIALERS = {"com.google.android.dialer", "com.android.dialer", "com.samsung.android.dialer",
           "com.android.server.telecom"}
PHONE_NUMBER = re.compile(r"[+0-9][0-9 ()\-]{2,24}")


def _list(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _count(n, one, many):
    return f"{'a' if n == 1 else n} {one if n == 1 else many}"


class Missed:
    """What happened while you were away. Counters and names only."""

    def __init__(self):
        self.texts = {}         # sender -> count
        self.text_lines = []    # (sender, text) for the optional Ollama line only
        self.calls = []         # (name, number) of missed calls
        self.apps = {}          # app name -> count of distinct notifications
        self._seen = set()      # (key, text) already counted
        self._ringing = None    # (name, number) of the call ringing now

    def notification(self, app, package, title, text, key, keep_text=False):
        mark = (key, text if package in SMS_APPS else "")
        if mark in self._seen or len(self._seen) > MAX_KEPT:
            return
        self._seen.add(mark)
        if package in SMS_APPS:
            sender = title or "someone"
            self.texts[sender] = self.texts.get(sender, 0) + 1
            if keep_text and len(self.text_lines) < 30:
                self.text_lines.append((sender, text[:300]))
        elif package not in DIALERS:  # missed calls come from the call states instead
            self.apps[app] = self.apps.get(app, 0) + 1

    def call(self, state, number, name):
        if state == "ringing":
            self._ringing = (name, number)
        elif state == "active":
            self._ringing = None
        elif state == "ended" and self._ringing is not None:
            if len(self.calls) < MAX_KEPT:
                self.calls.append(self._ringing)
            self._ringing = None

    def empty(self):
        return not (self.texts or self.calls or self.apps)

    def summary(self, minutes, hide_names=False):
        parts = []
        total_texts = sum(self.texts.values())
        if total_texts:
            senders = sorted(self.texts, key=self.texts.get, reverse=True)
            parts.append(_count(total_texts, "text", "texts")
                         + ("" if hide_names else " from " + _list(senders[:3] + (["others"] if len(senders) > 3 else []))))
        if self.calls:
            names = list(dict.fromkeys(name or number or "an unknown number" for name, number in self.calls))
            parts.append(_count(len(self.calls), "missed call", "missed calls")
                         + ("" if hide_names else " from " + _list(names[:3] + (["others"] if len(names) > 3 else []))))
        if self.apps:
            apps = sorted(self.apps, key=self.apps.get, reverse=True)
            parts.append(_count(sum(self.apps.values()), "notification", "notifications")
                         + " from " + _list(apps[:3] + (["other apps"] if len(apps) > 3 else [])))
        return f"While you were away ({minutes} min): " + ", ".join(parts) + "."

    def call_back(self):
        """(name, number) of the latest missed call that can be dialled back, or None."""
        for name, number in reversed(self.calls):
            if number and PHONE_NUMBER.fullmatch(number):
                return name, number
        return None


class WelcomeBack:
    def __init__(self, conf, moments, notify_call, publish, open_app, hide=lambda: False,
                 log=lambda *_: None, ask_ollama=None, run=None):
        self._conf, self._moments, self._notify, self._publish = conf, moments, notify_call, publish
        self._open_app, self._hide, self._log = open_app, hide, log
        self._ask_ollama = ask_ollama or ollama_line
        self._run = run or (lambda fn: threading.Thread(target=fn, daemon=True, name="welcome-ollama").start())
        self._mutex = threading.Lock()
        self.away_since = None
        self.missed = None
        self._card = None       # (desktop id, the missed calls' call-back target, texts?)
        moments.on("lock", self.lock_changed)
        moments.on("presence", self.presence_changed)
        moments.on("notification", self.notification)
        moments.on("call", self.call)
        moments.on_action(self.action_invoked)

    def enabled(self):
        return not (self._conf / FLAG_OFF).exists()

    def _ollama_wanted(self):
        return (self._conf / FLAG_OLLAMA).exists()

    # ---- leaving and coming back --------------------------------------------------------------------
    def lock_changed(self, locked, now=None):
        if locked:
            self.leave(now)
        else:
            self.back(now)

    def presence_changed(self, new=None, now=None, **_):
        if self._moments.locked is True:
            return  # the lock decides while the screen is locked
        if new == "away":
            self.leave(now)
        elif new == "near":
            self.back(now)

    def leave(self, now=None):
        if not self.enabled():
            return
        with self._mutex:
            if self.away_since is None:
                self.away_since = time.monotonic() if now is None else now
                self.missed = Missed()

    def back(self, now=None):
        now = time.monotonic() if now is None else now
        with self._mutex:
            since, missed, self.away_since, self.missed = self.away_since, self.missed, None, None
        if since is None or missed is None or missed.empty() or now - since < MIN_AWAY_SECONDS:
            return None
        if not self.enabled():
            return None
        return self.show(missed, int((now - since) // 60))

    # ---- what happened meanwhile -------------------------------------------------------------------
    def notification(self, app="", package="", title="", text="", key="", **_):
        with self._mutex:
            if self.missed is not None:
                self.missed.notification(app, package, title, text, key, keep_text=self._ollama_wanted())

    def call(self, state, number="", name="", **_):
        with self._mutex:
            if self.missed is not None:
                self.missed.call(state, number, name)

    # ---- the card --------------------------------------------------------------------------------------
    def show(self, missed, minutes, extra=None, replaces=0):
        from gi.repository import GLib
        hidden = self._hide()
        body = missed.summary(minutes, hide_names=hidden) + (f"\n{extra}" if extra else "")
        buttons = ["default", "Open"]
        if missed.texts:
            buttons += ["texts", "Open Texts"]
        back = None if hidden else missed.call_back()
        if back:
            buttons += ["call-back", f"Call {(back[0] or back[1])[:20]} back"]
        reply = self._notify(
            "Notify", ("Penger", replaces, "user-available-symbolic", "Welcome back", GLib.markup_escape_text(body),
                       buttons, {}, 0), "(susssasa{sv}i)", "(u)")
        desktop_id = reply.unpack()[0]
        self._card = (desktop_id, back)
        self._log(f"shown after {minutes} min away")
        if extra is None and missed.text_lines and self._ollama_wanted() and not hidden:
            self._run(lambda: self._add_ollama_line(missed, minutes, desktop_id))
        return desktop_id

    def _add_ollama_line(self, missed, minutes, desktop_id):
        line = self._ask_ollama(missed.text_lines, model_hint(self._conf))
        if line and self._card and self._card[0] == desktop_id:
            self.show(missed, minutes, extra=line, replaces=desktop_id)

    def action_invoked(self, desktop_id, button_id):
        card = self._card
        if card is None or desktop_id != card[0]:
            return False
        if button_id == "texts":
            self._open_app("texts")
        elif button_id == "call-back" and card[1]:
            self._publish({"type": "call", "value": json.dumps({"action": "dial", "number": card[1][1]})},
                          queue_offline=False)
        elif button_id == "default":
            self._open_app("notifications")
        return True


def model_hint(conf):
    try:
        return (conf / FLAG_OLLAMA).read_text().strip()[:100] or None
    except OSError:
        return None


def ollama_line(text_lines, model=None, base=OLLAMA, timeout=60):
    """One sentence summing up the texts, from a local Ollama, or None if it isn't there or fails."""
    import urllib.request
    try:
        if not model:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=2) as r:
                models = json.load(r).get("models") or []
            if not models:
                return None
            model = models[0]["name"]
        prompt = ("In one short sentence, sum up what these text messages say, for their reader who was away. "
                  "No preamble.\n\n" + "\n".join(f"{sender}: {text}" for sender, text in text_lines))
        request = urllib.request.Request(f"{base}/api/generate", method="POST",
                                         data=json.dumps({"model": model, "prompt": prompt, "stream": False}).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as r:
            answer = str(json.load(r).get("response", "")).strip()
    except Exception:
        return None
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()  # reasoning models think aloud first
    answer = answer.splitlines()[0].strip() if answer else ""
    return answer[:240] or None
