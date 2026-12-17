"""Lock your secrets when you leave: fixed calls only, off by default, waits until you're idle."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_secrets


class FakeDBus:
    def __init__(self, owners=(), collections=("/org/freedesktop/secrets/collection/login",)):
        self.owners, self.collections, self.calls = set(owners), list(collections), []

    def __call__(self, name, path, iface, method, args=None, reply=None):
        from gi.repository import GLib
        self.calls.append((name, method, args.unpack() if args is not None else None))
        if method == "NameHasOwner":
            return GLib.Variant("(b)", (args.unpack()[0] in self.owners,))
        if method == "Get":
            return GLib.Variant("(v)", (GLib.Variant("ao", self.collections),))
        return None


class FakeRun:
    def __init__(self, code=0):
        self.code, self.argvs = code, []

    def __call__(self, argv, **kw):
        self.argvs.append(argv)
        return subprocess.CompletedProcess(argv, self.code)


class TestLockers(unittest.TestCase):
    def test_keepassxc_only_when_running(self):
        bus = FakeDBus()
        self.assertEqual(penger_secrets.lock_keepassxc(call=bus), "not running")
        bus.owners.add("org.keepassxc.KeePassXC.MainWindow")
        self.assertEqual(penger_secrets.lock_keepassxc(call=bus), "locked")
        self.assertEqual(bus.calls[-1][:2], ("org.keepassxc.KeePassXC.MainWindow", "lockAllDatabases"))

    def test_ssh_and_gpg_are_fixed_argv(self):
        run = FakeRun()
        env = dict(penger_secrets.os.environ)
        penger_secrets.os.environ["SSH_AUTH_SOCK"] = "/run/agent"
        try:
            penger_secrets.lock_ssh(run=run)
        finally:
            penger_secrets.os.environ.clear()
            penger_secrets.os.environ.update(env)
        penger_secrets.lock_gpg(run=run)
        self.assertEqual(run.argvs, [["ssh-add", "-D"], ["gpgconf", "--reload", "gpg-agent"]])

    def test_ssh_without_agent(self):
        env = dict(penger_secrets.os.environ)
        penger_secrets.os.environ.pop("SSH_AUTH_SOCK", None)
        try:
            run = FakeRun()
            self.assertIn("no SSH agent", penger_secrets.lock_ssh(run=run))
            self.assertEqual(run.argvs, [])
        finally:
            penger_secrets.os.environ.clear()
            penger_secrets.os.environ.update(env)

    def test_keyring_locks_collections_and_closes_kwallet(self):
        bus = FakeDBus(owners={"org.freedesktop.secrets", "org.kde.kwalletd6"})
        self.assertEqual(penger_secrets.lock_keyring(call=bus), "keyring locked, KWallet closed")
        methods = [(n, m, a) for n, m, a in bus.calls if m not in ("NameHasOwner", "Get")]
        self.assertEqual(methods, [("org.freedesktop.secrets", "Lock", (["/org/freedesktop/secrets/collection/login"],)),
                                   ("org.kde.kwalletd6", "closeAllWallets", None)])


class TestLockNow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_off_by_default(self):
        run = FakeRun()
        self.assertEqual(penger_secrets.lock_now(self.conf, log=lambda _m: None, call=FakeDBus(), run=run), {})
        self.assertEqual(run.argvs, [])

    def test_only_switched_on_and_failures_dont_stop_others(self):
        (self.conf / "secrets-keepassxc-on").touch()
        (self.conf / "secrets-gpg-on").touch()

        def broken(*a, **k):
            raise RuntimeError("bus gone")

        run = FakeRun()
        results = penger_secrets.lock_now(self.conf, log=lambda _m: None, call=broken, run=run)
        self.assertEqual(set(results), {"keepassxc", "gpg"})
        self.assertEqual(results["keepassxc"], "not running")  # NameHasOwner failing reads as not running
        self.assertEqual(run.argvs, [["gpgconf", "--reload", "gpg-agent"]])


class TestGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conf = Path(self.tmp.name)
        (self.conf / "secrets-ssh-on").touch()
        self.idle = 100
        self.locked = []
        self.guard = penger_secrets.SecretsGuard(self.conf, lambda: self.idle, log=lambda _m: None,
                                                 lock=lambda: self.locked.append(1), background=lambda fn: fn())

    def tearDown(self):
        self.tmp.cleanup()

    def test_locks_once_after_bluetooth_leave(self):
        self.assertFalse(self.guard.tick())
        self.guard.on_event("phone-leave", {"source": "bluetooth"})
        self.assertTrue(self.guard.tick())
        self.assertFalse(self.guard.tick())
        self.assertEqual(self.locked, [1])

    def test_waits_while_you_type_and_cancels_on_return(self):
        self.idle = 3
        self.guard.on_event("phone-leave", {"source": "bluetooth"})
        self.assertFalse(self.guard.tick())
        self.guard.on_event("phone-arrive", {"source": "bluetooth"})
        self.idle = 100
        self.assertFalse(self.guard.tick())
        self.assertEqual(self.locked, [])

    def test_connection_drop_or_nothing_enabled_does_not_arm(self):
        self.guard.on_event("phone-leave", {"source": "connection"})
        self.assertFalse(self.guard.pending)
        (self.conf / "secrets-ssh-on").unlink()
        self.guard.on_event("phone-leave", {"source": "bluetooth"})
        self.assertFalse(self.guard.pending)


if __name__ == "__main__":
    unittest.main()
