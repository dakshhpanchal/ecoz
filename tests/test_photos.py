"""Recent photos: the relay that asks the phone, the checks on what it answers, and the screenshot offer."""
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_photos
import penger_relay


class FakeRequest:
    """Just enough of BaseHTTPRequestHandler for the feature handlers."""

    def __init__(self, path, body=b"", local=True, headers=None):
        self.path = path
        self.rfile = io.BytesIO(body)
        self.headers = {"Content-Length": str(len(body)), **(headers or {})}
        self.connection = MagicMock()
        self.local = local
        self.replies = []

    def _is_local(self):
        return self.local

    def _json(self, code, obj):
        self.replies.append((code, obj))


class PhoneThatAnswers:
    """A Hub.publish stand-in: the 'phone' answers each question through the relay, as the real one does."""

    def __init__(self, answer=None, upload=None):
        self.relay = None
        self.answer, self.upload = answer, upload
        self.asked = []

    def __call__(self, event, queue_offline=True):
        question = json.loads(event["value"])
        self.asked.append(question)

        def reply():
            if self.upload is not None:
                body = self.upload
                self.relay.handle_upload(FakeRequest(f"/v1/ask/upload?id={question['id']}&name=IMG_1.jpg", body))
            else:
                body = json.dumps({**self.answer, "id": question["id"]}).encode()
                self.relay.handle_answer(FakeRequest("/v1/ask/response", body))

        threading.Timer(0.01, reply).start()
        return "delivered"


class TestRelay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name) / "from-phone"

    def relay(self, phone):
        phone.relay = penger_relay.Relay(phone, self.cache)
        return phone.relay

    def test_answer_comes_back(self):
        relay = self.relay(PhoneThatAnswers({"ok": True, "data": {"photos": []}}))
        self.assertEqual(relay.ask({"op": "photos"}, timeout=2), {"ok": True, "data": {"photos": []}})

    def test_phone_offline(self):
        relay = penger_relay.Relay(lambda e, queue_offline=True: "dropped", self.cache)
        self.assertFalse(relay.ask({"op": "photos"}, timeout=0.1)["ok"])

    def test_unasked_answer_and_upload_are_refused(self):
        relay = penger_relay.Relay(lambda e, queue_offline=True: "delivered", self.cache)
        req = FakeRequest("/v1/ask/response", json.dumps({"id": "nope", "ok": True}).encode())
        relay.handle_answer(req)
        self.assertEqual(req.replies, [(200, {"ok": False})])
        req = FakeRequest("/v1/ask/upload?id=nope&name=a.jpg", b"x" * 10)
        relay.handle_upload(req)
        self.assertEqual(req.replies[0][0], 403)
        self.assertFalse(self.cache.exists())

    def test_upload_is_stored_privately(self):
        relay = self.relay(PhoneThatAnswers(upload=b"\xff\xd8jpeg"))
        answer = relay.ask({"op": "photo", "photo": 3}, timeout=2, upload=True)
        self.assertTrue(answer["ok"])
        path = Path(answer["path"])
        self.assertEqual(path.read_bytes(), b"\xff\xd8jpeg")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(relay.is_upload(str(path)))
        self.assertFalse(relay.is_upload("/etc/passwd"))

    def test_json_answer_cannot_fake_an_upload_path(self):
        relay = self.relay(PhoneThatAnswers({"ok": True, "path": "/etc/passwd"}))
        photos = penger_photos.Photos(Path(self.tmp.name), relay, None, lambda png: None, lambda *a: None)
        self.assertFalse(photos.full(3)["ok"])

    def test_upload_names(self):
        self.assertEqual(penger_relay.upload_name("../../IMG_1.JPG"), "IMG_1.JPG")
        self.assertIsNone(penger_relay.upload_name("evil.sh"))
        self.assertIsNone(penger_relay.upload_name(".jpg"))
        self.assertIsNone(penger_relay.upload_name(None))

    def test_only_newest_uploads_are_kept(self):
        relay = self.relay(PhoneThatAnswers(upload=b"img"))
        for _ in range(penger_relay.KEEP_FILES + 3):
            self.assertTrue(relay.ask({"op": "photo", "photo": 1}, timeout=2, upload=True)["ok"])
        self.assertEqual(len(list(self.cache.iterdir())), penger_relay.KEEP_FILES)

    def test_local_only(self):
        handler = MagicMock()
        wrapped = penger_relay.local_only(handler)
        req = FakeRequest("/v1/photos", local=False)
        wrapped(req)
        self.assertEqual(req.replies[0][0], 403)
        handler.assert_not_called()


class TestPhotos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name)

    def test_clean_photos(self):
        good = {"id": 5, "name": "IMG.jpg", "date": 1700000000000, "folder": "Camera", "thumb": "QUJD",
                "screenshot": False}
        cleaned = penger_photos.clean_photos({"photos": [good, {"name": "no id"}, "junk",
                                                         {**good, "id": 6, "thumb": "<script>"}]})
        self.assertEqual([p["id"] for p in cleaned], [5, 6])
        self.assertEqual(cleaned[0]["thumb"], "QUJD")
        self.assertEqual(cleaned[1]["thumb"], "")
        self.assertEqual(penger_photos.clean_photos({"photos": [good] * 50}).__len__(), penger_photos.MAX_PHOTOS)
        self.assertEqual(penger_photos.clean_photos(None), [])

    def test_list_passes_errors_through(self):
        relay = MagicMock()
        relay.ask.return_value = {"ok": False, "error": "Recent photos are off on the phone."}
        photos = penger_photos.Photos(self.conf, relay, None, None, None)
        self.assertEqual(photos.request({"op": "list"}), {"ok": False, "error": "Recent photos are off on the phone."})
        self.assertFalse(photos.request({"op": "nonsense"})["ok"])
        self.assertFalse(photos.request({"op": "full", "id": "x"})["ok"])

    def test_copy_refuses_paths_the_phone_did_not_send(self):
        relay = MagicMock()
        relay.is_upload.return_value = False
        copy = MagicMock()
        photos = penger_photos.Photos(self.conf, relay, None, copy, None, run=MagicMock())
        self.assertFalse(photos.copy("/home/me/.ssh/id_ed25519")["ok"])
        copy.assert_not_called()

    def test_copy_converts_and_copies(self):
        relay = MagicMock()
        relay.is_upload.return_value = True
        source = self.conf / "IMG.jpg"
        source.write_bytes(b"jpeg")

        def run(argv, **_kw):
            self.assertEqual(argv[-3:], ["png", str(source), f"{source}.clip.png"])
            Path(argv[-1]).write_bytes(b"\x89PNG...")
            return MagicMock(returncode=0)

        copied = []
        photos = penger_photos.Photos(self.conf, relay, None, lambda png: copied.append(png), None, run=run)
        self.assertEqual(photos.copy(str(source)), {"ok": True})
        self.assertEqual(copied, [b"\x89PNG..."])
        self.assertFalse(Path(f"{source}.clip.png").exists())

    def test_screenshot_offer(self):
        call = MagicMock()
        call.return_value.unpack.return_value = (42,)
        photos = penger_photos.Photos(self.conf, MagicMock(), call, None, None)
        photos.phone_new({"id": 7, "screenshot": False})
        call.assert_not_called()
        self.assertEqual(photos.version, 1)
        photos.phone_new({"id": 8, "screenshot": True})
        self.assertEqual(call.call_count, 1)
        self.assertEqual(photos.version, 2)
        with unittest.mock.patch.object(photos, "_copy_screenshot") as copy:
            self.assertTrue(photos.action_invoked(42, "copy"))
            for _ in range(50):
                if copy.called:
                    break
                threading.Event().wait(0.01)
            copy.assert_called_once_with(8)
        self.assertFalse(photos.action_invoked(42, "copy"))  # used up
        (self.conf / penger_photos.SCREENSHOT_OFF_FLAG).touch()
        photos.phone_new({"id": 9, "screenshot": True})
        self.assertEqual(call.call_count, 1)
        with self.assertRaises((KeyError, TypeError, ValueError)):
            photos.phone_new({"screenshot": True})

    def test_screenshots_command(self):
        said = []
        command = penger_photos.screenshots_command(self.conf)
        command(["off"], lambda m, failed=False: said.append(m))
        self.assertTrue((self.conf / penger_photos.SCREENSHOT_OFF_FLAG).exists())
        command(["on"], lambda m, failed=False: said.append(m))
        self.assertFalse((self.conf / penger_photos.SCREENSHOT_OFF_FLAG).exists())
        self.assertIn("is on", said[-1])

    def test_photos_cli(self):
        said = []
        penger_photos.photos_cli([], lambda m, failed=False: said.append(m),
                                 ask=lambda body: {"ok": True, "photos": [
                                     {"id": 1, "name": "a.jpg", "date": 0, "folder": "Camera"}]})
        self.assertIn("a.jpg  (Camera)", said[0])


if __name__ == "__main__":
    unittest.main()
