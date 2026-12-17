"""Call notes: your note about a caller opens while they ring, and the call is logged in it afterwards.

Keep a note per person as ~/Notes/Penger/People/<name>.md, named as the contact is on the phone. When
that person calls, the note opens in your Markdown editor; when an answered call ends, a dated line
("- 10 Dec 2026 14:02, call, 12 min") is added at the end. Nothing is created for people without a
note.

It hangs off the call events the service already has (penger_hooks): no polling, nothing loaded
until the first call. The caller's name from the phone is made a safe file name (penger_notes'
safe_title) and the file must be inside People/, so it can't point anywhere else.

The People folder is beside the synced notes, not among them: the phone's note sync covers only the
top folder, so these notes stay on the laptop.

Off by default; `penger call-notes on`.
"""
import threading
import time

FLAG = "call-notes-on"
FOLDER = "People"


def note_path(name, notes_dir=None):
    """The note for a caller's name, or None if there is no such note (or no name)."""
    import penger_notes
    if not name or not str(name).strip():
        return None
    folder = (notes_dir or penger_notes.NOTES_DIR) / FOLDER
    path = folder / f"{penger_notes.safe_title(name)}.md"
    try:
        if path.is_file() and path.resolve().parent == folder.resolve():
            return path
    except OSError:
        pass
    return None


def call_line(seconds, when=None):
    minutes = max(1, round(int(seconds) / 60))
    return f"- {time.strftime('%d %b %Y %H:%M', time.localtime(when))}, call, {minutes} min\n"


def open_note(path):
    from gi.repository import Gio
    Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)


class CallNotes:
    def __init__(self, conf, events, notes_dir=None, opener=open_note, run=None, log=lambda *_: None):
        self._conf, self._notes_dir, self._open, self._log = conf, notes_dir, opener, log
        self._run = run or (lambda fn: threading.Thread(target=fn, daemon=True, name="call-notes").start())
        events.listeners.append(self.event)

    def enabled(self):
        return (self._conf / FLAG).exists()

    def event(self, name, data):
        if name not in ("call-ringing", "call-ended") or not self.enabled():
            return
        path = note_path(data.get("name"), self._notes_dir)
        if path is None:
            return
        if name == "call-ringing":
            self._run(lambda: self._opened(path))
        elif data.get("answered") == "yes":
            self._run(lambda: self._append(path, data.get("duration", "0")))

    def _opened(self, path):
        try:
            self._open(path)
        except Exception as e:
            self._log(f"call notes: couldn't open {path.name}: {e}")

    def _append(self, path, duration):
        try:
            text = path.read_text()
            with open(path, "a") as f:
                f.write(("" if not text or text.endswith("\n") else "\n") + call_line(duration))
        except (OSError, ValueError) as e:
            self._log(f"call notes: couldn't add the call to {path.name}: {e}")
