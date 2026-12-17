"""Run laptop commands from the phone: the laptop defines them, the phone only picks one by ID.

Built in: Lock, Suspend and Mute. Your own go in ~/.config/penger/commands.toml (or commands.json),
each a name and the program to run with its arguments:

    "Start backup" = ["systemctl", "--user", "start", "backup.service"]
    Suspend = false          # hide a built-in one

The phone is sent names and opaque IDs, and sends back only an ID. The command runs as a list of
arguments, never through a shell, so nothing the phone sends can become part of a command. An ID
is a hash of the name and the arguments, so editing a command makes an old ID stale instead of
running something else. The file is read when the phone asks, so there is nothing to watch.
"""
import hashlib
import json
import shutil
import subprocess
import threading

OFF_FLAG = "phone-commands-off"   # present = the phone can't run anything
MAX_ARGS = 64
MAX_COMMANDS = 50
BUILTINS = (("lock", "Lock"), ("suspend", "Suspend"), ("mute", "Mute"))


def command_id(name, argv):
    return "u" + hashlib.sha256(json.dumps([name, argv]).encode()).hexdigest()[:12]


def load(conf, log=print):
    """The user's commands as {name: argv}, plus the built-in IDs they hid. Bad entries are skipped."""
    raw = {}
    toml_file, json_file = conf / "commands.toml", conf / "commands.json"
    try:
        if toml_file.exists():
            import tomllib
            raw = tomllib.loads(toml_file.read_text())
        elif json_file.exists():
            raw = json.loads(json_file.read_text())
    except (OSError, ValueError) as e:  # tomllib.TOMLDecodeError is a ValueError
        log(f"commands: can't read {toml_file if toml_file.exists() else json_file}: {e}")
        return {}, set()
    if isinstance(raw.get("commands"), dict):
        raw = raw["commands"]
    if not isinstance(raw, dict):
        return {}, set()
    builtin_names = {name.lower(): bid for bid, name in BUILTINS}
    commands, hidden = {}, set()
    for name, argv in raw.items():
        name = str(name).strip()[:60]
        if argv is False and name.lower() in builtin_names:
            hidden.add(builtin_names.get(name.lower(), name.lower()))
        elif (isinstance(argv, list) and 0 < len(argv) <= MAX_ARGS and all(isinstance(a, str) for a in argv)
              and argv[0] and name):
            commands[name] = list(argv)
        else:
            log(f"commands: skipping {name!r}: give a list of strings, like [\"program\", \"argument\"]")
        if len(commands) >= MAX_COMMANDS:
            break
    return commands, hidden


def mute_argv():
    if shutil.which("wpctl"):
        return ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
    return ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"]


class PhoneCommands:
    """The FEATURE_POSTS handlers: /v1/commands lists, /v1/commands/run runs one."""

    def __init__(self, conf, lock, suspend, notify, log=print, popen=subprocess.Popen, background=None):
        self.conf = conf
        self._lock_screen, self._suspend, self._notify, self._log, self._popen = lock, suspend, notify, log, popen
        self._background = background or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self._running = {}   # id -> Popen, so a double tap doesn't start a second copy

    def enabled(self):
        return not (self.conf / OFF_FLAG).exists()

    def available(self):
        """[(id, name, what)] in the order the phone shows them: built-ins first."""
        commands, hidden = load(self.conf, self._log)
        out = [(bid, name, bid) for bid, name in BUILTINS if bid not in hidden]
        out += [(command_id(name, argv), name, argv) for name, argv in commands.items()]
        return out

    def list(self, _msg):
        if not self.enabled():
            return {"enabled": False, "commands": []}
        return {"enabled": True, "commands": [{"id": cid, "name": name} for cid, name, _ in self.available()]}

    def run(self, msg):
        wanted = msg["id"]
        if not isinstance(wanted, str):
            raise ValueError("bad id")
        if not self.enabled():
            return {"ok": False, "error": "Running commands from the phone is off on the laptop."}
        found = next(((name, what) for cid, name, what in self.available() if cid == wanted), None)
        if found is None:
            return {"ok": False, "error": "That command isn't on the laptop any more."}
        name, what = found
        if what == "lock":
            self._background(self._lock_screen)
        elif what == "suspend":
            self._background(self._suspend)  # after this reply has gone out
        else:
            argv = mute_argv() if what == "mute" else what
            busy = self._running.get(wanted)
            if busy is not None and busy.poll() is None:
                return {"ok": False, "error": f"{name} is still running."}
            try:
                self._running[wanted] = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError as e:
                self._log(f"commands: {name} would not start: {e}")
                return {"ok": False, "error": f"{name} couldn't start on the laptop."}
            for cid in [c for c, p in self._running.items() if p.poll() is not None]:
                del self._running[cid]  # also reaps finished ones
        self._log(f"commands: the phone ran {name}")
        if what not in ("lock", "suspend", "mute"):
            self._notify("Ran from your phone", name)
        return {"ran": name}


def cli(conf, args, report):
    """`penger commands [on|off]`: show the commands the phone can run, or switch it."""
    import sys
    flag = conf / OFF_FLAG
    if args and args[0] in ("on", "off"):
        conf.mkdir(parents=True, exist_ok=True)
        flag.unlink(missing_ok=True) if args[0] == "on" else flag.touch()
    elif args:
        sys.exit("usage: penger commands [on|off]")
    pc = PhoneCommands(conf, None, None, None, log=lambda m: print(m, file=sys.stderr))
    lines = [f"Running commands from the phone is {'on' if pc.enabled() else 'off'}."]
    for _cid, name, what in pc.available():
        lines.append(f"  {name}: {'built in' if isinstance(what, str) else ' '.join(what)}")
    lines.append(f"Add your own in {conf / 'commands.toml'} (see docs/phone-commands.md).")
    report("\n".join(lines))
