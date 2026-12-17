"""Notes and to-do lists that live on both the laptop and the phone, and sync when the phone connects.

On the laptop every note is a plain Markdown file in NOTES_DIR (default ~/Notes/Penger), so any editor
can open and change it. A to-do list is a Markdown checklist ("- [ ] milk", "- [x] eggs"). Beside the
files, a small index (.penger-sync.json) remembers each file's id, its kind, and what it looked like at
the last sync ("base"), plus tombstones for deleted notes.

Sync rule (nothing is ever lost):
  * changed on one side only: that side's version wins;
  * changed on both sides differently: both are kept; the phone's becomes a "conflict" copy;
  * deleted on one side, edited on the other: the edit wins and the note comes back;
  * deleted on one side, untouched on the other: deleted on both.

The phone sends its whole list (with a "changed" flag per note since its last sync); the laptop merges,
writes its files and answers with the final list, which the phone adopts. Both the service and the
desktop app use this module; a file lock keeps them from writing at the same time.
"""
import fcntl
import hashlib
import json
import os
import re
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

NOTES_DIR = Path(os.environ.get("PENGER_NOTES_DIR", Path.home() / "Notes" / "Penger"))
INDEX = ".penger-sync.json"
LOCK = ".penger-sync.lock"
KINDS = ("note", "todo")
MAX_BODY = 100_000        # characters per note
MAX_NOTES = 2000
MAX_TITLE = 120
TOMBSTONE_DAYS = 60
ID = re.compile(r"[A-Za-z0-9_-]{6,64}")
CHECK_LINE = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s?(.*)$")


# ---- to-do lists as Markdown checklists ----------------------------------------------------------
def parse_checklist(body):
    """[(done, text), ...]. Plain lines become open items, so turning a note into a list loses nothing."""
    items = []
    for line in body.splitlines():
        match = CHECK_LINE.match(line)
        if match:
            items.append((match.group(1) in "xX", match.group(2)))
        elif line.strip():
            items.append((False, line.strip()))
    return items


def checklist_body(items):
    return "".join(f"- [{'x' if done else ' '}] {text}\n" for done, text in items)


def looks_like_checklist(body):
    lines = [line for line in body.splitlines() if line.strip()]
    return bool(lines) and all(CHECK_LINE.match(line) for line in lines)


# ---- helpers ---------------------------------------------------------------------------------------
def digest(kind, title, body):
    return hashlib.sha256(f"{kind}\0{title}\0{body}".encode()).hexdigest()[:32]


def new_id():
    return secrets.token_urlsafe(12)


def safe_title(title):
    """A title that is also a safe file name: no folders, no hidden files, nothing unprintable."""
    title = "".join(" " if c in '/\\' else c for c in str(title) if c.isprintable() and c not in '<>:"|?*')
    title = " ".join(part for part in title.split() if part.strip(".")).strip(" .")  # no ".." path pieces
    return title[:MAX_TITLE] or "Untitled"


def check_phone_note(n):
    """Raises ValueError unless this is a well-formed note from the phone."""
    if not isinstance(n, dict) or not ID.fullmatch(str(n.get("id", ""))):
        raise ValueError("bad note id")
    if n.get("kind", "note") not in KINDS:
        raise ValueError("bad note kind")
    if not isinstance(n.get("title", ""), str) or not isinstance(n.get("body", ""), str):
        raise ValueError("bad note text")
    if len(n.get("body", "")) > MAX_BODY or len(n.get("title", "")) > 1000:
        raise ValueError("note too long")


class NoteStore:
    def __init__(self, folder=None):
        self.folder = Path(folder) if folder is not None else NOTES_DIR
        self._thread_lock = threading.Lock()

    # ---- locking and the index -------------------------------------------------------------
    @contextmanager
    def _locked(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._thread_lock, open(self.folder / LOCK, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read_index(self):
        try:
            index = json.loads((self.folder / INDEX).read_text())
            if isinstance(index.get("files"), dict) and isinstance(index.get("tombstones"), dict):
                return index
        except (OSError, ValueError, AttributeError):
            pass
        return {"files": {}, "tombstones": {}}

    def _write_index(self, index):
        tmp = self.folder / (INDEX + ".tmp")
        tmp.write_text(json.dumps(index, indent=1, sort_keys=True))
        os.replace(tmp, self.folder / INDEX)

    def _write_file(self, name, body):
        tmp = self.folder / f".{name}.tmp"
        tmp.write_text(body)
        os.replace(tmp, self.folder / name)

    # ---- what is on disk now ---------------------------------------------------------------
    def _scan(self, index):
        """{id: note} from the files, updating the index: new files get ids, vanished ones become tombstones."""
        now = time.time()
        found, files = {}, {}
        for path in sorted(self.folder.glob("*.md")):
            if path.name.startswith(".") or not path.is_file():
                continue
            try:
                body = path.read_text()
            except (OSError, UnicodeDecodeError):
                continue  # not text we can sync
            entry = index["files"].get(path.name) or {"id": new_id(), "base": None,
                                                     "kind": "todo" if looks_like_checklist(body) else "note"}
            if entry["id"] in found:  # a copied index entry: give the copy its own id
                entry = {**entry, "id": new_id(), "base": None}
            files[path.name] = entry
            found[entry["id"]] = {"id": entry["id"], "title": path.stem, "kind": entry["kind"], "body": body[:MAX_BODY],
                                  "base": entry["base"], "file": path.name, "modified": path.stat().st_mtime}
        for name, entry in index["files"].items():
            if name not in files and entry["id"] not in found and entry.get("base"):
                index["tombstones"][entry["id"]] = {"base": entry["base"], "at": now}  # deleted outside Penger
        index["files"] = files
        index["tombstones"] = {i: t for i, t in index["tombstones"].items()
                               if now - t.get("at", now) < TOMBSTONE_DAYS * 86400 and i not in found}
        return found

    def _file_for(self, index, nid, title):
        """The file name for a note's title, keeping the note's own file if the title is unchanged."""
        base = safe_title(title)
        owner = {name: e["id"] for name, e in index["files"].items()}
        n = 1
        while True:
            name = f"{base}.md" if n == 1 else f"{base} ({n}).md"
            if owner.get(name) in (None, nid) and (owner.get(name) == nid or not (self.folder / name).exists()):
                return name
            n += 1

    def _put(self, index, nid, title, kind, body, base):
        """Write one note, renaming its file if the title changed."""
        old = next((name for name, e in index["files"].items() if e["id"] == nid), None)
        name = self._file_for(index, nid, title)
        if old and old != name:
            (self.folder / old).unlink(missing_ok=True)
            del index["files"][old]
        self._write_file(name, body)
        index["files"][name] = {"id": nid, "kind": kind, "base": base}
        index["tombstones"].pop(nid, None)
        return name

    def _remove(self, index, nid, base):
        for name, e in list(index["files"].items()):
            if e["id"] == nid:
                (self.folder / name).unlink(missing_ok=True)
                del index["files"][name]
        if base:
            index["tombstones"][nid] = {"base": base, "at": time.time()}

    # ---- what the desktop app uses -----------------------------------------------------------
    def list(self):
        """Notes and lists, most recently changed first."""
        with self._locked():
            index = self._read_index()
            found = self._scan(index)
            self._write_index(index)
        return sorted(({k: v for k, v in n.items() if k != "base"} for n in found.values()),
                      key=lambda n: n["modified"], reverse=True)

    def save(self, nid, title, kind, body):
        """Create (nid=None) or update a note. Returns its id."""
        if kind not in KINDS:
            raise ValueError("bad kind")
        with self._locked():
            index = self._read_index()
            found = self._scan(index)
            nid = nid if nid in found else (nid if nid and ID.fullmatch(nid) else new_id())
            base = found[nid]["base"] if nid in found else None
            self._put(index, nid, title, kind, body[:MAX_BODY], base)
            self._write_index(index)
        return nid

    def delete(self, nid):
        with self._locked():
            index = self._read_index()
            found = self._scan(index)
            if nid in found:
                self._remove(index, nid, found[nid]["base"])
            self._write_index(index)

    # ---- sync with the phone ---------------------------------------------------------------
    def sync(self, phone_notes):
        """Merge the phone's list into the files; returns the final list for the phone to adopt."""
        if not isinstance(phone_notes, list) or len(phone_notes) > MAX_NOTES:
            raise ValueError("bad note list")
        for n in phone_notes:
            check_phone_note(n)
        phone = {n["id"]: n for n in phone_notes}

        with self._locked():
            index = self._read_index()
            laptop = self._scan(index)
            tombstones = dict(index["tombstones"])
            final = {}  # id -> (title, kind, body)

            for nid in set(laptop) | set(phone) | set(tombstones):
                here, there = laptop.get(nid), phone.get(nid)
                ours = (here["title"], here["kind"], here["body"]) if here else None
                theirs = (safe_title(there.get("title", "")), there.get("kind", "note"), there.get("body", "")) \
                    if there else None
                here_changed = here is not None and (
                    here["base"] is None or digest(here["kind"], here["title"], here["body"]) != here["base"])
                there_changed = bool(there and there.get("changed"))
                there_deleted = bool(there and there.get("deleted"))

                if here is None:
                    if there is None or there_deleted:
                        continue
                    if nid in tombstones and not there_changed:
                        continue  # deleted here, untouched on the phone: delete there too
                    final[nid] = theirs  # new on the phone, or edited there after we deleted it
                elif there is None:
                    final[nid] = ours  # new here, or the phone lost its copy
                elif there_deleted:
                    if here_changed:
                        final[nid] = ours  # edited here after the phone deleted it: keep it
                elif not there_changed or theirs == ours:
                    final[nid] = ours
                elif not here_changed:
                    final[nid] = theirs
                else:  # both changed, differently: keep both
                    final[nid] = ours
                    stamp = time.strftime("%d %b %H.%M")
                    final[new_id()] = (safe_title(f"{theirs[0]} (conflict from phone {stamp})"), theirs[1], theirs[2])

            # apply to the files
            for nid, here in laptop.items():
                if nid not in final:
                    self._remove(index, nid, here["base"])
            for nid in list(tombstones):
                if nid in final:
                    index["tombstones"].pop(nid, None)
            result = []
            for nid, (title, kind, body) in final.items():
                here = laptop.get(nid)
                if here is None or (here["title"], here["kind"], here["body"]) != (title, kind, body):
                    name = self._put(index, nid, title, kind, body, None)
                    title = name[:-3]  # the file name may have gained " (2)"
                entry = next(e for e in index["files"].values() if e["id"] == nid)
                entry["base"] = digest(kind, title, body)
                result.append({"id": nid, "title": title, "kind": kind, "body": body})
            self._write_index(index)
        return sorted(result, key=lambda n: n["title"].lower())
