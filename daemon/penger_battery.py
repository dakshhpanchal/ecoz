"""Battery on both devices: each side sees the other's level, and a low or full battery raises a nudge.

The phone reports its level when it changes meaningfully (plugged in or out, every 5 %, or crossing a
threshold), from Android's battery broadcast; nothing is polled. The laptop's own level comes from
UPower's PropertiesChanged signal on its DisplayDevice, received on the service's existing D-Bus
thread, and is pushed to the phone over the event stream under the same rule.

Alerts:
  phone at 15 % or less, not charging  -> laptop notification "plug it into the laptop"
  phone at 80 % or more while charging -> laptop notification "unplug it" (off by default)
  laptop at 15 % or less, not charging -> the event to the phone carries alert "low"
Each fires once, and again only after the battery has been charged (or used) well past the threshold.
"""
import json
import sys
import threading
import time

LOW = 15            # percent: "plug it in"
LOW_RESET = 20      # the low alert re-arms above this, or when charging starts
FULL = 80           # percent: "you may unplug" (a battery-health habit)
FULL_RESET = 75     # the unplug reminder re-arms below this, or when unplugged
STEP = 5            # report a level change only once it moved this much

UPOWER = "org.freedesktop.UPower"
DISPLAY_DEVICE = "/org/freedesktop/UPower/devices/DisplayDevice"
DEVICE_IFACE = "org.freedesktop.UPower.Device"
BATTERY_TYPE = 2
CHARGING_STATES = (1, 4, 5)  # charging, fully charged, pending charge: all mean "plugged in"


def meaningful(previous, level, charging):
    """Is this worth telling the other device? previous is the last one sent ({"level", "charging"}) or None."""
    if previous is None:
        return True
    old = previous["level"]
    return (charging != previous["charging"] or abs(level - old) >= STEP
            or (level <= LOW) != (old <= LOW) or (level >= FULL) != (old >= FULL))


class Alerts:
    """Decides when a level deserves an alert, once per crossing."""

    def __init__(self):
        self.low_sent = False
        self.full_sent = False

    def update(self, level, charging):
        """Returns "low", "full" or None."""
        if charging or level > LOW_RESET:
            self.low_sent = False
        if not charging or level < FULL_RESET:
            self.full_sent = False
        if not charging and level <= LOW and not self.low_sent:
            self.low_sent = True
            return "low"
        if charging and level >= FULL and not self.full_sent:
            self.full_sent = True
            return "full"
        return None


def clean_report(msg):
    """The phone's report, checked: {"level": 0-100, "charging": bool}. Raises ValueError otherwise."""
    level, charging = msg["level"], msg["charging"]
    if isinstance(level, bool) or not isinstance(level, (int, float)) or not 0 <= level <= 100:
        raise ValueError("bad level")
    if not isinstance(charging, bool):
        raise ValueError("bad charging")
    return {"level": int(round(level)), "charging": charging}


class Battery:
    """Both batteries as last heard, plus the alerts. publish(event) sends to the phone, notify(title, body) shows here."""

    def __init__(self, conf, publish, notify):
        self._conf = conf
        self._publish = publish
        self._notify = notify
        self._lock = threading.Lock()
        self.phone = None        # {"level", "charging", "time"}
        self.laptop = None
        self._laptop_sent = None
        self._phone_alerts = Alerts()
        self._laptop_alerts = Alerts()

    # ---- settings (flag files shared with the app, the tray and the CLI) ------------------
    def alerts_enabled(self):
        return not (self._conf / "battery-alerts-off").exists()

    def unplug_reminder_enabled(self):
        return (self._conf / "battery-unplug-on").exists()

    def snapshot(self, phone_connected=True):
        """Both batteries. The phone's is left out while it is away: an old level would mislead."""
        with self._lock:
            return {"phone": dict(self.phone) if self.phone and phone_connected else None,
                    "laptop": dict(self.laptop) if self.laptop else None}

    # ---- the phone's side ----------------------------------------------------------------
    def phone_report(self, msg):
        """Phone -> laptop: its level. Answers with the laptop's, and re-sends it as an event so a
        freshly connected phone always has it."""
        report = clean_report(msg)
        with self._lock:
            self.phone = {**report, "time": time.time()}
            alert = self._phone_alerts.update(report["level"], report["charging"])
            laptop = dict(self.laptop) if self.laptop else None
        if alert == "low" and self.alerts_enabled():
            self._notify(f"Phone battery at {report['level']}%", "Plug it into the laptop to charge it.")
        elif alert == "full" and self.alerts_enabled() and self.unplug_reminder_enabled():
            self._notify(f"Phone charged to {report['level']}%",
                         "You can unplug it now: stopping around 80% helps its battery last longer.")
        if laptop and msg.get("want_laptop"):
            self._send_laptop(laptop, None)
        return {"laptop": laptop}

    # ---- the laptop's side ---------------------------------------------------------------
    def laptop_changed(self, level, charging):
        """UPower says the laptop's battery changed. Tell the phone when it matters."""
        level = int(round(level))
        with self._lock:
            self.laptop = {"level": level, "charging": charging, "time": time.time()}
            alert = self._laptop_alerts.update(level, charging)
            if not meaningful(self._laptop_sent, level, charging) and alert != "low":
                return
            self._laptop_sent = {"level": level, "charging": charging}
        self._send_laptop(self.laptop, alert if alert == "low" and self.alerts_enabled() else None)

    def _send_laptop(self, laptop, alert):
        value = {"level": laptop["level"], "charging": laptop["charging"]}
        if alert:
            value["alert"] = alert
        self._publish({"type": "battery", "value": json.dumps(value)})

    def watch_laptop(self):
        """Read the laptop's battery and follow UPower's signals. Call on a thread running a GLib main loop.

        Does nothing on a machine without a battery or without UPower.
        """
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            props = bus.call_sync(UPOWER, DISPLAY_DEVICE, "org.freedesktop.DBus.Properties", "GetAll",
                                  GLib.Variant("(s)", (DEVICE_IFACE,)), GLib.VariantType("(a{sv})"),
                                  Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        except Exception as e:  # no UPower: a desktop, or a minimal system
            print(f"battery: UPower unavailable ({e})", file=sys.stderr, flush=True)
            return False
        if not props.get("IsPresent") or props.get("Type") != BATTERY_TYPE:
            return False
        state = dict(props)

        def apply():
            self.laptop_changed(float(state.get("Percentage", 0)), state.get("State") in CHARGING_STATES)

        def on_changed(_bus, _sender, _path, _iface, _signal, params):
            _iface_name, changed, _invalidated = params.unpack()
            if "Percentage" in changed or "State" in changed:
                state.update(changed)
                apply()

        bus.signal_subscribe(UPOWER, "org.freedesktop.DBus.Properties", "PropertiesChanged", DISPLAY_DEVICE,
                             DEVICE_IFACE, Gio.DBusSignalFlags.NONE, on_changed)
        apply()
        return True


def describe(info):
    """'54%, charging' for one device's snapshot, or 'unknown'."""
    if not info:
        return "unknown"
    return f"{info['level']}%" + (", charging" if info.get("charging") else "")


def battery_line(snapshot):
    """'Phone 54%, charging · Laptop 80%' for the app and the tray, or None when neither is known."""
    snapshot = snapshot or {}
    parts = [f"{name} {describe(snapshot[key])}" for key, name in (("phone", "Phone"), ("laptop", "Laptop"))
             if snapshot.get(key)]
    return " · ".join(parts) or None


def cli(args, conf, report):
    """`penger battery [alerts|unplug] [on|off]`: both levels, and the two alert switches."""
    flags = {"alerts": ("Battery alerts are", conf / "battery-alerts-off", False),
             "unplug": ("The 80% unplug reminder is", conf / "battery-unplug-on", True)}
    if args and args[0] in flags:
        label, flag, on_when_present = flags[args[0]]
        if len(args) > 1:
            if args[1] not in ("on", "off"):
                sys.exit(f"usage: penger battery {args[0]} [on|off]")
            conf.mkdir(parents=True, exist_ok=True)
            if (args[1] == "on") == on_when_present:
                flag.touch()
            else:
                flag.unlink(missing_ok=True)
        return report(f"{label} {'on' if flag.exists() == on_when_present else 'off'}.")
    if args:
        sys.exit("usage: penger battery [alerts|unplug] [on|off]")
    try:
        from penger_ui import client
        levels = client.status().get("battery") or {}
    except Exception:
        return report("The Penger service isn't running.", failed=True)
    alerts = "off" if (conf / "battery-alerts-off").exists() else "on"
    unplug = "on" if (conf / "battery-unplug-on").exists() else "off"
    report(f"Phone: {describe(levels.get('phone'))}\nLaptop: {describe(levels.get('laptop'))}\n"
           f"Alerts: {alerts}; unplug reminder at {FULL}%: {unplug}")
