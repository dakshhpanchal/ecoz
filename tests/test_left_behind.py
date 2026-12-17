"""Left behind: the laptop's role-4 beacon follows its switch, and the phone hears of switch, place and sleep."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_hotspot
import penger_leftbehind as lb
import penger_places


class FakeAdvertiser:
    def __init__(self):
        self.calls = []

    def set_wanted(self, wanted):
        self.calls.append(wanted)


class TestLeftBehind(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.sent = []
        self.kind = None
        self.adv = FakeAdvertiser()
        self.beacon = lb.LaptopBeacon(self.conf, lambda e, queue_offline=True: self.sent.append(e),
                                      lambda: self.kind, self.adv)

    def events(self):
        return [json.loads(e["value"]) for e in self.sent if e["type"] == "left-behind"]

    def test_off_by_default(self):
        self.beacon.apply()
        self.assertEqual(self.adv.calls, [False])
        self.assertEqual(self.sent, [])  # the first look announces nothing

    def test_switching_on_broadcasts_and_tells_the_phone(self):
        self.beacon.apply()
        lb.set_enabled(self.conf, True)
        self.kind = "public"
        self.beacon.apply()
        self.assertEqual(self.adv.calls[-1], True)
        self.assertEqual(self.events(), [{"on": True, "place": "public"}])

    def test_phone_post_switches_and_answers(self):
        handle = lb.phone_post(self.conf, lambda: "home")
        self.assertEqual(handle({}), {"on": False, "place": "home"})
        self.assertEqual(handle({"on": True}), {"on": True, "place": "home"})
        self.assertTrue((self.conf / lb.FLAG).exists())
        with self.assertRaises(ValueError):
            handle({"on": "yes"})

    def test_sleep_is_announced_only_when_on(self):
        self.beacon.sleeping(True)
        self.assertEqual(self.sent, [])
        lb.set_enabled(self.conf, True)
        self.beacon.sleeping(True)
        self.assertEqual(self.events(), [{"sleep": True}])
        self.beacon.sleeping(False)  # awake: register again
        self.assertEqual(self.adv.calls[-2:], [False, True])

    def test_advertiser_takes_its_own_role_and_path(self):
        adv = penger_hotspot.Advertiser("token", None, role=lb.ROLE, path=lb.ADVERT_PATH, interval_ms=lb.INTERVAL_MS)
        self.assertEqual((adv._role, adv._path, adv._interval), (4, "/app/penger/advert1", (600, 900)))
        default = penger_hotspot.Advertiser("token", None)
        self.assertEqual(default._path, penger_hotspot.ADVERT_PATH)


class TestPlaceListeners(unittest.TestCase):
    def test_a_new_mark_on_the_current_network_is_told(self):
        conf = Path(tempfile.mkdtemp())
        places = penger_places.Places(conf)
        places.ssid = "Cafe"
        heard = []
        places.listeners.append(heard.append)
        places.reload()
        self.assertEqual(heard, [])  # nothing changed
        penger_places.Places(conf).mark("Cafe", "public")
        places.reload()
        self.assertEqual(heard, ["public"])


if __name__ == "__main__":
    unittest.main()
