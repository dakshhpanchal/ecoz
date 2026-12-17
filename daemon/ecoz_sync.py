"""Settings shared between the laptop and the phone: one list (shared/settings.json), kept in step.

Every on/off setting has a kind:
  both    one switch for a feature that needs both devices; the laptop's flag file and the phone's
          preference always end up the same
  laptop  a flag file here; the phone shows it and may change it
  phone   a preference on the phone; the laptop shows it and may change it (through the phone)

Each value carries the time it last changed. When the two meet (every time the phone connects, and
whenever either side changes one), a "both" setting is decided like this:
  - neither side has synced with this pairing before (the first time after the update): on only if
    it is on on both, which is how these features already behaved;
  - only one side starts fresh (a reinstalled app, a new pairing): the side that kept its settings wins;
  - otherwise the newest change wins.

Limits:
  - "safe": from the other device such a setting can only be moved towards its safe value (the phone
    may turn auto-lock on but not off, and may turn phone commands off but not on).
  - "tap": a phone setting that needs a permission or a choice on the phone is never switched on from
    here; the phone is asked, and shows a notification to finish it with one tap.

The flag files stay the truth for the laptop: the service and the app read them as before. This module
only keeps a snapshot of them (settings-sync.json) to notice changes and timestamp them.
"""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

REGISTRY = Path(__file__).resolve().parent.parent / "shared" / "settings.json"
STATE_FILE = "settings-sync.json"


def load_registry(path=REGISTRY):
    data = json.loads(Path(path).read_text())
    return data["sections"], {s["id"]: s for s in data["settings"]}


def pairing_id(token):
    """A stand-in for the current pairing (a new token after `ecoz forget` means a fresh start)."""
    return hashlib.sha256(token.encode()).hexdigest()[:16] if token else ""


class SettingsSync:
    """The laptop's side. conf is ~/.config/ecoz; publish(event) sends an event to the phone."""

    def __init__(self, conf, publish=None, token=lambda: "", registry=REGISTRY, now=time.time,
                 notify=None, changed=None, check_now=True):
        self.conf = Path(conf)
        self.sections, self.settings = load_registry(registry)
        self._publish = publish or (lambda event, queue_offline=True: "offline")
        self._token = token
        self._now = now
        self._notify = notify or (lambda title, body: None)
        self._changed = changed or (lambda: None)
        self._lock = threading.Lock()
        self._state = self._load()
        if check_now:  # the service passes False and checks from watch(), so importing it writes nothing
            self.check()  # anything changed while the service was off (the CLI, an edit) gets its time now

    # ---- the laptop's own values ----------------------------------------------------------------
    def mine(self):
        """{id: setting} for what is stored here: kind both and laptop."""
        return {i: s for i, s in self.settings.items() if s["kind"] in ("both", "laptop")}

    def read_flag(self, setting):
        flag = setting["laptop"]
        return (self.conf / flag["flag"]).exists() == flag["on_when_present"]

    def write_flag(self, setting, on):
        flag = self.conf / setting["laptop"]["flag"]
        self.conf.mkdir(parents=True, exist_ok=True)
        if on == setting["laptop"]["on_when_present"]:
            flag.touch()
        else:
            flag.unlink(missing_ok=True)

    def values(self):
        """The laptop's {id: {"on", "at"}} for both and laptop settings, as last snapshotted."""
        with self._lock:
            return {i: dict(v) for i, v in self._state["laptop"].items()}

    def phone_values(self):
        """What the phone last said about its own (phone and both) settings: {id: bool}."""
        with self._lock:
            return {i: v["on"] for i, v in self._state["phone"].items()}

    # ---- noticing changes made here (the app, the tray, the CLI) ---------------------------------
    def check(self):
        """Compare the flag files with the snapshot; timestamp and send what changed. Returns the ids."""
        changed, first_seen = {}, set()
        with self._lock:
            known = self._state["laptop"]
            for i, s in self.mine().items():
                on = self.read_flag(s)
                if i not in known:  # the first snapshot: how things already were, older than any change
                    known[i] = {"on": on, "at": 0.0}
                    changed[i] = dict(known[i])
                    first_seen.add(i)
                elif known[i]["on"] != on:
                    known[i] = {"on": on, "at": self._now()}
                    changed[i] = dict(known[i])
            if changed:
                self._save()
        if not changed:
            return []
        asks = []
        for i in list(changed):
            s = self.settings[i]
            # turned on here, but the phone needs a tap to do its part: undo here and ask the phone
            if (i not in first_seen and s["kind"] == "both" and changed[i]["on"] and s.get("tap")
                    and not self.phone_values().get(i, False)):
                self._set_mine(i, False, at=self._state["laptop"][i]["at"])
                changed[i] = {"on": False, "at": self._state["laptop"][i]["at"]}
                asks.append(i)
        self._send_shared(changed)
        for i in asks:
            self.ask_phone(i, True)
        self._changed()
        return list(changed)

    def _send_shared(self, values):
        """Send changed laptop values. A shared one the phone received is now the phone's too: it takes a
        newer change, and answers with a sync if its own was newer still."""
        status = self._publish({"type": "settings", "value": json.dumps({"values": values})})
        if status == "delivered":
            with self._lock:
                for i, v in values.items():
                    theirs = self._state["phone"].get(i, {"on": False, "at": 0.0})
                    if self.settings[i]["kind"] != "both" or v["at"] < theirs["at"]:
                        continue  # not theirs, or theirs is newer (the phone will say so)
                    if v["on"] and self.settings[i].get("tap") and not theirs["on"]:
                        continue  # never switched on from afar
                    self._state["phone"][i] = dict(v)
                self._save()
        return status

    def _set_mine(self, setting_id, on, at):
        """Write a flag file and its snapshot together, so check() doesn't take it for a new change."""
        with self._lock:
            self._state["laptop"][setting_id] = {"on": on, "at": at}
            self._save()
        self.write_flag(self.settings[setting_id], on)

    # ---- phone -> laptop -------------------------------------------------------------------------
    def phone_sync(self, msg):
        """/v1/settings: the phone's values for its own and the shared settings.

        msg: {"fresh": bool, "values": {id: {"on": bool, "at": float}}}. Settles every shared setting
        by the rules above, stores the rest, and answers with the laptop's values after settling.
        """
        values = msg.get("values")
        if not isinstance(values, dict):
            raise ValueError("values")
        phone_fresh = bool(msg.get("fresh"))
        self.check()  # the laptop's own latest first
        with self._lock:
            laptop_never = self._state.get("pairing") is None  # never synced with any phone
            laptop_fresh = self._state.get("pairing") != pairing_id(self._token())  # not with this pairing
            known = self._state["laptop"]
            writes = {}
            for i, raw in values.items():
                s = self.settings.get(i)
                if s is None or s["kind"] == "laptop" or not isinstance(raw, dict):
                    continue
                theirs = {"on": bool(raw.get("on")), "at": float(raw.get("at") or 0.0)}
                self._state["phone"][i] = theirs
                if s["kind"] != "both":
                    continue
                ours = known.get(i, {"on": self.read_flag(s), "at": 0.0})
                if laptop_never and phone_fresh:  # the first time after the update
                    settled = {"on": ours["on"] and theirs["on"], "at": self._now()}
                elif phone_fresh:  # a reinstalled or newly paired phone: the laptop kept its settings
                    settled = ours
                elif laptop_fresh:  # the laptop starts over, the phone kept its settings
                    settled = theirs
                else:
                    settled = theirs if theirs["at"] > ours["at"] else ours
                if settled["on"] and not theirs["on"] and s.get("tap"):
                    settled = {"on": False, "at": settled["at"]}  # the phone must do its part by hand
                if settled["on"] != ours["on"] or settled["at"] != ours["at"]:
                    writes[i] = settled
                self._state["phone"][i] = dict(settled)  # the phone takes the settled value from the reply
            self._state["pairing"] = pairing_id(self._token())
            self._save()
        for i, settled in writes.items():
            self._set_mine(i, settled["on"], settled["at"])
        self._changed()
        return {"values": self.values()}

    def phone_set(self, msg):
        """/v1/settings/set: the phone changes one laptop (or shared) setting. Refuses loosening a safe one."""
        setting_id, on = str(msg.get("id")), bool(msg.get("on"))
        s = self.settings.get(setting_id)
        if s is None or s["kind"] == "phone":
            raise ValueError("unknown setting")
        if "safe" in s and on != s["safe"]:
            return {"refused": "Change this on the laptop.", "values": self.values()}
        self.check()
        self._set_mine(setting_id, on, self._now())
        self._changed()
        return {"values": self.values()}

    # ---- laptop -> phone -------------------------------------------------------------------------
    def set_phone(self, setting_id, on):
        """The laptop's app changes a phone (or shared) setting. Returns "delivered", "asked" or an error."""
        s = self.settings.get(setting_id)
        if s is None or s["kind"] == "laptop":
            return "unknown setting"
        if "safe" in s and bool(on) != s["safe"]:
            return "Change this on the phone."
        if s["kind"] == "both":
            if on and s.get("tap") and not self.phone_values().get(setting_id, False):
                return self.ask_phone(setting_id, True)
            self._set_mine(setting_id, bool(on), self._now())
            status = self._send_shared({setting_id: self.values()[setting_id]})
            self._changed()
            return status
        if on and s.get("tap"):
            return self.ask_phone(setting_id, True)
        return self._publish({"type": "settings-set", "value": json.dumps({"id": setting_id, "on": bool(on)})},
                             queue_offline=False)

    def ask_phone(self, setting_id, on):
        """Ask the phone to finish turning a setting on with one tap there."""
        status = self._publish({"type": "settings-ask", "value": json.dumps({"id": setting_id, "on": on})},
                               queue_offline=False)
        title = self.settings[setting_id]["title"]
        if status == "delivered":
            self._notify("Finish on your phone", f"Tap the ecoz notification on your phone to turn on “{title}”.")
        else:
            self._notify("Phone not connected", f"Turn on “{title}” in the ecoz app on your phone.")
        return "asked" if status == "delivered" else status

    # ---- for the laptop's app (/v1/status) -------------------------------------------------------
    def status(self):
        return {"laptop": {i: v["on"] for i, v in self.values().items()}, "phone": self.phone_values()}

    # ---- storage ---------------------------------------------------------------------------------
    def _load(self):
        try:
            state = json.loads((self.conf / STATE_FILE).read_text())
            if isinstance(state, dict):
                return {"laptop": dict(state.get("laptop") or {}), "phone": dict(state.get("phone") or {}),
                        "pairing": state.get("pairing")}
        except (OSError, ValueError):
            pass
        return {"laptop": {}, "phone": {}, "pairing": None}

    def _save(self):
        self.conf.mkdir(parents=True, exist_ok=True)
        path = self.conf / STATE_FILE
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=1, sort_keys=True))
        os.replace(tmp, path)

    def forget(self):
        """Unpaired: the next phone starts fresh, and this laptop's settings win against it."""
        with self._lock:
            self._state["phone"] = {}
            self._save()


def watch(sync, context):
    """Run sync.check() soon after anything changes in ~/.config/ecoz (a LOOP_HOOKS entry)."""
    from gi.repository import Gio, GLib

    sync.check()  # anything changed while the service was off (the CLI, an edit) gets its time now
    monitor = Gio.File.new_for_path(str(sync.conf)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
    pending = []
    flags = {s["laptop"]["flag"] for s in sync.mine().values()}

    def run():
        pending.clear()
        try:
            sync.check()
        except Exception as e:  # a bad moment on disk: the next change tries again
            print(f"settings sync: {e}", flush=True)
        return False

    def on_change(_monitor, file, _other, _event):
        if file.get_basename() in flags and not pending:
            source = GLib.timeout_source_new(300)  # a burst of edits becomes one check
            source.set_callback(lambda *_: run())
            source.attach(context)
            pending.append(source)

    monitor.connect("changed", on_change)
    watch.monitor = monitor  # kept alive for the life of the service
