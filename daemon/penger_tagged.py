"""At my desk, on my way out: to-dos that show up when you sit down, or when you leave.

In any synced note or list (penger_notes), an open checklist item tagged @desk ("- [ ] reply to the
landlord @desk") pops up on the laptop when you next arrive: the phone's beacon comes near, or you
unlock with the phone near, and then you touch the keyboard. Each item is its own notification with
a **Done** button, which ticks it off in the Markdown file; the phone gets it at the next note sync.
The phone's Share sheet has **At my desk**, which adds what you share to an "Inbox" list as an
@desk item.

@out items work the other way round, on the phone: when the laptop sees the phone leave, it sends
"phone-left" over the event stream, and the phone shows its own copy of the @out items. The laptop
never sends note text for this.

Costs nothing while nothing is tagged: the notes are read only on arrival, at most once per
COOLDOWN, and the wait for a keypress rides on the existing once-a-second presence moment.

On by default (only items you tag yourself ever show); `penger desk-todos off`.
"""
import re
import threading
import time

FLAG_OFF = "desk-todos-off"
COOLDOWN = 30 * 60        # seconds between two showings
ARMED_FOR = 10 * 60       # after arriving, wait this long at most for the first keypress
TYPED_WITHIN = 5          # idle below this many seconds: you're at the keyboard
MAX_SHOWN = 5
TAG = re.compile(r"(?<![\w@])@(desk|out)\b", re.I)


TICKED = []  # called after a to-do is ticked off (the daily stats)


def tagged(notes, tag):
    """[(note id, open item text)] for open checklist items carrying @tag, newest notes first."""
    import penger_notes
    found = []
    for note in notes:
        for line in note.get("body", "").splitlines():
            match = penger_notes.CHECK_LINE.match(line)
            if match and match.group(1) == " " and any(m.group(1).lower() == tag for m in TAG.finditer(line)):
                found.append((note["id"], match.group(2).strip()))
    return found


def shown_text(text):
    """The item without its tags: "reply to the landlord"."""
    return " ".join(TAG.sub("", text).split()) or text


def tick_off(store, nid, text):
    """Mark the first open item with this text done. Returns True if it was found."""
    import penger_notes
    note = next((n for n in store.list() if n["id"] == nid), None)
    if note is None:
        return False
    lines = note["body"].splitlines(keepends=True)
    for i, line in enumerate(lines):
        match = penger_notes.CHECK_LINE.match(line.rstrip("\n"))
        if match and match.group(1) == " " and match.group(2).strip() == text:
            lines[i] = line.replace("[ ]", "[x]", 1)
            store.save(nid, note["title"], note["kind"], "".join(lines))
            for fn in TICKED:
                fn()
            return True
    return False


class DeskTodos:
    def __init__(self, conf, moments, events, notify_call, publish, open_app, idle_seconds, store=None,
                 run=None, log=lambda *_: None, clock=time.monotonic):
        self._conf, self._moments, self._notify, self._publish = conf, moments, notify_call, publish
        self._open_app, self._idle, self._log, self._clock = open_app, idle_seconds, log, clock
        self._store = store
        self._run = run or (lambda fn: threading.Thread(target=fn, daemon=True, name="desk-todos").start())
        self._armed_at = None
        self._shown_at = None
        self._cards = {}          # desktop id -> (note id, item text)
        self._near = False
        events.listeners.append(self.event)
        moments.on("lock", self.lock_changed)
        moments.on("presence-tick", self.tick)
        moments.on_action(self.action_invoked)

    def enabled(self):
        return not (self._conf / FLAG_OFF).exists()

    def store(self):
        if self._store is None:
            import penger_notes
            self._store = penger_notes.NoteStore()
        return self._store

    # ---- arriving and leaving -----------------------------------------------------------------
    def event(self, name, _data):
        if name == "phone-arrive":
            self._near = True
            self.arm()
        elif name == "phone-leave":
            self._near = False
            self._publish({"type": "phone-left", "value": ""}, queue_offline=False)  # the phone shows @out

    def lock_changed(self, locked, **_):
        if not locked and self._near:
            self.arm()  # unlocked with the phone beside you: that's sitting down too

    def arm(self):
        now = self._clock()
        if self.enabled() and (self._shown_at is None or now - self._shown_at >= COOLDOWN):
            self._armed_at = now

    def tick(self, **_):
        """Each second while armed: show the items at the first keypress on an unlocked laptop."""
        if self._armed_at is None:
            return
        now = self._clock()
        if now - self._armed_at > ARMED_FOR or not self.enabled():
            self._armed_at = None
            return
        if self._moments.locked is True:
            return
        idle = self._idle()
        if idle is None or idle >= TYPED_WITHIN:
            return
        self._armed_at, self._shown_at = None, now
        self._run(self.show)

    # ---- the cards ------------------------------------------------------------------------------
    def show(self):
        try:
            items = tagged(self.store().list(), "desk")
        except OSError as e:
            return self._log(f"desk to-dos: notes unreadable: {e}")
        from gi.repository import GLib
        shown = items[:MAX_SHOWN]
        for i, (nid, text) in enumerate(shown):
            body = shown_text(text)
            if i == len(shown) - 1 and len(items) > len(shown):
                body += f"\n(and {len(items) - len(shown)} more in your notes)"
            reply = self._notify("Notify", ("Penger", 0, "task-due-symbolic", "At your desk", GLib.markup_escape_text(body),
                                            ["done", "Done", "default", "Open Notes"], {}, 0),
                                 "(susssasa{sv}i)", "(u)")
            self._cards[reply.unpack()[0]] = (nid, text)
        if items:
            self._log(f"desk to-dos: showed {min(len(items), MAX_SHOWN)}")

    def action_invoked(self, desktop_id, button_id):
        card = self._cards.pop(desktop_id, None)
        if card is None:
            return False
        if button_id == "done":
            self._run(lambda: tick_off(self.store(), *card))
        else:
            self._open_app("notes")
        return True
