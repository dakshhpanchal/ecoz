"""Taking a photo or scanning a page with the phone from the laptop."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import penger_camera
import penger_imaging
from test_photos import FakeRequest

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


class TestCamera(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / "Phone"
        self.events = []
        self.status = "delivered"
        self.notes = []
        self.copied = []
        self.camera = penger_camera.Camera(
            lambda e, queue_offline=True: self.events.append(e) or self.status,
            lambda png: self.copied.append(png), lambda *a: self.notes.append(a), folder=lambda: self.folder)

    def asked_id(self):
        return json.loads(self.events[-1]["value"])["id"]

    def test_request_sends_event(self):
        self.assertEqual(self.camera.request("scan"), "delivered")
        self.assertEqual(json.loads(self.events[0]["value"])["mode"], "scan")
        with self.assertRaises(ValueError):
            self.camera.request("rm -rf")

    def test_unasked_photo_is_refused(self):
        req = FakeRequest("/v1/camera/result?id=deadbeef", JPEG)
        self.camera.handle_result(req)
        self.assertEqual(req.replies[0][0], 403)
        self.assertFalse(self.folder.exists())

    def test_offline_request_is_not_pending(self):
        self.status = "dropped"
        self.camera.request("photo")
        req = FakeRequest(f"/v1/camera/result?id={self.asked_id()}", JPEG)
        self.camera.handle_result(req)
        self.assertEqual(req.replies[0][0], 403)

    def test_photo_is_saved_once(self):
        self.camera.request("photo")
        photo_id = self.asked_id()
        self.camera.finish = MagicMock()
        req = FakeRequest(f"/v1/camera/result?id={photo_id}", JPEG)
        self.camera.handle_result(req)
        self.assertEqual(req.replies, [(200, {"ok": True})])
        saved = list(self.folder.iterdir())
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0].name.startswith("Photo ") and saved[0].suffix == ".jpg")
        self.assertEqual(saved[0].read_bytes(), JPEG)
        again = FakeRequest(f"/v1/camera/result?id={photo_id}", JPEG)  # one picture per request
        self.camera.handle_result(again)
        self.assertEqual(again.replies[0][0], 403)

    def test_not_an_image_is_dropped(self):
        self.camera.request("photo")
        req = FakeRequest(f"/v1/camera/result?id={self.asked_id()}", b"#!/bin/sh\necho hi\n")
        self.camera.handle_result(req)
        self.assertEqual(req.replies[0][0], 400)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_scan_without_opencv_keeps_the_photo(self):
        path = Path(self.tmp.name) / "Scan 1.jpg"
        path.write_bytes(JPEG)
        self.camera._run = MagicMock(return_value=MagicMock(returncode=penger_camera.SCAN_NO_OPENCV))
        final, note = self.camera.straighten(path)
        self.assertEqual(final, path)
        self.assertIn("python3-opencv", note)

    def test_scan_replaces_the_photo_when_straightened(self):
        path = Path(self.tmp.name) / "Scan 1.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n")

        def run(argv, **_kw):
            Path(argv[-1]).write_bytes(JPEG)
            return MagicMock(returncode=0)

        self.camera._run = run
        final, note = self.camera.straighten(path)
        self.assertEqual((final.name, note), ("Scan 1.jpg", ""))
        self.assertFalse(path.exists())
        self.assertEqual(final.read_bytes(), JPEG)

    def test_finish_copies_and_tells(self):
        path = Path(self.tmp.name) / "Photo 1.jpg"
        path.write_bytes(JPEG)

        def run(argv, **_kw):
            Path(argv[-1]).write_bytes(b"\x89PNGdata")
            return MagicMock(returncode=0)

        self.camera._run = run
        self.camera.finish(path, "photo")
        self.assertEqual(self.copied, [b"\x89PNGdata"])
        self.assertEqual(self.notes[0][0], "Photo from phone copied")

    def test_cli(self):
        said = []
        penger_camera.camera_cli("scan")([], lambda m, failed=False: said.append((m, failed)),
                                        ask=lambda body: {"ok": True, "status": "dropped"})
        self.assertTrue(said[0][1])
        penger_camera.camera_cli("photo")([], lambda m, failed=False: said.append((m, failed)),
                                         ask=lambda body: {"ok": True, "status": "delivered"})
        self.assertFalse(said[1][1])


class TestImaging(unittest.TestCase):
    def test_corner_order(self):
        corners = penger_imaging.order_corners([(100, 210), (10, 200), (0, 0), (110, 10)])
        self.assertEqual(corners, [(0, 0), (110, 10), (100, 210), (10, 200)])
        self.assertEqual(penger_imaging.page_size(corners), (110, 200))

    def test_scan_without_opencv(self):
        import importlib.util
        if importlib.util.find_spec("cv2") is not None:
            self.skipTest("OpenCV is installed")
        out = subprocess.run([sys.executable, "-I", str(penger_camera.IMAGING), "scan", "/nonexistent", "/tmp/x.jpg"])
        self.assertEqual(out.returncode, penger_camera.SCAN_NO_OPENCV)


if __name__ == "__main__":
    unittest.main()
