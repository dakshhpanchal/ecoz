"""Browse the phone's files from the laptop's file manager, as a WebDAV folder named "Phone".

The phone shares one folder you pick in its app (Android's folder picker, so it sees nothing else).
It never listens on the network: like everything in Penger, it is the client. While you browse,
this service runs a small WebDAV server on 127.0.0.1 only, and turns each request from the file
manager into an event on the stream the phone already keeps open; the phone answers over the same
pinned TLS link, with the same token:

    Files/Dolphin --WebDAV--> 127.0.0.1:8766 (this module) --/v1/events--> phone
                                                     <--/v1/dav/answer, /v1/dav/data--

Who may use the local server: only processes of this user. Every connection's owner is looked up
in /proc/net/tcp, so another account on the laptop is refused without any password to leak.

It runs only between "open" and "close": `penger phone-files open`, the app's button, or the first
use after switching it on. It closes after IDLE_SECONDS without a request, when the phone
disconnects, or with `penger phone-files close`; the phone forgets the session the same way.
Reading is the default; changing files needs a second switch on both the laptop and the phone.
"""
import html
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

DAV_PORT = int(os.environ.get("PENGER_DAV_PORT", str(int(os.environ.get("PENGER_PORT", "8765")) + 1)))
IDLE_SECONDS = 15 * 60      # no request for this long: unmount, and the phone stops serving
ANSWER_TIMEOUT = 20         # seconds the phone has to answer one request
TRANSFER_TIMEOUT = 3600     # a whole file, once it is moving
MAX_ANSWER = 8 << 20        # a folder listing of several thousand files
CHUNK = 1 << 20
WRITE_METHODS = ("PUT", "MKCOL", "DELETE", "MOVE")


def enabled(conf):
    return (conf / "phone-files-on").exists()


def write_enabled(conf):
    return (conf / "phone-files-write-on").exists()


# ---- who is connecting ----------------------------------------------------------------------
def _hex_addr(ip, port):
    a, b, c, d = (int(x) for x in ip.split("."))
    return f"{d:02X}{c:02X}{b:02X}{a:02X}:{port:04X}"


def peer_uid(client, server_port, tcp_table=None):
    """The uid owning the client end of a loopback TCP connection, from /proc/net/tcp, or None."""
    if tcp_table is None:
        try:
            tcp_table = Path("/proc/net/tcp").read_text()
        except OSError:
            return None
    local, remote = _hex_addr(client[0], client[1]), _hex_addr("127.0.0.1", server_port)
    for line in tcp_table.splitlines()[1:]:
        fields = line.split()
        if len(fields) > 7 and fields[1] == local and fields[2] == remote:
            return int(fields[7])
    return None


# ---- paths --------------------------------------------------------------------------------
def split_path(raw):
    """URL path -> list of names, or None if it tries to leave the shared folder."""
    parts = []
    for part in unquote(urlparse(raw).path).split("/"):
        if part in ("", "."):
            continue
        if part == ".." or "\0" in part or len(part) > 255:
            return None
        parts.append(part)
    return parts


def href(parts, is_dir):
    path = "/" + "/".join(quote(p) for p in parts)
    return path + "/" if is_dir and parts else path


def http_date(ms):
    return formatdate((ms or 0) / 1000, usegmt=True)


def propfind_xml(parts, entry, children):
    """A 207 Multi-Status body for one entry and its children."""
    def response(entry_parts, e):
        is_dir = bool(e.get("dir"))
        props = [f"<D:displayname>{html.escape(str(e.get('name') or 'Phone'))}</D:displayname>",
                 "<D:resourcetype><D:collection/></D:resourcetype>" if is_dir else "<D:resourcetype/>",
                 f"<D:getlastmodified>{http_date(e.get('mtime'))}</D:getlastmodified>"]
        if not is_dir:
            props.append(f"<D:getcontentlength>{int(e.get('size') or 0)}</D:getcontentlength>")
            props.append(f"<D:getcontenttype>{html.escape(str(e.get('type') or 'application/octet-stream'))}"
                         "</D:getcontenttype>")
        return (f"<D:response><D:href>{html.escape(href(entry_parts, is_dir))}</D:href><D:propstat><D:prop>"
                + "".join(props) + "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")

    body = [response(parts, entry)]
    for child in children or ():
        name = str(child.get("name") or "")
        if name and "/" not in name and name not in (".", ".."):
            body.append(response(parts + [name], child))
    return ('<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">' + "".join(body)
            + "</D:multistatus>").encode()


def parse_range(header, size):
    """(offset, length) for a single "bytes=a-b" range, (0, size) for none, or None if unsatisfiable."""
    if not header:
        return 0, size
    if not header.startswith("bytes=") or "," in header:
        return 0, size  # several ranges: send it all, which is allowed
    start, _, end = header[6:].strip().partition("-")
    try:
        if start == "":
            n = int(end)
            if n <= 0:
                return None
            return max(0, size - n), min(n, size)
        first = int(start)
        last = int(end) if end else size - 1
    except ValueError:
        return 0, size
    if first >= size or last < first:
        return None
    last = min(last, size - 1)
    return first, last - first + 1


# ---- talking to the phone -----------------------------------------------------------------
class Slot:
    """One request waiting for the phone: a JSON answer, or a byte stream for GET and PUT."""

    def __init__(self, source=None):
        self.ready = threading.Event()      # an answer or the phone's data arrived
        self.started = threading.Event()    # the phone answered, or began fetching a PUT's bytes
        self.finished = threading.Event()   # the bytes were copied
        self.answer = None
        self.stream = None                  # GET: (phone's rfile, length)
        self.source = source                # PUT: (file manager's rfile, length)
        self.copied_ok = False


class PhoneFiles:
    def __init__(self, conf, publish, connected, desktop_name=None, log=lambda m: print(m, file=sys.stderr),
                 run=subprocess.run, port=DAV_PORT, clock=time.monotonic):
        self.conf, self._publish, self._connected, self._log = conf, publish, connected, log
        self._desktop_name, self._run, self.port, self._clock = desktop_name, run, port, clock
        self._lock = threading.Lock()
        self._waiting = {}
        self._server = None
        self.last_use = 0.0

    # ---- the session ----------------------------------------------------------------------
    def active(self):
        with self._lock:
            return self._server is not None

    def url(self):
        scheme = "webdav" if self._desktop() == "KDE" else "dav"
        return f"{scheme}://127.0.0.1:{self.port}/"

    def _desktop(self):
        if self._desktop_name is None:
            from desktop.detect import detect_desktop_name
            self._desktop_name = detect_desktop_name()
        return self._desktop_name

    def open(self, show=True):
        """Start serving, ask the phone to start, mount, bookmark and (if show) open the file manager."""
        if not enabled(self.conf):
            return {"ok": False, "error": "Browsing the phone's files is off. Turn it on with penger phone-files on."}
        if not self._connected():
            return {"ok": False, "error": "The phone isn't connected."}
        error = self._start_server()
        if error:
            return {"ok": False, "error": error}
        self._publish({"type": "dav", "value": json.dumps({"op": "start", "write": write_enabled(self.conf)})},
                      queue_offline=False)
        check = self.ask({"op": "list", "path": "", "depth": 0})
        if not check.get("ok"):
            self.close()
            return {"ok": False, "error": check.get("error") or "The phone isn't sharing a folder."}
        self._mount()
        add_bookmark(self.url(), self._desktop())
        if show:
            self._run(["xdg-open", self.url()], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        return {"ok": True, "url": self.url()}

    def close(self, reason="closed"):
        with self._lock:
            server, self._server = self._server, None
        if server is None:
            return {"ok": True}
        self._publish({"type": "dav", "value": json.dumps({"op": "stop"})}, queue_offline=False)
        if self._desktop() != "KDE" and shutil.which("gio"):
            try:
                self._run(["gio", "mount", "-u", self.url()], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
        remove_bookmark(self.url(), self._desktop())
        threading.Thread(target=server.shutdown, daemon=True).start()  # not from its own thread
        self._log(f"phone files: {reason}")
        return {"ok": True}

    def phone_disconnected(self):
        if self.active():
            self.close("the phone disconnected")

    def _start_server(self):
        with self._lock:
            if self._server is not None:
                return None
            try:
                server = DavServer(("127.0.0.1", self.port), DavHandler, self)
            except OSError as e:
                return f"Couldn't start the local WebDAV server on port {self.port} ({e.strerror})."
            self._server = server
            self.last_use = self._clock()
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 5}, daemon=True,
                         name="phone-files").start()
        self._log(f"phone files: serving on 127.0.0.1:{self.port}")
        return None

    def _mount(self):
        if self._desktop() == "KDE" or not shutil.which("gio"):
            return  # KIO opens webdav:// on first use, nothing to mount
        try:
            self._run(["gio", "mount", self.url()], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            self._log(f"phone files: gio mount failed: {e}")

    def idle_check(self):
        """Called by the server's own loop every few seconds, only while it runs."""
        if self._clock() - self.last_use > IDLE_SECONDS or not enabled(self.conf):
            threading.Thread(target=self.close, args=("closed after a while unused",), daemon=True).start()

    # ---- one request ----------------------------------------------------------------------
    def ask(self, question, slot=None, timeout=ANSWER_TIMEOUT):
        """Send one request to the phone and wait for its answer (or, for GET, its data)."""
        self.last_use = self._clock()
        rid = secrets.token_hex(8)
        slot = slot or Slot()
        with self._lock:
            self._waiting[rid] = slot
        try:
            status = self._publish({"type": "dav", "value": json.dumps({**question, "id": rid})},
                                   queue_offline=False)
            if status != "delivered":
                return {"ok": False, "status": 503, "error": "The phone isn't connected."}
            if slot.source is not None and not slot.started.wait(ANSWER_TIMEOUT):
                return {"ok": False, "status": 504, "error": "The phone didn't answer."}
            if not slot.ready.wait(timeout):
                return {"ok": False, "status": 504, "error": "The phone didn't answer."}
            if slot.stream is not None:
                return {"ok": True, "slot": slot}
            answer = slot.answer
            return answer if isinstance(answer, dict) else {"ok": False, "status": 502, "error": "bad answer"}
        finally:
            with self._lock:
                self._waiting.pop(rid, None)

    def _slot(self, rid):
        with self._lock:
            return self._waiting.get(rid)

    # ---- the phone's side (FEATURE_REQUESTS) ------------------------------------------------
    def handle_answer(self, request):
        """POST /v1/dav/answer: the phone's JSON answer, carrying the request's id."""
        import penger_relay
        msg = penger_relay.read_json(request, MAX_ANSWER)
        slot = self._slot(str(msg.get("id"))) if msg else None
        if slot is None:
            return request._json(400 if msg is None else 410, {"ok": False})
        slot.answer = msg
        slot.ready.set()
        slot.started.set()
        request._json(200, {"ok": True})

    def handle_data(self, request):
        """POST /v1/dav/data?id=: a file's bytes for a GET, copied straight to the waiting file manager."""
        import penger_relay
        slot = self._slot(penger_relay.query(request).get("id", ""))
        try:
            length = int(request.headers.get("Content-Length", ""))
        except ValueError:
            return request._json(411, {"ok": False})
        if slot is None or slot.source is not None or length < 0:
            return request._json(410, {"ok": False, "error": "nobody asked for that"})
        request.connection.settimeout(60)
        slot.stream = (request.rfile, length)
        slot.ready.set()
        slot.finished.wait(TRANSFER_TIMEOUT)
        if not slot.copied_ok:
            request.close_connection = True  # the rest of the body was never read
        request._json(200 if slot.copied_ok else 400, {"ok": slot.copied_ok})

    def handle_pull(self, request):
        """POST /v1/dav/pull?id=: the phone fetches the bytes the file manager is PUTting."""
        import penger_relay
        slot = self._slot(penger_relay.query(request).get("id", ""))
        if slot is None or slot.source is None:
            return request._json(410, {"ok": False, "error": "nobody asked for that"})
        source, length = slot.source
        slot.started.set()
        request.send_response(200)
        request.send_header("Content-Type", "application/octet-stream")
        request.send_header("Content-Length", str(length))
        request.end_headers()
        slot.copied_ok = copy(source, request.wfile, length)
        request.close_connection = True

    def handle_local(self, request):
        """POST /v1/phone-files from the app or the CLI: {"op": "open" | "close" | "status"}."""
        import penger_relay
        msg = penger_relay.read_json(request, 4096) or {}
        op = msg.get("op")
        if op == "open":
            reply = self.open(show=msg.get("show", True) is not False)
        elif op == "close":
            reply = self.close()
        elif op == "status":
            reply = {"ok": True, "active": self.active(), "url": self.url() if self.active() else None}
        else:
            reply = {"ok": False, "error": "unknown op"}
        request._json(200, reply)


def copy(source, sink, length):
    """Copy exactly length bytes. True if all of them went through."""
    remaining = length
    try:
        while remaining:
            chunk = source.read(min(CHUNK, remaining))
            if not chunk:
                return False
            sink.write(chunk)
            remaining -= len(chunk)
        sink.flush()
    except OSError:
        return False
    return True


# ---- the local WebDAV server ----------------------------------------------------------------
class DavServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, files):
        self.files = files
        super().__init__(address, handler)

    def verify_request(self, request, client_address):
        """Only this user's own programs: another account on the laptop gets nothing."""
        return peer_uid(client_address, self.server_address[1]) == os.getuid()

    def service_actions(self):
        self.files.idle_check()


class DavHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   # file managers keep one connection for many requests
    server_version = "penger-phone/1"

    def log_message(self, fmt, *args):  # file names are private: keep them out of the journal
        pass

    @property
    def files(self):
        return self.server.files

    def _reply(self, code, body=b"", content_type="text/plain; charset=utf-8", headers=()):
        self.send_response(code)
        for name, value in headers:
            self.send_header(name, value)
        if body or code not in (204, 304):
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _fail(self, answer):
        status = answer.get("status") if isinstance(answer.get("status"), int) else 502
        self._reply(status if 400 <= status < 600 else 502, (answer.get("error") or "").encode())

    def _drain(self):
        """Read and drop a request body we don't use, so the connection stays usable."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if 0 < length <= 1 << 20:
            self.rfile.read(length)
        elif length:
            self.close_connection = True

    def _parts(self):
        parts = split_path(self.path)
        if parts is None:
            self._drain()
            self._reply(400, b"bad path")
        return parts

    def do_OPTIONS(self):
        self._drain()
        allow = "OPTIONS, PROPFIND, GET, HEAD" + (", PUT, MKCOL, DELETE, MOVE" if write_enabled(self.files.conf) else "")
        self._reply(200, headers=(("DAV", "1"), ("Allow", allow), ("MS-Author-Via", "DAV")))

    def do_PROPFIND(self):
        parts = self._parts()
        if parts is None:
            return
        self._drain()
        depth = 0 if self.headers.get("Depth", "1").strip() == "0" else 1
        answer = self.files.ask({"op": "list", "path": "/".join(parts), "depth": depth})
        if not answer.get("ok"):
            return self._fail(answer)
        self._reply(207, propfind_xml(parts, answer.get("entry") or {}, answer.get("children") if depth else ()),
                    'application/xml; charset="utf-8"')

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parts = self._parts()
        if parts is None:
            return
        info = self.files.ask({"op": "list", "path": "/".join(parts), "depth": 0})
        if not info.get("ok"):
            return self._fail(info)
        entry = info.get("entry") or {}
        if entry.get("dir"):
            return self._reply(200, b"A folder on the phone. Open it in a file manager.")
        size = int(entry.get("size") or 0)
        span = parse_range(self.headers.get("Range"), size)
        headers = [("Accept-Ranges", "bytes"), ("Last-Modified", http_date(entry.get("mtime")))]
        if span is None:
            return self._reply(416, headers=[("Content-Range", f"bytes */{size}")])
        offset, length = span
        partial = (offset, length) != (0, size)
        if partial:
            headers.append(("Content-Range", f"bytes {offset}-{offset + length - 1}/{size}"))
        content_type = str(entry.get("type") or "application/octet-stream")
        if self.command == "HEAD" or length == 0:
            self.send_response(206 if partial else 200)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            return
        answer = self.files.ask({"op": "get", "path": "/".join(parts), "offset": offset, "length": length})
        slot = answer.get("slot")
        if slot is None:
            return self._fail(answer)
        stream, sent_length = slot.stream
        try:
            if sent_length != length:
                self.close_connection = True
                return self._reply(502, b"the phone sent the wrong size")
            self.send_response(206 if partial else 200)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            slot.copied_ok = copy(stream, self.wfile, length)
            if not slot.copied_ok:
                self.close_connection = True
        finally:
            slot.finished.set()
            self.files.last_use = self.files._clock()

    # ---- changes: only with "Let the laptop change files" on, here and on the phone -----------
    def _writable(self):
        if write_enabled(self.files.conf):
            return True
        self._drain()
        self._reply(403, b"Changing the phone's files is off. Turn it on with penger phone-files write on.")
        return False

    def do_PUT(self):
        if not self._writable():
            return
        parts = self._parts()
        if parts is None:
            return
        if not parts:
            self._drain()
            return self._reply(405)
        try:
            length = int(self.headers["Content-Length"])
        except (KeyError, TypeError, ValueError):
            self.close_connection = True
            return self._reply(411, b"Content-Length required")
        slot = Slot(source=(self.rfile, length))
        answer = self.files.ask({"op": "put", "path": "/".join(parts), "size": length}, slot,
                                timeout=TRANSFER_TIMEOUT)
        if not slot.copied_ok:
            self.close_connection = True  # the body may be half read
        if not answer.get("ok"):
            return self._fail(answer)
        self._reply(201 if answer.get("created") else 204)

    def do_MKCOL(self):
        if not self._writable():
            return
        parts = self._parts()
        if parts is None:
            return
        self._drain()
        answer = self.files.ask({"op": "mkcol", "path": "/".join(parts)})
        self._reply(201) if answer.get("ok") else self._fail(answer)

    def do_DELETE(self):
        if not self._writable():
            return
        parts = self._parts()
        if parts is None:
            return
        self._drain()
        if not parts:
            return self._reply(403, b"The shared folder itself can't be deleted from here.")
        answer = self.files.ask({"op": "delete", "path": "/".join(parts)})
        self._reply(204) if answer.get("ok") else self._fail(answer)

    def do_MOVE(self):
        """Renames within one folder only: Android's folder access has no general move."""
        if not self._writable():
            return
        parts = self._parts()
        if parts is None:
            return
        self._drain()
        target = split_path(self.headers.get("Destination", ""))
        if not parts or not target or target[:-1] != parts[:-1]:
            return self._reply(502, b"Only renaming within the same folder is possible.")
        answer = self.files.ask({"op": "rename", "path": "/".join(parts), "name": target[-1]})
        self._reply(201) if answer.get("ok") else self._fail(answer)

    def _not_supported(self):
        self._drain()
        self._reply(405)

    do_COPY = do_LOCK = do_UNLOCK = do_PROPPATCH = _not_supported


# ---- the "Phone" bookmark ------------------------------------------------------------------
def gtk_bookmarks():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "gtk-3.0" / "bookmarks"


def kde_places():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "user-places.xbel"


def add_bookmark(url, desktop):
    try:
        if desktop == "KDE":
            path = kde_places()
            text = path.read_text() if path.exists() else (
                '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xbel>\n<xbel>\n</xbel>\n')
            if f'href="{url}"' in text or "</xbel>" not in text:
                return
            entry = f' <bookmark href="{url}">\n  <title>Phone</title>\n </bookmark>\n'
            head, _, tail = text.rpartition("</xbel>")
            path.write_text(head + entry + "</xbel>" + tail)
        else:
            path = gtk_bookmarks()
            lines = path.read_text().splitlines() if path.exists() else []
            if any(line.split(" ", 1)[0] == url for line in lines):
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines + [f"{url} Phone"]) + "\n")
    except OSError:
        pass  # a bookmark is a convenience: browsing works without it


def remove_bookmark(url, desktop):
    try:
        if desktop == "KDE":
            path = kde_places()
            if not path.exists():
                return
            text = path.read_text()
            start = text.find(f'<bookmark href="{url}">')
            if start < 0:
                return
            end = text.find("</bookmark>", start) + len("</bookmark>")
            line_start = text.rfind("\n", 0, start) + 1
            if text[line_start:start].strip() == "":
                start = line_start
            if text[end:end + 1] == "\n":
                end += 1
            path.write_text(text[:start] + text[end:])
        else:
            path = gtk_bookmarks()
            if not path.exists():
                return
            lines = path.read_text().splitlines()
            kept = [line for line in lines if line.split(" ", 1)[0] != url]
            if kept != lines:
                path.write_text("\n".join(kept) + ("\n" if kept else ""))
    except OSError:
        pass


# ---- `penger phone-files` ------------------------------------------------------------------
def cli(conf, args, report, ask=None):
    """`penger phone-files [on|off | write on|off | open | close]`."""
    if ask is None:
        from penger_ui import client

        def ask(body):
            try:
                code, reply = client.request("POST", "/v1/phone-files", body, timeout=40)
            except client.ServiceDown:
                return {"ok": False, "error": "The Penger service isn't running."}
            return reply if code == 200 else {"ok": False, "error": reply.get("error", "refused")}

    flag, write = conf / "phone-files-on", conf / "phone-files-write-on"
    if args in (["on"], ["off"]):
        conf.mkdir(parents=True, exist_ok=True)
        flag.touch() if args[0] == "on" else flag.unlink(missing_ok=True)
        if args[0] == "off":
            ask({"op": "close"})
    elif args in (["write", "on"], ["write", "off"]):
        conf.mkdir(parents=True, exist_ok=True)
        write.touch() if args[1] == "on" else write.unlink(missing_ok=True)
    elif args in (["open"], ["close"]):
        reply = ask({"op": args[0]})
        if not reply.get("ok"):
            return report(reply.get("error", "That didn't work."), failed=True)
        return report(f"The phone's files are at {reply['url']} (bookmarked as Phone)." if args[0] == "open"
                      else "Closed the phone's files.")
    elif args:
        sys.exit("usage: penger phone-files [on|off | write on|off | open | close]")
    report(f"Browsing the phone's files is {'on' if flag.exists() else 'off'}; changing them is "
           f"{'on' if write.exists() else 'off'}." + ("  Open them with: penger phone-files open" if flag.exists() else ""))
