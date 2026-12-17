"""Settings kept in step between the laptop and the phone (daemon/ecoz_sync.py, shared/settings.json)."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))

import ecoz_sync  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        self.t += 1
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp())
        self.sent, self.notes = [], []
        self.token = "token-1"
        self.clock = Clock()
        self.status = "delivered"
        self.sync = self.make()

    def make(self):
        def publish(event, queue_offline=True):
            self.sent.append(event)
            return self.status
        return ecoz_sync.SettingsSync(self.conf, publish=publish, token=lambda: self.token, now=self.clock,
                                      notify=lambda t, b: self.notes.append(t))

    def fresh(self, *flags):
        """Start over with these flag files already there, as on a laptop updated to this version."""
        self.conf = Path(tempfile.mkdtemp())
        for f in flags:
            (self.conf / f).touch()
        self.sync = self.make()

    def flag(self, name):
        return (self.conf / name).exists()

    def events(self, kind):
        return [json.loads(e["value"]) for e in self.sent if e["type"] == kind]


class TestRegistry(unittest.TestCase):
    def test_every_entry_is_complete(self):
        sections, settings = ecoz_sync.load_registry()
        self.assertEqual(len(sections), 6)
        for i, s in settings.items():
            self.assertIn(s["section"], sections, i)
            self.assertIn(s["kind"], ("both", "laptop", "phone"), i)
            self.assertEqual("laptop" in s, s["kind"] in ("both", "laptop"), i)
            self.assertEqual("phone" in s, s["kind"] in ("both", "phone"), i)
            self.assertTrue(s["title"], i)
            self.assertTrue(s["subtitle"], i)  # shown on the other device, which has no other words for it

    def test_search_words_find_the_phone_card(self):
        keys = " ".join(re.findall(r'add\("[^"]+", "([^"]+)"\)',
                                   (ROOT / "android/app/src/main/java/app/ecoz/MainActivity.kt").read_text()))
        for i, s in ecoz_sync.load_registry()[1].items():
            if "phone" in s:
                self.assertIn(s.get("search", "?"), keys, i)

    def test_laptop_flags_are_the_ones_the_code_reads(self):
        code = "".join(p.read_text() for p in (ROOT / "daemon").rglob("*.py"))
        for i, s in ecoz_sync.load_registry()[1].items():
            if "laptop" in s:
                self.assertIn(f'"{s["laptop"]["flag"]}"', code, i)

    def test_phone_keys_are_the_ones_the_app_reads(self):
        code = "".join(p.read_text() for p in (ROOT / "android/app/src/main/java").rglob("*.kt"))
        for i, s in ecoz_sync.load_registry()[1].items():
            if "phone" in s:
                self.assertTrue(re.search(r'"%s"' % re.escape(s["phone"]["key"]), code), i)

    def test_the_settings_screen_switches_are_all_listed(self):
        flags = {s["laptop"]["flag"] for s in ecoz_sync.load_registry()[1].values() if "laptop" in s}
        ui = "".join(p.read_text() for p in (ROOT / "daemon/ecoz_ui").glob("*.py"))
        for flag in re.findall(r'flag_row\([^)]*?"([a-z-]+-(?:on|off))",\s*on_when_present', ui, re.S):
            self.assertIn(flag, flags)


class TestLaptopChanges(Base):
    def test_first_look_is_old_and_sent_once(self):
        self.fresh("autolock-on")
        self.assertEqual(self.sync.values()["autolock"], {"on": True, "at": 0.0})
        self.assertEqual(self.sync.check(), [])
        self.assertEqual(self.events("settings-ask"), [])  # an old "on" is never questioned

    def test_a_change_here_is_timestamped_and_sent(self):
        self.sync.check()
        self.sent.clear()
        (self.conf / "desk-off").touch()
        self.assertEqual(self.sync.check(), ["desk"])
        sent = self.events("settings")[0]["values"]["desk"]
        self.assertFalse(sent["on"])
        self.assertGreater(sent["at"], 0)

    def test_turning_on_a_tap_setting_here_asks_the_phone_and_waits(self):
        (self.conf / "proximity-on").touch()
        self.assertEqual(self.sync.check(), ["proximity"])
        self.assertFalse(self.flag("proximity-on"))  # not on until the phone does its part
        self.assertEqual(self.events("settings-ask"), [{"id": "proximity", "on": True}])
        self.assertEqual(self.notes, ["Finish on your phone"])

    def test_tap_setting_already_on_at_the_phone_stays_on(self):
        self.sync.phone_sync({"fresh": False, "values": {"proximity": {"on": True, "at": 5}}})
        (self.conf / "proximity-on").touch()
        self.sync.check()
        self.assertTrue(self.flag("proximity-on"))
        self.assertEqual(self.events("settings-ask"), [])


class TestMerge(Base):
    def test_first_time_on_only_if_on_on_both(self):
        self.fresh("hotspot-on", "live-off")           # hotspot: laptop on, phone on -> on
                                                       # live: laptop off, phone on -> off
        reply = self.sync.phone_sync({"fresh": True, "values": {
            "hotspot": {"on": True, "at": 0}, "live": {"on": True, "at": 0},
            "calls": {"on": False, "at": 0}}})          # laptop on (default), phone off -> off
        v = reply["values"]
        self.assertTrue(v["hotspot"]["on"])
        self.assertFalse(v["live"]["on"])
        self.assertFalse(v["calls"]["on"])
        self.assertTrue(self.flag("calls-off"))
        # the phone takes the settled values from the reply, so the laptop counts them as the phone's
        self.assertEqual(self.sync.phone_values()["live"], False)

    def test_a_change_the_phone_received_is_the_phones_too(self):
        self.sync.phone_sync({"fresh": True, "values": {"clipboard": {"on": True, "at": 0}}})
        (self.conf / "clipboard-sync-off").touch()
        self.sync.check()                               # delivered: the phone takes the newer value
        self.assertFalse(self.sync.phone_values()["clipboard"])

    def test_newest_change_wins_afterwards(self):
        self.sync.phone_sync({"fresh": True, "values": {"desk": {"on": True, "at": 0}}})
        (self.conf / "desk-off").touch()
        self.sync.check()                               # laptop turned desk mode off at t
        at = self.sync.values()["desk"]["at"]
        v = self.sync.phone_sync({"fresh": False, "values": {"desk": {"on": True, "at": at - 1}}})["values"]
        self.assertFalse(v["desk"]["on"])               # the phone's older "on" loses
        v = self.sync.phone_sync({"fresh": False, "values": {"desk": {"on": True, "at": at + 10}}})["values"]
        self.assertTrue(v["desk"]["on"])                # a newer one wins
        self.assertFalse(self.flag("desk-off"))

    def test_a_fresh_phone_takes_the_laptops_settings(self):
        self.sync.phone_sync({"fresh": True, "values": {"media_remote": {"on": True, "at": 0}}})
        (self.conf / "media-remote-off").touch()
        self.sync.check()
        v = self.sync.phone_sync({"fresh": True, "values": {"media_remote": {"on": True, "at": 9e9}}})["values"]
        self.assertFalse(v["media_remote"]["on"])

    def test_a_new_pairing_keeps_the_laptops_settings(self):
        self.sync.phone_sync({"fresh": True, "values": {"clipboard": {"on": True, "at": 0}}})
        (self.conf / "clipboard-sync-off").touch()
        self.sync.check()
        self.token = "token-2"                          # `ecoz forget`, then a new pairing
        v = self.sync.phone_sync({"fresh": True, "values": {"clipboard": {"on": True, "at": 0}}})["values"]
        self.assertFalse(v["clipboard"]["on"])

    def test_tap_setting_is_never_switched_on_for_the_phone(self):
        self.sync.phone_sync({"fresh": True, "values": {"calls": {"on": True, "at": 0}}})
        v = self.sync.phone_sync({"fresh": False, "values": {"calls": {"on": False, "at": 1}}})["values"]
        self.assertFalse(v["calls"]["on"])
        self.assertTrue(self.flag("calls-off"))

    def test_phone_only_values_are_kept_for_the_laptops_app(self):
        self.sync.phone_sync({"fresh": True, "values": {"texts": {"on": True, "at": 3}}})
        self.assertEqual(self.sync.status()["phone"]["texts"], True)


class TestSetFromTheOtherSide(Base):
    def test_phone_changes_a_laptop_setting(self):
        reply = self.sync.phone_set({"id": "standup", "on": True})
        self.assertTrue(reply["values"]["standup"]["on"])
        self.assertTrue(self.flag("standup-on"))

    def test_phone_may_tighten_but_not_loosen(self):
        self.assertTrue(self.sync.phone_set({"id": "autolock", "on": True})["values"]["autolock"]["on"])
        refused = self.sync.phone_set({"id": "autolock", "on": False})
        self.assertIn("refused", refused)
        self.assertTrue(self.flag("autolock-on"))
        self.assertIn("refused", self.sync.phone_set({"id": "phone_commands", "on": True}))
        self.assertIn("refused", self.sync.phone_set({"id": "laptop_confirm_files", "on": False}))
        with self.assertRaises(ValueError):
            self.sync.phone_set({"id": "texts", "on": True})  # a phone setting isn't stored here

    def test_laptop_changes_phone_settings(self):
        self.assertEqual(self.sync.set_phone("out_todos", False), "delivered")
        self.assertEqual(self.events("settings-set"), [{"id": "out_todos", "on": False}])
        self.assertEqual(self.sync.set_phone("texts", True), "asked")   # needs a tap on the phone
        self.assertEqual(self.events("settings-ask"), [{"id": "texts", "on": True}])
        self.assertEqual(self.sync.set_phone("texts", False), "delivered")
        self.assertEqual(self.sync.set_phone("phone_confirm_files", False), "Change this on the phone.")
        self.assertEqual(self.sync.set_phone("standup", True), "unknown setting")

    def test_laptop_turns_off_a_shared_setting_on_both(self):
        (self.conf / "proximity-on").touch()
        self.sync.check()
        self.sent.clear()
        self.sync.set_phone("proximity", False)
        self.assertFalse(self.flag("proximity-on"))
        self.assertFalse(self.events("settings")[0]["values"]["proximity"]["on"])

    def test_phone_offline_says_so(self):
        self.status = "queued"
        self.assertEqual(self.sync.set_phone("texts", True), "queued")
        self.assertEqual(self.notes, ["Phone not connected"])


if __name__ == "__main__":
    unittest.main()
