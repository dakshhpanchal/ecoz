"""Phone files over WebDAV: paths, ranges, the uid check, bookmarks, and a full GET/PROPFIND/PUT round trip
against a fake phone."""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import http.client
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_phonefiles as pf


class TestPieces(unittest.TestCase):
    def test_paths_cannot_leave_the_folder(self):
        self.assertEqual(pf.split_path("/DCIM/Camera%20Roll/a.jpg"), ["DCIM", "Camera Roll", "a.jpg"])
        self.assertEqual(pf.split_path("/"), [])
        self.assertIsNone(pf.split_path("/a/../../etc"))
        self.assertIsNone(pf.split_path("/a/%2e%2e/b"))

    def test_ranges(self):
        self.assertEqual(pf.parse_range(None, 100), (0, 100))
        self.assertEqual(pf.parse_range("bytes=10-19", 100), (10, 10))
        self.assertEqual(pf.parse_range("bytes=90-", 100), (90, 10))
        self.assertEqual(pf.parse_range("bytes=-30", 100), (70, 30))
        self.assertEqual(pf.parse_range("bytes=50-500", 100), (50, 50))
        self.assertIsNone(pf.parse_range("bytes=100-", 100))

    def test_peer_uid_from_proc_net_tcp(self):
        table = ("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
                 "   0: 0100007F:D431 0100007F:223E 01 00000000:00000000 00:00000000 00000000  1000        0 1\n"
                 "   1: 0100007F:223E 0100007F:D431 01 00000000:00000000 00:00000000 00000000  1000        0 2\n"
                 "   2: 0100007F:D432 0100007F:223E 01 00000000:00000000 00:00000000 00000000  1001        0 3\n")
        self.assertEqual(pf.peer_uid(("127.0.0.1", 0xD431), 0x223E, table), 1000)
        self.assertEqual(pf.peer_uid(("127.0.0.1", 0xD432), 0x223E, table), 1001)
        self.assertIsNone(pf.peer_uid(("127.0.0.1", 0xD433), 0x223E, table))

    def test_propfind_xml_escapes_and_marks_folders(self):
        xml = pf.propfind_xml(["a b"], {"name": "a b", "dir": True},
                              [{"name": "x&y.txt", "size": 3, "mtime": 0}, {"name": "../evil"}]).decode()
        self.assertIn("<D:href>/a%20b/</D:href>", xml)
        self.assertIn("/a%20b/x%26y.txt", xml)
        self.assertIn("<D:collection/>", xml)
        self.assertNotIn("evil", xml)

    def test_bookmarks_added_once_and_removed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp,
                                                                                "XDG_DATA_HOME": tmp}):
            gtk = Path(tmp) / "gtk-3.0" / "bookmarks"
            gtk.parent.mkdir()
            gtk.write_text("file:///home/me/Work\n")
            for _ in range(2):
                pf.add_bookmark("dav://127.0.0.1:8766/", "GNOME")
            self.assertEqual(gtk.read_text(), "file:///home/me/Work\ndav://127.0.0.1:8766/ Phone\n")
            pf.remove_bookmark("dav://127.0.0.1:8766/", "GNOME")
            self.assertEqual(gtk.read_text(), "file:///home/me/Work\n")
            places = Path(tmp) / "user-places.xbel"
            places.write_text('<?xml version="1.0"?>\n<xbel>\n <bookmark href="file:///x">\n  <title>x</title>\n'
                              ' </bookmark>\n</xbel>\n')
            before = places.read_text()
            pf.add_bookmark("webdav://127.0.0.1:8766/", "KDE")
            self.assertIn('<bookmark href="webdav://127.0.0.1:8766/">', places.read_text())
            pf.remove_bookmark("webdav://127.0.0.1:8766/", "KDE")
            self.assertEqual(places.read_text(), before)


class FakeRequest:
    """Enough of the service's Handler for the /v1/dav/* handlers."""

    def __init__(self, path, body=b"", length=None):
        self.path = path
        self.headers = {"Content-Length": str(len(body) if length is None else length)}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.connection = mock.Mock()
        self.close_connection = False
        self.code = None

    def _json(self, code, obj):
        self.code, self.reply = code, obj

    def send_response(self, code):
        self.code = code

    def send_header(self, *_):
        pass

    def end_headers(self):
        pass


FILES = {"": {"name": "Shared", "dir": True}, "notes.txt": {"name": "notes.txt", "size": 11, "mtime": 0,
                                                             "type": "text/plain"}}
CONTENT = {"notes.txt": b"hello phone"}


class FakePhone:
    """Answers "dav" events the way the Android side does, through the real handlers."""

    def __init__(self):
        self.files = None
        self.ops = []

    def publish(self, event, queue_offline=True):
        value = json.loads(event["value"])
        self.ops.append(value["op"])
        if "id" in value:
            threading.Thread(target=self.answer, args=(value,), daemon=True).start()
        return "delivered"

    def post(self, handler, path, body=b"", length=None):
        request = FakeRequest(path, body, length)
        handler(request)
        return request

    def answer(self, q):
        op, path, rid = q["op"], q.get("path", ""), q["id"]
        if op == "list":
            if path not in FILES:
                return self.post(self.files.handle_answer, "/", json.dumps(
                    {"id": rid, "ok": False, "status": 404, "error": "not found"}).encode())
            children = [e for p, e in FILES.items() if p and "/" not in p] if path == "" and q["depth"] else []
            return self.post(self.files.handle_answer, "/", json.dumps(
                {"id": rid, "ok": True, "entry": FILES[path], "children": children}).encode())
        if op == "get":
            data = CONTENT[path][q["offset"]:q["offset"] + q["length"]]
            return self.post(self.files.handle_data, f"/v1/dav/data?id={rid}", data)
        if op == "put":
            pulled = self.post(self.files.handle_pull, f"/v1/dav/pull?id={rid}")
            CONTENT[path] = pulled.wfile.getvalue()
            FILES[path] = {"name": path, "size": len(CONTENT[path]), "mtime": 0}
            return self.post(self.files.handle_answer, "/", json.dumps({"id": rid, "ok": True,
                                                                         "created": True}).encode())


class TestRoundTrip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.phone = FakePhone()
        self.runs = []
        self.files = pf.PhoneFiles(self.conf, self.phone.publish, lambda: True, desktop_name="GNOME",
                                   log=lambda _m: None, run=lambda argv, **_: self.runs.append(argv), port=0)
        self.phone.files = self.files
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.uid = mock.patch.object(pf, "peer_uid", lambda *_a: os.getuid())
        self.uid.start()
        self.addCleanup(self.uid.stop)

    def tearDown(self):
        self.files.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        port = self.files._server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request(method, path, body, headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def test_off_by_default(self):
        self.assertFalse(self.files.open()["ok"])
        self.assertEqual(self.phone.ops, [])

    def test_browse_read_and_refuse_writes(self):
        (self.conf / "phone-files-on").touch()
        reply = self.files.open()
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(self.phone.ops[:2], ["start", "list"])
        self.assertIn(["xdg-open", self.files.url()], self.runs)
        resp, xml = self.request("PROPFIND", "/", headers={"Depth": "1"})
        self.assertEqual(resp.status, 207)
        self.assertIn(b"notes.txt", xml)
        resp, data = self.request("GET", "/notes.txt")
        self.assertEqual((resp.status, data), (200, b"hello phone"))
        resp, data = self.request("GET", "/notes.txt", headers={"Range": "bytes=6-"})
        self.assertEqual((resp.status, data, resp.getheader("Content-Range")), (206, b"phone", "bytes 6-10/11"))
        self.assertEqual(self.request("GET", "/missing")[0].status, 404)
        self.assertEqual(self.request("PUT", "/new.txt", b"x")[0].status, 403)
        self.assertEqual(self.request("GET", "/../etc/passwd")[0].status, 400)

    def test_write_switch_allows_put(self):
        (self.conf / "phone-files-on").touch()
        (self.conf / "phone-files-write-on").touch()
        self.assertTrue(self.files.open(show=False)["ok"])
        resp, _ = self.request("PUT", "/new.txt", b"from laptop")
        self.assertEqual(resp.status, 201)
        self.assertEqual(CONTENT["new.txt"], b"from laptop")

    def test_disconnect_closes_and_tells_the_phone(self):
        (self.conf / "phone-files-on").touch()
        self.files.open(show=False)
        self.files.phone_disconnected()
        self.assertFalse(self.files.active())
        self.assertEqual(self.phone.ops[-1], "stop")


if __name__ == "__main__":
    unittest.main()
