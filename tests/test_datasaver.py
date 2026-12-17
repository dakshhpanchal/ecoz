"""Data saver: pauses hogs on the phone's hotspot, restores them after (even after a crash), counts data used."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_datasaver as ds

HOTSPOT = "f76cdcc1-f5bd-4cf9-bdce-38bf47d19616"
PHONE = {"uuid": HOTSPOT, "id": "Pixel", "type": "802-11-wireless", "devices": ["/dev/1"], "gateway": "10.0.0.1"}
HOME = {**PHONE, "uuid": "11111111-1111-1111-1111-111111111111", "id": "Home"}


class FakeHog:
    def __init__(self, name, record):
        self.name, self.record = name, record
        self.paused = self.resumed = 0
        self.resumed_with = None

    def pause(self):
        self.paused += 1
        return self.record

    def resume(self, record):
        self.resumed += 1
        self.resumed_with = record


class FakeNM:
    metered = 0

    def iface_of(self, _dev):
        return "wlan0"

    def connection_path(self, uuid):
        return "/c/" + uuid

    def connection_settings(self, _path):
        return {"connection": {"metered": self.metered}}


class TestDataSaver(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.net = Path(tempfile.mkdtemp())
        self.set_bytes(1000, 500)
        self.hogs = [FakeHog("Updates", True), FakeHog("Syncthing", ["DEV-1"]), FakeHog("Idle", None)]
        self.nm = FakeNM()
        self.runs = []
        patcher = mock.patch.object(ds, "_run", side_effect=lambda *a: self.runs.append(a))
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_bytes(self, rx, tx):
        stats = self.net / "wlan0" / "statistics"
        stats.mkdir(parents=True, exist_ok=True)
        (stats / "rx_bytes").write_text(str(rx))
        (stats / "tx_bytes").write_text(str(tx))

    def saver(self):
        return ds.DataSaver(self.conf, self.nm, log=lambda _m: None, hogs=self.hogs, net_root=self.net)

    def net_on(self, primary):
        return {"primary": primary, "hotspot_uuid": HOTSPOT}

    def test_pauses_on_the_hotspot_and_restores_after(self):
        saver = self.saver()
        saver.update(self.net_on(HOME))
        self.assertEqual(self.hogs[0].paused, 0)
        saver.update(self.net_on(PHONE))
        self.assertEqual([h.paused for h in self.hogs], [1, 1, 1])
        self.assertEqual(saver.snapshot()["datasaver_paused"], ["Syncthing", "Updates"])
        saver.update(self.net_on(PHONE))  # nothing new
        self.assertEqual(self.hogs[0].paused, 1)
        saver.update(self.net_on(HOME))
        self.assertEqual([h.resumed for h in self.hogs], [1, 1, 0])  # only what it paused
        self.assertEqual(self.hogs[1].resumed_with, ["DEV-1"])
        self.assertFalse((self.conf / ds.STATE_FILE).exists())

    def test_restores_after_a_crash(self):
        self.saver().update(self.net_on(PHONE))
        self.assertEqual(json.loads((self.conf / ds.STATE_FILE).read_text()), {"Updates": True, "Syncthing": ["DEV-1"]})
        fresh = self.saver()   # the service restarted, now off the hotspot
        fresh.update(self.net_on(HOME))
        self.assertEqual(self.hogs[1].resumed_with, ["DEV-1"])
        self.assertFalse((self.conf / ds.STATE_FILE).exists())

    def test_switching_it_off_restores_at_once(self):
        saver = self.saver()
        saver.update(self.net_on(PHONE))
        (self.conf / ds.OFF_FLAG).touch()
        saver.update(self.net_on(PHONE))
        self.assertEqual(self.hogs[0].resumed, 1)
        self.assertTrue(saver.snapshot()["tethered"])

    def test_off_does_nothing(self):
        (self.conf / ds.OFF_FLAG).touch()
        self.saver().update(self.net_on(PHONE))
        self.assertEqual(self.hogs[0].paused, 0)
        self.assertEqual(self.runs, [])

    def test_marks_the_hotspot_metered_once(self):
        self.saver().update(self.net_on(PHONE))
        self.assertIn(("nmcli", "connection", "modify", HOTSPOT, "connection.metered", "yes"), self.runs)
        self.runs.clear()
        self.nm.metered = 2   # the user said "not metered": respect it
        self.saver().update(self.net_on(PHONE))
        self.assertEqual(self.runs, [])

    def test_counts_data_used_this_session(self):
        saver = self.saver()
        saver.update(self.net_on(PHONE))
        self.set_bytes(3000, 1500)
        self.assertEqual(saver.live()["data_used"], 3000)
        self.assertEqual(saver.live()["tethered_to"], "Pixel")
        saver.update(self.net_on(HOME))
        self.assertEqual(saver.live(), {})


class TestHogs(unittest.TestCase):
    def test_only_allow_listed_running_timers_are_stopped(self):
        conf = Path(tempfile.mkdtemp())
        (conf / ds.TIMERS_FILE).write_text("backup.timer\nrm -rf /; x.timer\n")
        timers = ds.UserTimers(conf)
        self.assertNotIn("rm -rf /; x.timer", timers.candidates())
        calls = []

        def run(*args):
            calls.append(args)
            out = "\n".join("active" if u == "backup.timer" else "inactive" for u in args[3:])
            return mock.Mock(stdout=out)

        with mock.patch.object(ds, "_run", side_effect=run):
            self.assertEqual(timers.pause(), ["backup.timer"])
        self.assertEqual(calls[-1], ("systemctl", "--user", "stop", "backup.timer"))

    def test_syncthing_pauses_only_devices_not_already_paused(self):
        sync = ds.Syncthing()
        posted = []

        def request(method, path):
            if method == "GET":
                return {"connections": {"AAA-111": {"paused": False}, "BBB-222": {"paused": True}}}
            posted.append(path)
            return {}

        with mock.patch.object(sync, "_request", side_effect=request):
            self.assertEqual(sync.pause(), ["AAA-111"])
        self.assertEqual(posted, ["/rest/system/pause?device=AAA-111"])

    def test_syncthing_only_on_this_laptop(self):
        conf = Path(tempfile.mkdtemp()) / "config.xml"
        conf.write_text('<configuration><gui tls="false"><address>192.168.1.5:8384</address>'
                        '<apikey>k</apikey></gui></configuration>')
        with mock.patch.object(ds, "SYNCTHING_CONFIGS", (conf,)):
            self.assertIsNone(ds.Syncthing()._api())
        conf.write_text('<configuration><gui tls="true"><address>127.0.0.1:8385</address>'
                        '<apikey>k</apikey></gui></configuration>')
        with mock.patch.object(ds, "SYNCTHING_CONFIGS", (conf,)):
            self.assertEqual(ds.Syncthing()._api(), ("127.0.0.1", 8385, True, "k"))


if __name__ == "__main__":
    unittest.main()
