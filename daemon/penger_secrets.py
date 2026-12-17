"""Lock your secrets when you leave: password manager, SSH keys, GPG passphrases and the keyring.

When the phone walks away (the same judgement auto-lock uses, see penger_hooks.NearWatch), each
switched-on item from a fixed list is locked. Nothing here is a free command: every item is one
known D-Bus call or program with fixed arguments. All are off by default so nothing locks mid-task
by surprise, and like auto-lock it waits until you haven't touched the laptop for a while.
"""
import os
import subprocess
import threading

TIMEOUT = 5   # seconds for each D-Bus call or program


def _session_call(name, path, iface, method, args=None, reply=None, bus=None):
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    bus = bus or Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync(name, path, iface, method, args, GLib.VariantType(reply) if reply else None,
                         Gio.DBusCallFlags.NONE, TIMEOUT * 1000, None)


def _has_owner(name, call):
    try:
        from gi.repository import GLib
        return call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                    GLib.Variant("(s)", (name,)), "(b)").unpack()[0]
    except Exception:
        return False


def lock_keepassxc(call=_session_call, run=subprocess.run):
    if not _has_owner("org.keepassxc.KeePassXC.MainWindow", call):
        return "not running"
    call("org.keepassxc.KeePassXC.MainWindow", "/keepassxc", "org.keepassxc.KeePassXC.MainWindow",
         "lockAllDatabases")
    return "locked"


def lock_ssh(call=_session_call, run=subprocess.run):
    if not os.environ.get("SSH_AUTH_SOCK"):
        return "no SSH agent in the service's environment"
    result = run(["ssh-add", "-D"], stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
    return "keys removed" if result.returncode == 0 else "ssh-add failed"


def lock_gpg(call=_session_call, run=subprocess.run):
    result = run(["gpgconf", "--reload", "gpg-agent"], stdin=subprocess.DEVNULL, capture_output=True,
                 timeout=TIMEOUT)
    return "passphrases forgotten" if result.returncode == 0 else "gpgconf failed"


def lock_keyring(call=_session_call, run=subprocess.run):
    """GNOME Keyring (or anything else serving the Secret Service), and KWallet."""
    from gi.repository import GLib
    done = []
    if _has_owner("org.freedesktop.secrets", call):
        collections = call("org.freedesktop.secrets", "/org/freedesktop/secrets", "org.freedesktop.DBus.Properties",
                           "Get", GLib.Variant("(ss)", ("org.freedesktop.Secret.Service", "Collections")),
                           "(v)").unpack()[0]
        if collections:
            call("org.freedesktop.secrets", "/org/freedesktop/secrets", "org.freedesktop.Secret.Service", "Lock",
                 GLib.Variant("(ao)", (list(collections),)), "(aoo)")
        done.append("keyring locked")
    for version in ("6", "5"):
        name = f"org.kde.kwalletd{version}"
        if _has_owner(name, call):
            call(name, f"/modules/kwalletd{version}", "org.kde.KWallet", "closeAllWallets")
            done.append("KWallet closed")
            break
    return ", ".join(done) or "no keyring running"


# (setting name, label for Settings and the CLI, function)
ITEMS = (
    ("keepassxc", "KeePassXC databases", lock_keepassxc),
    ("ssh", "SSH agent keys", lock_ssh),
    ("gpg", "GPG passphrases", lock_gpg),
    ("keyring", "GNOME Keyring or KWallet", lock_keyring),
)


def flag_name(item):
    return f"secrets-{item}-on"


def enabled_items(conf):
    return [item for item in ITEMS if (conf / flag_name(item[0])).exists()]


def lock_now(conf, log=print, call=_session_call, run=subprocess.run):
    """Lock every switched-on item. Returns {name: result}. One failing never stops the others."""
    results = {}
    for name, _label, fn in enabled_items(conf):
        try:
            results[name] = fn(call=call, run=run)
        except Exception as e:
            results[name] = f"failed: {str(e)[:120]}"
        log(f"secrets: {name}: {results[name]}")
    return results


class SecretsGuard:
    """Listens to PhoneEvents: a Bluetooth phone-leave arms it, and it locks once you are idle."""

    def __init__(self, conf, idle_seconds, log=print, lock=None, background=None):
        self.conf, self._idle, self._log = conf, idle_seconds, log
        self._lock = lock or (lambda: lock_now(conf, log))
        self._background = background or (lambda fn: threading.Thread(target=fn, daemon=True,
                                                                       name="lock-secrets").start())
        self.pending = False

    def on_event(self, event, data):
        if event == "phone-leave" and data.get("source") == "bluetooth" and enabled_items(self.conf):
            self.pending = True
        elif event == "phone-arrive":
            self.pending = False

    def tick(self):
        """Call about once a second; does nothing unless the phone just left. Returns True when it locked."""
        if not self.pending:
            return False
        import penger_lock
        idle = self._idle()
        if idle is not None and idle < penger_lock.IDLE_BEFORE_LOCK:
            return False  # you are at the keyboard after all
        self.pending = False
        self._background(self._lock)
        return True


def cli(conf, args, report):
    """`penger secrets [<item> on|off | lock]`."""
    import sys
    names = [name for name, _l, _f in ITEMS]
    if args == ["lock"]:
        results = lock_now(conf, log=lambda _m: None)
        return report("\n".join(f"{n}: {r}" for n, r in results.items()) or "Nothing is switched on.")
    if len(args) == 2 and args[0] in names and args[1] in ("on", "off"):
        conf.mkdir(parents=True, exist_ok=True)
        flag = conf / flag_name(args[0])
        flag.touch() if args[1] == "on" else flag.unlink(missing_ok=True)
    elif args:
        sys.exit(f"usage: penger secrets [{'|'.join(names)} on|off] | penger secrets lock")
    lines = ["Locked when the phone walks away (needs proximity on):"]
    for name, label, _fn in ITEMS:
        lines.append(f"  {name:10} {label}: {'on' if (conf / flag_name(name)).exists() else 'off'}")
    report("\n".join(lines))
