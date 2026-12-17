"""The features that follow you around, wired into the service in one place so penger_daemon stays small.

Each feature lives in its own module and is imported only when the service starts it (or the phone
first asks), so a feature that is off costs an import at most. None of them adds a thread or a
timer of its own: they react to the moments the service already has (penger_moments, penger_hooks),
to D-Bus signals on the service's signal loop, and to the phone's posts.
"""
import sys


def _log(msg):
    print(msg, file=sys.stderr, flush=True)


class Around:
    def __init__(self, conf, moments, events, publish, notify_call, places, token, battery=None,
                 connected=lambda: False, desktop=None, open_app=lambda page=None: None):
        """places and token are functions: the Places object and the token exist only once the service runs."""
        self.conf, self.moments, self.events, self.publish = conf, moments, events, publish
        self.notify_call, self.places, self.token, self.battery = notify_call, places, token, battery
        self.connected, self.desktop, self.open_app = connected, desktop, open_app
        self.features = {}
        import penger_lastseen  # small, and it must hear presence from the first tick
        self.last_seen = penger_lastseen.LastSeen(conf, moments, self.ssid, connected)

    def _notify(self, title, body):
        from gi.repository import GLib
        self.notify_call("Notify", ("Penger", 0, "", title, GLib.markup_escape_text(body), [], {}, -1),
                         "(susssasa{sv}i)", "(u)")

    def _laptop_battery(self):
        """{"level", "charging"} of the laptop, or None."""
        return self.battery.snapshot().get("laptop") if self.battery else None

    def ssid(self):
        places = self.places()
        return places.ssid if places else None

    def place_kind(self):
        places = self.places()
        return places.kind() if places else None

    # ---- the signal loop ---------------------------------------------------------------------
    def start(self, context):
        """A LOOP_HOOKS entry: runs once on the service's signal loop."""
        from gi.repository import GLib
        self._start_left_behind(context)
        import penger_standup
        self.features["stand_up"] = penger_standup.StandUp(
            self.conf, self.moments, self.publish, self.connected, lambda: self.desktop().idle_seconds(),
            notify=self._notify, log=_log)
        import penger_reading
        self.features["reading"] = penger_reading.ReadingMode(
            self.conf, self.moments, lambda: self.desktop().idle_seconds(), self._laptop_battery, log=_log)
        import penger_callnotes
        self.features["call_notes"] = penger_callnotes.CallNotes(self.conf, self.events, log=_log)
        import penger_tagged
        self.features["desk_todos"] = penger_tagged.DeskTodos(
            self.conf, self.moments, self.events, self.notify_call, self.publish, self.open_app,
            idle_seconds=lambda: self.desktop().idle_seconds(), log=_log)
        # Places is made by another loop hook: subscribe once the loop runs, when every hook is done
        source = GLib.idle_source_new()
        source.set_callback(lambda *_: self._follow_places() and False)
        source.attach(context)

    def _start_left_behind(self, context):
        import penger_hotspot
        import penger_leftbehind as lb
        advertiser = penger_hotspot.Advertiser(self.token(), context, role=lb.ROLE, path=lb.ADVERT_PATH,
                                               interval_ms=lb.INTERVAL_MS)
        beacon = lb.LaptopBeacon(self.conf, self.publish, self.place_kind, advertiser, log=_log)
        beacon.start(context)
        self.features["left_behind"] = beacon

    def _follow_places(self):
        places = self.places()
        if places is not None and "left_behind" in self.features:
            places.listeners.append(lambda _kind: self._place_changed())

    def _place_changed(self):
        import penger_leftbehind as lb
        if lb.enabled(self.conf):
            self.features["left_behind"].announce()

    # ---- phone -> laptop ------------------------------------------------------------------------
    def posts(self):
        """Entries for penger_daemon.FEATURE_POSTS."""
        import penger_leftbehind as lb
        return {"/v1/left-behind": lb.phone_post(self.conf, self.place_kind),
                "/v1/timezone": lambda msg: self._feature("timezone").phone_post(msg)}

    def _feature(self, name):
        """Features made on first use, from a phone post."""
        if name not in self.features:
            if name == "timezone":
                import penger_timezone
                self.features[name] = penger_timezone.TravelZone(self.conf, self.moments, self.notify_call, log=_log)
        return self.features[name]

    def status(self):
        """Entries for penger_daemon.STATUS_HOOKS."""
        return {"last_seen": self.last_seen.snapshot}
