"""Left behind: the phone warns "Laptop left behind" when you walk off without it, away from home.

The laptop broadcasts a Bluetooth beacon of its own while it is awake and the feature is on: role
4, the same tagged format as the other beacons (penger_presence), so only your phone recognises it
and the tag changes every 30 seconds. It reuses the hotspot request's advertiser (penger_hotspot),
at a slow interval, since the phone only needs to notice that it stops.

The phone does the watching, with a Bluetooth scan that Android runs in the Bluetooth chip and that
wakes Penger only when the beacon is first found or lost. Lost, while the laptop's place (penger_places,
judged from its Wi-Fi network) isn't Home, means you walked off without it: one notification.

So the phone knows, the laptop tells it its place kind whenever the network or its mark changes, and
that it is about to sleep (logind's PrepareForSleep), because a laptop closed in a bag also stops
broadcasting. All of it rides on the existing event stream.

Off by default: `penger left-behind on`, or the switch in either app.
"""
import json

FLAG = "left-behind-on"
ROLE = 4                          # the laptop is awake here (penger_presence has 1 to 3)
ADVERT_PATH = "/app/penger/advert1"
INTERVAL_MS = (600, 900)          # slow: only the beacon's disappearance matters


def enabled(conf):
    return (conf / FLAG).exists()


def set_enabled(conf, on):
    conf.mkdir(parents=True, exist_ok=True)
    if on:
        (conf / FLAG).touch()
    else:
        (conf / FLAG).unlink(missing_ok=True)


def state(conf, place_kind):
    """What the phone is told: whether the laptop broadcasts, and the kind of place it is in."""
    return {"on": enabled(conf), "place": place_kind or ""}


def phone_post(conf, place_kind):
    """/v1/left-behind: {"on": bool} switches it from the phone; {} only asks. Answers with the state."""
    def handle(msg):
        on = msg.get("on")
        if on is not None:
            if not isinstance(on, bool):
                raise ValueError("bad on")
            set_enabled(conf, on)
        return state(conf, place_kind())
    return handle


class LaptopBeacon:
    """Broadcasts the role-4 beacon while the flag is set. Lives on the service's signal loop."""

    def __init__(self, conf, publish, place_kind, advertiser, log=lambda *_: None):
        self._conf, self._publish, self._place_kind, self._log = conf, publish, place_kind, log
        self._advertiser = advertiser
        self._monitor = None
        self._was_on = None

    def start(self, context=None):
        """Follow the flag file (inotify) and logind's sleep signal. Nothing else runs."""
        from gi.repository import Gio
        self._monitor = Gio.File.new_for_path(str(self._conf)).monitor_directory(Gio.FileMonitorFlags.NONE, None)
        self._monitor.connect("changed", lambda _m, f, *_: f.get_basename() == FLAG and self.apply())
        Gio.bus_get_sync(Gio.BusType.SYSTEM).signal_subscribe(
            "org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep", "/org/freedesktop/login1",
            None, Gio.DBusSignalFlags.NONE, lambda *args: self.sleeping(args[-1].unpack()[0]))
        self.apply()

    def apply(self):
        on = enabled(self._conf)
        self._advertiser.set_wanted(on)
        if on != self._was_on:
            if self._was_on is not None:
                self._log(f"left behind: beacon {'on' if on else 'off'}")
                self.announce()
            self._was_on = on

    def announce(self, *_):
        """Tell the phone the switch and the place (on a change; the phone also asks on every connect)."""
        self._publish({"type": "left-behind", "value": json.dumps(state(self._conf, self._place_kind()))},
                      queue_offline=False)

    def sleeping(self, going):
        """The laptop is about to suspend: its beacon is about to stop, and that isn't you leaving it."""
        if not enabled(self._conf):
            return
        if going:
            self._publish({"type": "left-behind", "value": json.dumps({"sleep": True})}, queue_offline=False)
        else:  # awake again: BlueZ may have dropped the advertisement while asleep
            self._advertiser.set_wanted(False)
            self._advertiser.set_wanted(True)
