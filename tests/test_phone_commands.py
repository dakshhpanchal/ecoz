"""Commands from the phone: the laptop's list, IDs only, no shell, no double starts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_actions


class FakeProc:
    def __init__(self, argv, **kw):
        self.argv, self.kw, self.done = argv, kw, False

    def poll(self):
        return 0 if self.done else None


class TestPhoneCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        self.started, self.notes, self.calls = [], [], []

        def popen(argv, **kw):
            proc = FakeProc(argv, **kw)
            self.started.append(proc)
            return proc

        self.pc = penger_actions.PhoneCommands(
            self.conf, lock=lambda: self.calls.append("lock"), suspend=lambda: self.calls.append("suspend"),
            notify=lambda *a: self.notes.append(a), log=lambda _m: None, popen=popen, background=lambda fn: fn())

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self):
        return {c["name"]: c["id"] for c in self.pc.list({})["commands"]}

    def test_builtins_by_default(self):
        self.assertEqual(list(self.ids()), ["Lock", "Suspend", "Mute"])
        self.pc.run({"id": "lock"})
        self.pc.run({"id": "suspend"})
        self.assertEqual(self.calls, ["lock", "suspend"])
        self.pc.run({"id": "mute"})
        self.assertIn("toggle", self.started[0].argv)

    def test_toml_commands_run_as_argument_lists(self):
        (self.conf / "commands.toml").write_text(
            '"Start backup" = ["systemctl", "--user", "start", "backup.service"]\n'
            'Suspend = false\n'
            'bad = "rm -rf ~"\n')
        ids = self.ids()
        self.assertEqual(list(ids), ["Lock", "Mute", "Start backup"])
        self.assertEqual(self.pc.run({"id": ids["Start backup"]}), {"ran": "Start backup"})
        proc = self.started[0]
        self.assertEqual(proc.argv, ["systemctl", "--user", "start", "backup.service"])
        self.assertNotIn("shell", proc.kw)
        self.assertEqual(self.notes, [("Ran from your phone", "Start backup")])

    def test_json_file_and_commands_table(self):
        (self.conf / "commands.json").write_text(json.dumps({"commands": {"Hi": ["notify-send", "hi"]}}))
        self.assertIn("Hi", self.ids())

    def test_suspend_hidden_cannot_be_run(self):
        (self.conf / "commands.toml").write_text("Suspend = false\n")
        self.assertFalse(self.pc.run({"id": "suspend"})["ok"])
        self.assertEqual(self.calls, [])

    def test_unknown_or_stale_id_runs_nothing(self):
        (self.conf / "commands.toml").write_text('A = ["true"]\n')
        old = self.ids()["A"]
        (self.conf / "commands.toml").write_text('A = ["false"]\n')  # edited: the old ID must not run the new one
        self.assertFalse(self.pc.run({"id": old})["ok"])
        self.assertFalse(self.pc.run({"id": "rm -rf /"})["ok"])
        self.assertEqual(self.started, [])
        with self.assertRaises(ValueError):
            self.pc.run({"id": ["lock"]})

    def test_no_second_copy_while_running(self):
        (self.conf / "commands.toml").write_text('Long = ["sleep", "100"]\n')
        cid = self.ids()["Long"]
        self.pc.run({"id": cid})
        self.assertFalse(self.pc.run({"id": cid})["ok"])
        self.started[0].done = True
        self.assertEqual(self.pc.run({"id": cid}), {"ran": "Long"})

    def test_switched_off(self):
        (self.conf / penger_actions.OFF_FLAG).touch()
        self.assertEqual(self.pc.list({}), {"enabled": False, "commands": []})
        self.assertFalse(self.pc.run({"id": "lock"})["ok"])
        self.assertEqual(self.calls, [])

    def test_broken_file_keeps_builtins(self):
        (self.conf / "commands.toml").write_text("this is not = = toml")
        self.assertEqual(list(self.ids()), ["Lock", "Suspend", "Mute"])


if __name__ == "__main__":
    unittest.main()
