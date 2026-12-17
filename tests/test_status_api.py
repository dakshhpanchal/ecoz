"""What the service tells the desktop app: connection, current call, recent transfers, and forgetting the phone."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_daemon as d


class TestTransferLog(unittest.TestCase):
    def test_keeps_newest_first_and_bounded(self):
        log = d.TransferLog(limit=3)
        for i in range(5):
            log.record(f"k{i}", "to-phone", f"f{i}.txt", 10, "waiting")
        names = [t["name"] for t in log.snapshot()]
        self.assertEqual(names, ["f4.txt", "f3.txt", "f2.txt"])

    def test_updates_in_place_by_key(self):
        log = d.TransferLog()
        log.record("a", "to-phone", "photo.jpg", 2048, "waiting")
        log.record("a", "to-phone", "photo.jpg", 2048, "done")
        snap = log.snapshot()
        self.assertEqual(len(snap), 1)
        self.assertEqual(snap[0]["state"], "done")
        self.assertEqual(snap[0]["direction"], "to-phone")
        self.assertEqual(snap[0]["size"], 2048)

    def test_update_of_unknown_key_is_ignored(self):
        log = d.TransferLog()
        log.update("nope", "done")
        self.assertEqual(log.snapshot(), [])


class TestStatus(unittest.TestCase):
    def test_reports_connection_call_and_transfers(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(d, "PAIRED_FLAG", Path(tmp) / "paired"), \
                patch.object(d, "HUB", d.Hub()), patch.object(d, "TRANSFERS", d.TransferLog()):
            status = d.status_snapshot()
            self.assertEqual((status["paired"], status["phone_connected"], status["phone_address"]), (False, False, None))
            self.assertIsNone(status["call"])

            q = d.HUB.subscribe("10.0.0.7")
            d.PAIRED_FLAG.touch()
            d.TRANSFERS.record("x", "from-phone", "a.pdf", 5, "done")
            status = d.status_snapshot()
            self.assertTrue(status["paired"])
            self.assertTrue(status["phone_connected"])
            self.assertEqual(status["phone_address"], "10.0.0.7")
            self.assertEqual(status["transfers"][0]["name"], "a.pdf")

            d.HUB.unsubscribe(q)
            self.assertFalse(d.status_snapshot()["phone_connected"])

    def test_call_state_is_exposed(self):
        notice = d.CallNotice()
        with patch.object(d.PHONE_NOTIFICATIONS, "_call") as call:
            call.return_value.unpack.return_value = (7,)
            notice.update("ringing", "+15550100", "Alice")
        self.assertEqual(notice.snapshot(), {"state": "ringing", "number": "+15550100", "name": "Alice"})
        with patch.object(d.PHONE_NOTIFICATIONS, "_call"):
            notice.update("ended", "", "")
        self.assertIsNone(notice.snapshot())


class TestNotesEndpoint(unittest.TestCase):
    def test_sync_merges_and_records_the_time(self):
        import io
        import json
        import penger_notes
        with tempfile.TemporaryDirectory() as tmp, patch.object(penger_notes, "NOTES_DIR", Path(tmp)):
            body = json.dumps({"notes": [{"id": "phone-note-1", "title": "Milk", "kind": "todo",
                                          "body": "- [ ] milk\n", "changed": True, "deleted": False}]}).encode()
            handler = d.Handler.__new__(d.Handler)
            handler.headers = {"Content-Length": str(len(body))}
            handler.rfile = io.BytesIO(body)
            sent = {}
            handler._json = lambda code, obj: sent.update(code=code, obj=obj)
            handler._sync_notes()
            self.assertEqual(sent["code"], 200)
            self.assertEqual([n["title"] for n in sent["obj"]["notes"]], ["Milk"])
            self.assertTrue((Path(tmp) / "Milk.md").exists())
            self.assertIsNotNone(d.NOTES_STATE["synced_at"])

    def test_bad_notes_are_refused(self):
        import io
        import json
        handler = d.Handler.__new__(d.Handler)
        body = json.dumps({"notes": [{"id": "../../x"}]}).encode()
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        sent = {}
        handler._json = lambda code, obj: sent.update(code=code)
        handler._sync_notes()
        self.assertEqual(sent["code"], 400)


class TestHubClose(unittest.TestCase):
    def test_close_all_ends_open_streams(self):
        hub = d.Hub()
        q = hub.subscribe("10.0.0.7")
        hub.close_all()
        self.assertIs(q.get(timeout=1), d.Hub.CLOSE)

    def test_reaper_sleeps_only_while_an_ack_is_due(self):
        hub = d.Hub()
        self.assertFalse(hub._unacked.is_set())  # nothing in flight: the reaper thread stays asleep
        hub.subscribe("10.0.0.7")
        event_id = None
        hub.publish({"type": "text", "value": "hi"})
        event_id = next(iter(hub._inflight))
        self.assertTrue(hub._unacked.is_set())
        hub.ack(event_id)
        self.assertFalse(hub._unacked.is_set())


class TestForget(unittest.TestCase):
    def test_new_token_and_phone_data_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp)
            token = conf / "token"
            token.write_text("old-token")
            for name in ("paired", "unlock-key.der", "unlock-on"):
                (conf / name).write_text("x")
            with patch.object(d, "CONF", conf), patch.object(d, "TOKEN_FILE", token), \
                    patch.object(d, "PAIRED_FLAG", conf / "paired"), \
                    patch.object(d, "restart_service", return_value=True) as restart:
                d.forget_phone()
            self.assertNotEqual(token.read_text().strip(), "old-token")
            self.assertGreaterEqual(len(token.read_text().strip()), 32)
            for name in ("paired", "unlock-key.der", "unlock-on"):
                self.assertFalse((conf / name).exists(), name)
            restart.assert_called_once()


if __name__ == "__main__":
    unittest.main()
