"""Hooks: which scripts run, with what environment, no pile-up, and arrive/leave from presence."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_hooks


class FakeBus:
    def __init__(self):
        self.signals, self.calls = [], []

    def call_sync(self, name, path, iface, method, params, *rest):
        self.calls.append((method, params.unpack() if params is not None else None))

    def emit_signal(self, dest, path, iface, member, params):
        self.signals.append((iface, member, params.unpack()[0]))


def write_script(folder, name, body, mode=0o700):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(mode)
    return path


class TestHookScripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.out = self.conf / "out.txt"
        self.log = []

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_safe_executables_in_name_order(self):
        folder = self.conf / "hooks" / "sms.d"
        write_script(folder, "20-second", "true")
        write_script(folder, "10-first", "true")
        write_script(folder, "not-executable", "true", mode=0o600)
        write_script(folder, ".hidden", "true")
        write_script(folder, "backup~", "true")
        write_script(folder, "shared", "true", mode=0o772)
        hooks = penger_hooks.Hooks(self.conf, self.log.append)
        self.assertEqual([p.name for p in hooks.scripts("sms")], ["10-first", "20-second"])
        self.assertTrue(any("shared" in line for line in self.log))

    def test_no_folder_runs_nothing(self):
        hooks = penger_hooks.Hooks(self.conf, self.log.append, popen=lambda *a, **k: self.fail("ran"))
        self.assertEqual(hooks.fire("sms", {}), "none")

    def test_details_arrive_as_environment_not_arguments(self):
        write_script(self.conf / "hooks" / "call-ringing.d", "log",
                     f'printf "%s|%s|%s|%s" "$PENGER_EVENT" "$PENGER_NAME" "$PENGER_NUMBER" "$#" > "{self.out}"')
        hooks = penger_hooks.Hooks(self.conf, self.log.append)
        env = penger_hooks.hook_env("call-ringing", {"name": "Mum; rm -rf ~ $(id)", "number": "+44 1"})
        hooks.run_now("call-ringing", env)
        self.assertEqual(self.out.read_text(), "call-ringing|Mum; rm -rf ~ $(id)|+44 1|0")

    def test_slow_hook_is_stopped(self):
        write_script(self.conf / "hooks" / "sms.d", "slow", "sleep 30")
        hooks = penger_hooks.Hooks(self.conf, self.log.append)
        old = penger_hooks.HOOK_TIMEOUT
        penger_hooks.HOOK_TIMEOUT = 0.3
        try:
            start = time.monotonic()
            hooks.run_now("sms", {})
            self.assertLess(time.monotonic() - start, 5)
        finally:
            penger_hooks.HOOK_TIMEOUT = old
        self.assertTrue(any("stopped" in line for line in self.log))

    def test_repeats_while_running_coalesce_into_one_more_run(self):
        write_script(self.conf / "hooks" / "notification.d", "x", "true")
        gate, runs = threading.Event(), []

        class Proc:
            pid = 0

            def __init__(self, argv, env, **_):
                runs.append(env["PENGER_TITLE"])
                gate.wait(5)

            def wait(self, timeout=None):
                return 0

        hooks = penger_hooks.Hooks(self.conf, self.log.append, popen=Proc)
        self.assertEqual(hooks.fire("notification", {"PENGER_TITLE": "1"}), "started")
        for n in "234":
            self.assertEqual(hooks.fire("notification", {"PENGER_TITLE": n}), "queued")
        gate.set()
        for _ in range(100):
            if "notification" not in hooks._running:
                break
            time.sleep(0.02)
        self.assertEqual(runs, ["1", "4"])


class TestPhoneEvents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.bus = FakeBus()
        self.events = penger_hooks.PhoneEvents(self.conf, log=lambda _m: None, get_bus=lambda: self.bus)
        self.fired = []
        self.events.hooks.fire = lambda event, env: self.fired.append((event, env))

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_is_held_back_unless_allowed(self):
        self.events.notification("k1", "Messages", "pkg", "Mum", "secret body", sms=True)
        names = [e for e, _ in self.fired]
        self.assertEqual(names, ["sms", "notification"])
        self.assertNotIn("PENGER_TEXT", self.fired[0][1])
        self.assertEqual(self.fired[0][1]["PENGER_NAME"], "Mum")
        self.assertNotIn("text", self.bus.signals[0][2])
        (self.conf / "hooks-content-on").touch()
        self.events.notification("k2", "Messages", "pkg", "Mum", "hello", sms=True)
        self.assertEqual(self.fired[2][1]["PENGER_TEXT"], "hello")

    def test_signal_names_and_interface(self):
        self.events.notification("k", "Slack", "com.slack", "Ann", "hi")
        iface, member, data = self.bus.signals[0]
        self.assertEqual((iface, member), ("app.penger.Phone", "Notification"))
        self.assertEqual(data["app"], "Slack")

    def test_updates_to_the_same_notification_fire_once(self):
        self.events.notification("k", "Slack", "p", "Ann", "hi")
        self.events.notification("k", "Slack", "p", "Ann", "hi")
        self.events.notification("k", "Slack", "p", "Ann", "hi again")
        self.assertEqual(len(self.fired), 2)

    def test_call_ended_says_answered_and_duration(self):
        self.events.call_state("ringing", "+1", "Ravi", now=0)
        self.events.call_state("active", "+1", "Ravi", now=5)
        self.events.call_state("ended", "", "", now=65)
        self.assertEqual([e for e, _ in self.fired], ["call-ringing", "call-ended"])
        env = self.fired[1][1]
        self.assertEqual((env["PENGER_NAME"], env["PENGER_ANSWERED"], env["PENGER_DURATION"]), ("Ravi", "yes", "60"))

    def test_missed_call(self):
        self.events.call_state("ringing", "+1", "", now=0)
        self.events.call_state("ended", "+1", "", now=20)
        self.assertEqual(self.fired[1][1]["PENGER_ANSWERED"], "no")

    def test_arrive_and_leave_start_and_stop_the_target(self):
        near = {"state": "near", "rssi": -60, "peak_rssi": -60, "seen_seconds_ago": 1}
        far = {"state": "away", "rssi": -95, "peak_rssi": -95, "seen_seconds_ago": 2}
        for t in range(10):
            self.events.presence_tick(near, True, now=t)
        for t in range(10, 50):
            self.events.presence_tick(far, True, now=t)
        self.assertEqual([e for e, _ in self.fired], ["phone-arrive", "phone-leave"])
        units = [c for c in self.bus.calls if c[0] in ("StartUnit", "StopUnit")]
        self.assertEqual(units, [("StartUnit", ("penger-phone-near.target", "replace")),
                                 ("StopUnit", ("penger-phone-near.target", "replace"))])
        self.assertEqual(self.fired[1][1]["PENGER_SOURCE"], "bluetooth")


class TestNearWatch(unittest.TestCase):
    def test_a_quiet_phone_on_the_desk_does_not_leave(self):
        watch = penger_hooks.NearWatch()
        for t in range(10):
            watch.tick({"rssi": -60, "peak_rssi": -60, "seen_seconds_ago": 1}, False, now=t)
        self.assertTrue(watch.near)
        for t in range(10, 200):  # fades, but one strong reading in the window proves it is here
            self.assertIsNone(watch.tick({"rssi": -92, "peak_rssi": -70, "seen_seconds_ago": 20}, False, now=t))

    def test_without_bluetooth_the_connection_decides_with_grace(self):
        watch = penger_hooks.NearWatch()
        self.assertEqual(watch.tick(None, True, now=0), ("arrive", "connection"))
        self.assertIsNone(watch.tick(None, False, now=1))
        self.assertIsNone(watch.tick(None, True, now=30))   # a Wi-Fi blip
        self.assertIsNone(watch.tick(None, False, now=31))
        self.assertEqual(watch.tick(None, False, now=31 + penger_hooks.CONNECTION_GRACE), ("leave", "connection"))

    def test_never_seen_never_leaves(self):
        watch = penger_hooks.NearWatch()
        for t in range(200):
            self.assertIsNone(watch.tick({"rssi": None, "peak_rssi": None, "seen_seconds_ago": None}, False, now=t))


class TestSms(unittest.TestCase):
    def test_is_sms(self):
        self.assertTrue(penger_hooks.is_sms({"sms": True, "package": "x"}))
        self.assertTrue(penger_hooks.is_sms({"package": "com.google.android.apps.messaging"}))
        self.assertFalse(penger_hooks.is_sms({"package": "com.slack"}))


if __name__ == "__main__":
    unittest.main()
