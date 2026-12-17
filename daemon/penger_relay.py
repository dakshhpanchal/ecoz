"""Asking the phone for things it holds (recent photos, the call log) and waiting for its answer.

The laptop's app talks to the local service; the service forwards each question to the phone as an
"ask" event on the stream it already keeps open, and hands back what the phone posts to
/v1/ask/response (a JSON answer) or /v1/ask/upload (a file, such as a full-size photo). Answers are
passed straight through and kept in memory only; an uploaded file goes to a private cache folder
that holds only the last few.

The phone may only answer a question that is waiting: every question carries a random id, and an
answer or upload without a matching one is refused.
"""
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlparse

MAX_ANSWER = 4 << 20        # thirty thumbnails as base64 fit easily
MAX_UPLOAD = 64 << 20       # one full-size photo
KEEP_FILES = 6              # uploads kept in the cache folder; older ones are deleted
UPLOAD_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "heic", "heif", "gif", "avif", "dng"}
STALL_SECONDS = 60


def read_json(request, limit):
    """The request's JSON object body, or None if it is missing, too big or not an object."""
    try:
        length = int(request.headers.get("Content-Length", "0"))
        if not 0 < length <= limit:
            return None
        msg = json.loads(request.rfile.read(length))
    except (ValueError, OSError):
        return None
    return msg if isinstance(msg, dict) else None


def query(request):
    """The request's ?key=value parameters, one value each."""
    return {k: v[0] for k, v in parse_qs(urlparse(request.path).query).items()}


def local_only(handler):
    """A FEATURE_REQUESTS handler for the laptop's own app and CLI: refused for anyone else, the phone included."""
    def wrapped(request):
        if not request._is_local():
            return request._json(403, {"ok": False, "error": "local only"})
        return handler(request)
    wrapped.__name__ = getattr(handler, "__name__", "local")
    return wrapped


def upload_name(raw):
    """A safe base name for an uploaded file, with an image extension we allow, or None."""
    name = os.path.basename(str(raw or "").replace("\\", "/"))
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"|?*').strip(" .")[:150]
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or ext.lower() not in UPLOAD_EXTENSIONS:
        return None
    return name


class Relay:
    def __init__(self, publish, cache_dir, clock=time.monotonic):
        self._publish = publish     # Hub.publish
        self._cache = cache_dir
        self._clock = clock
        self._lock = threading.Lock()
        self._waiting = {}          # question id -> [event, answer, wants_upload]

    def ask(self, question, timeout=20, upload=False):
        """Send one question to the phone and wait. Returns the phone's answer, or {"ok": False, "error"}."""
        if "id" in question:
            raise ValueError("'id' is the relay's own key")
        question_id = secrets.token_hex(8)
        slot = [threading.Event(), None, upload]
        with self._lock:
            self._waiting[question_id] = slot
        try:
            status = self._publish({"type": "ask", "value": json.dumps({**question, "id": question_id})},
                                   queue_offline=False)
            if status != "delivered":
                return {"ok": False, "error": "The phone isn't connected."}
            if not slot[0].wait(timeout):
                return {"ok": False, "error": "The phone didn't answer."}
            answer = slot[1]
            return answer if isinstance(answer, dict) else {"ok": False, "error": "The phone sent a bad answer."}
        finally:
            with self._lock:
                self._waiting.pop(question_id, None)

    def _answer(self, question_id, answer, upload=False):
        with self._lock:
            slot = self._waiting.get(question_id)
            if slot is None or (upload and not slot[2]):
                return False
        slot[1] = answer
        slot[0].set()
        return True

    # ---- the phone's side --------------------------------------------------------------
    def handle_answer(self, request):
        """Phone -> laptop: POST /v1/ask/response, a JSON answer carrying the question's id."""
        msg = read_json(request, MAX_ANSWER)
        if msg is None or not isinstance(msg.get("id"), str):
            return request._json(400, {"ok": False, "error": "bad request"})
        question_id = msg.pop("id")
        request._json(200, {"ok": self._answer(question_id, msg)})

    def handle_upload(self, request):
        """Phone -> laptop: POST /v1/ask/upload?id=...&name=..., the file a question asked for."""
        params = query(request)
        question_id, name = params.get("id", ""), upload_name(params.get("name"))
        with self._lock:
            slot = self._waiting.get(question_id)
        try:
            length = int(request.headers.get("Content-Length", ""))
        except ValueError:
            return request._json(411, {"ok": False, "error": "length required"})
        if slot is None or not slot[2] or name is None or not 0 < length <= MAX_UPLOAD:
            return request._json(403, {"ok": False, "error": "nobody asked for that"})
        try:
            path = self._store(request, name, length)
        except OSError:
            self._answer(question_id, {"ok": False, "error": "The photo didn't arrive."}, upload=True)
            return request._json(400, {"ok": False, "error": "transfer failed"})
        self._answer(question_id, {"ok": True, "path": str(path), "name": name}, upload=True)
        request._json(200, {"ok": True})

    def _store(self, request, name, length):
        self._cache.mkdir(parents=True, exist_ok=True)
        os.chmod(self._cache, 0o700)
        folder = self._cache / secrets.token_hex(4)  # its own folder, so the file keeps the phone's name
        folder.mkdir(mode=0o700)
        path = folder / name
        request.connection.settimeout(STALL_SECONDS)
        remaining = length
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                while remaining:
                    chunk = request.rfile.read(min(1 << 20, remaining))
                    if not chunk:
                        raise OSError("connection ended early")
                    out.write(chunk)
                    remaining -= len(chunk)
        except OSError:
            path.unlink(missing_ok=True)
            folder.rmdir()
            raise
        self._prune()
        return path

    def _prune(self):
        """Keep only the newest few uploads."""
        folders = sorted((p for p in self._cache.iterdir() if p.is_dir() and re.fullmatch(r"[0-9a-f]{8}", p.name)),
                         key=lambda p: p.stat().st_mtime, reverse=True)
        for old in folders[KEEP_FILES:]:
            for f in old.iterdir():
                f.unlink(missing_ok=True)
            old.rmdir()

    def is_upload(self, path):
        """True if path is a file this relay stored (the app may only ask to copy those)."""
        try:
            real = os.path.realpath(path)
            return os.path.dirname(os.path.dirname(real)) == os.path.realpath(self._cache) and os.path.isfile(real)
        except (OSError, TypeError, ValueError):
            return False
