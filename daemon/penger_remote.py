"""Media remote, both ways.

Laptop -> phone: the laptop's players (MPRIS) are followed through their PropertiesChanged and
Seeked signals on the service's existing D-Bus loop, never polled. Whenever what's playing changes,
the phone gets one "media" event and shows it as a media notification with play/pause, next,
previous and a seek bar; its buttons come back on /v1/media/control. The album art travels as a
small thumbnail, only when the track changes.

Phone -> laptop: the phone reports its own now-playing (from Android's media sessions, also
event-driven) on /v1/media/phone, and the laptop shows it as an MPRIS player named
org.mpris.MediaPlayer2.penger_phone. KDE's and GNOME's media widgets and the keyboard's media keys
then control the phone with no extra code. The player exists only while the phone has something
playing or paused, and goes away when the phone disconnects.

Both directions are on by default (the setting is the media-remote-off flag); the phone has its
own switch. Nothing here runs a thread or a timer.
"""
import base64
import hashlib
import json
import sys
import threading
import time

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
ROOT_IFACE = "org.mpris.MediaPlayer2"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
PHONE_NAME = MPRIS_PREFIX + "penger_phone"
OFF_FLAG = "media-remote-off"
ART_PX = 160               # thumbnail size: a few KB of JPEG
MAX_ART_FILE = 8 * 1024 * 1024
MAX_TEXT = 300
STATUSES = ("Playing", "Paused", "Stopped")
CONTROLS = ("play_pause", "play", "pause", "next", "previous", "stop", "seek")
TIMEOUT_MS = 1000


def enabled(conf):
    return not (conf / OFF_FLAG).exists()


def _text(value):
    if isinstance(value, (list, tuple)):  # xesam:artist is a list
        value = ", ".join(str(v) for v in value if v)
    return str(value or "")[:MAX_TEXT]


def app_name(bus_name):
    """org.mpris.MediaPlayer2.firefox.instance_1_63 -> Firefox."""
    rest = bus_name[len(MPRIS_PREFIX):] if bus_name.startswith(MPRIS_PREFIX) else bus_name
    return rest.split(".")[0].replace("_", " ").title()[:80]


def thumbnail(art_url):
    """A small JPEG of a local cover (file:// only, nothing is downloaded), base64, or None."""
    if not isinstance(art_url, str) or not art_url.startswith("file://"):
        return None
    try:
        from urllib.parse import unquote, urlparse
        from pathlib import Path
        path = Path(unquote(urlparse(art_url).path))
        if not path.is_file() or path.stat().st_size > MAX_ART_FILE:
            return None
        # Decoded in a short-lived child: GdkPixbuf and its loader threads would otherwise stay in the
        # service for good (about 9 MB and two threads) after the first cover.
        import subprocess
        done = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve().with_name("penger_imaging.py")),
                               "thumb", str(path), str(ART_PX)], capture_output=True, text=True, timeout=10)
        return (done.stdout.strip() or None) if done.returncode == 0 else None
    except Exception:  # not an image, unreadable, or no GdkPixbuf
        return None


# ---- laptop -> phone ----------------------------------------------------------------------
class LaptopPlayers:
    """What the laptop's players are doing, kept up to date from their signals.

    publish(event) sends to the phone. The D-Bus side feeds properties(), seeked() and gone();
    everything else is plain state, so it can be tested without a bus.
    """

    def __init__(self, conf, publish, art=thumbnail, clock=time.monotonic, connected=lambda: True):
        self._conf = conf
        self._publish = publish
        self._connected = connected  # with no phone the event would be dropped: skip building it (and its cover)
        self._art = art
        self._clock = clock
        self._lock = threading.Lock()
        self._players = {}     # unique bus name -> state dict
        self._current = None   # unique bus name of the player the phone sees
        self._last = None      # what the phone was last told, minus the position
        self._last_art = (None, None)  # (art url, base64 thumbnail): one cover cached
        self.bus = None

    # -- state, fed by the signals --
    def added(self, unique, name):
        with self._lock:
            self._players.setdefault(unique, {"name": name, "status": "Stopped", "meta": {}, "position": 0,
                                              "at": self._clock(), "caps": {}, "played": 0.0})

    def properties(self, unique, changed):
        """PropertiesChanged (or GetAll) on a player's Player interface."""
        with self._lock:
            player = self._players.get(unique)
            if player is None:
                return
            if "PlaybackStatus" in changed:
                if changed["PlaybackStatus"] == "Playing":
                    player["played"] = self._clock()
                self._advance(player)
                player["status"] = changed["PlaybackStatus"]
            if "Metadata" in changed:
                player["meta"] = dict(changed["Metadata"] or {})
                player["position"], player["at"] = 0, self._clock()
            if "Position" in changed:
                player["position"], player["at"] = int(changed["Position"]), self._clock()
            for cap in ("CanGoNext", "CanGoPrevious", "CanSeek", "CanPause", "CanPlay"):
                if cap in changed:
                    player["caps"][cap] = bool(changed[cap])
        self.send()

    def seeked(self, unique, position_us):
        with self._lock:
            player = self._players.get(unique)
            if player is None:
                return
            player["position"], player["at"] = int(position_us), self._clock()
        self.send(force=True)

    def gone(self, unique):
        with self._lock:
            self._players.pop(unique, None)
        self.send()

    def _advance(self, player):
        """Bring the position up to now before the status changes (it only moves while playing)."""
        now = self._clock()
        if player["status"] == "Playing":
            player["position"] += int((now - player["at"]) * 1_000_000)
        player["at"] = now

    def _pick(self):
        """The player playing most recently started; else the one that played last."""
        if not self._players:
            return None
        playing = [u for u, p in self._players.items() if p["status"] == "Playing"]
        pool = playing or list(self._players)
        return max(pool, key=lambda u: self._players[u]["played"])

    def snapshot(self, with_art=True):
        """The event the phone gets: {"status": "none"} when nothing is playing or paused."""
        with self._lock:
            self._current = self._pick()
            player = self._players.get(self._current)
            if player is None or (player["status"] == "Stopped" and not player["meta"]):
                return {"status": "none"}
            meta, caps = player["meta"], player["caps"]
            position = player["position"]
            if player["status"] == "Playing":
                position += int((self._clock() - player["at"]) * 1_000_000)
            length = meta.get("mpris:length") or 0
            state = {
                "status": player["status"], "app": app_name(player["name"]),
                "title": _text(meta.get("xesam:title")), "artist": _text(meta.get("xesam:artist")),
                "album": _text(meta.get("xesam:album")),
                "length": round(max(0, int(length)) / 1e6, 1),
                "position": round(max(0, position) / 1e6, 1),
                "can_next": caps.get("CanGoNext", True), "can_prev": caps.get("CanGoPrevious", True),
                "can_seek": caps.get("CanSeek", False) and length > 0,
            }
            art_url = meta.get("mpris:artUrl") or ""
        state["track"] = hashlib.sha1(f"{state['app']}|{state['title']}|{state['artist']}|{art_url}".encode()).hexdigest()[:12]
        if with_art and art_url:
            if self._last_art[0] != art_url:
                self._last_art = (art_url, self._art(art_url))
            if self._last_art[1]:
                state["art"] = self._last_art[1]
        return state

    def send(self, force=False):
        """Tell the phone, only if something it shows changed (the position moves by itself)."""
        if not enabled(self._conf) or not self._connected():
            return  # the phone asks for the state ("state") when it connects
        state = self.snapshot(with_art=False)
        key = {k: v for k, v in state.items() if k != "position"}
        with self._lock:
            if key == self._last and not force:
                return
            new_track = (self._last or {}).get("track") != state.get("track")
            self._last = key
        if new_track and state.get("status") != "none":
            state = self.snapshot(with_art=True)  # the cover goes only with a new track
        self._publish({"type": "media", "value": json.dumps(state)})

    def resend(self):
        """The phone just connected: it shows nothing until told again."""
        with self._lock:
            self._last = None

    # -- the phone's buttons --
    def control(self, msg):
        """/v1/media/control: {"action": one of CONTROLS, "position": seconds}, or {"action": "state"}."""
        action = msg.get("action")
        if action == "state":  # the phone just connected: tell it again, cover included, over the event stream
            self.resend()
            self.send()
            return {}
        if action not in CONTROLS:
            raise ValueError("bad media action")
        if not enabled(self._conf):
            return {"done": False}
        with self._lock:
            unique = self._current or self._pick()
            player = self._players.get(unique)
            trackid = (player or {}).get("meta", {}).get("mpris:trackid")
        if player is None:
            return {"done": False}
        method, args = {"play_pause": ("PlayPause", None), "play": ("Play", None), "pause": ("Pause", None),
                        "next": ("Next", None), "previous": ("Previous", None), "stop": ("Stop", None)
                        }.get(action, (None, None))
        if action == "seek":
            seconds = msg.get("position")
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds < 10 ** 6:
                raise ValueError("bad position")
            if not (isinstance(trackid, str) and trackid.startswith("/")):
                return {"done": False}
            method, args = "SetPosition", ("(ox)", (trackid, int(seconds * 1_000_000)))
        try:
            self._call(unique, method, args)
        except Exception as e:  # the player closed in the meantime
            print(f"media remote: {e}", file=sys.stderr, flush=True)
            return {"done": False}
        return {"done": True}

    def _call(self, unique, method, args):
        from gi.repository import Gio, GLib
        self.bus.call_sync(unique, MPRIS_PATH, PLAYER_IFACE, method,
                           GLib.Variant(*args) if args else None, None, Gio.DBusCallFlags.NONE, TIMEOUT_MS, None)

    # -- D-Bus glue, on the service's signal loop --
    def watch(self, bus):
        """Subscribe to every MPRIS player's signals and read the ones already running."""
        from gi.repository import Gio, GLib
        self.bus = bus
        own = bus.get_unique_name()

        def on_properties(_bus, sender, _path, _iface, _signal, params):
            iface, changed, _invalid = params.unpack()
            if iface == PLAYER_IFACE and sender != own:
                self.properties(sender, changed)

        def on_seeked(_bus, sender, _path, _iface, _signal, params):
            if sender != own:
                self.seeked(sender, params.unpack()[0])

        def on_owner(_bus, _sender, _path, _iface, _signal, params):
            name, old, new = params.unpack()
            if not name.startswith(MPRIS_PREFIX) or name == PHONE_NAME:
                return
            if old:
                self.gone(old)
            if new:
                self._read(name, new)

        bus.signal_subscribe(None, PROPS_IFACE, "PropertiesChanged", MPRIS_PATH, PLAYER_IFACE,
                             Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, on_properties)
        bus.signal_subscribe(None, PLAYER_IFACE, "Seeked", MPRIS_PATH, None, Gio.DBusSignalFlags.NONE, on_seeked)
        bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                             "/org/freedesktop/DBus", "org.mpris.MediaPlayer2",
                             Gio.DBusSignalFlags.MATCH_ARG0_NAMESPACE, on_owner)

        names = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                              None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, TIMEOUT_MS, None).unpack()[0]
        for name in names:
            if name.startswith(MPRIS_PREFIX) and name != PHONE_NAME:
                bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetNameOwner",
                         GLib.Variant("(s)", (name,)), GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE,
                         TIMEOUT_MS, None, self._owner_found, name)

    def _owner_found(self, bus, result, name):
        try:
            self._read(name, bus.call_finish(result).unpack()[0])
        except Exception:  # gone before it answered
            pass

    def _read(self, name, unique):
        """A player appeared: read its state once, without blocking the loop."""
        from gi.repository import Gio, GLib
        self.added(unique, name)

        def done(bus, result, _data):
            try:
                self.properties(unique, bus.call_finish(result).unpack()[0])
            except Exception:
                pass

        self.bus.call(unique, MPRIS_PATH, PROPS_IFACE, "GetAll", GLib.Variant("(s)", (PLAYER_IFACE,)),
                      GLib.VariantType("(a{sv})"), Gio.DBusCallFlags.NONE, TIMEOUT_MS, None, done, None)


# ---- phone -> laptop ----------------------------------------------------------------------
PHONE_XML = """<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/><method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/><method name="Previous"/><method name="Pause"/><method name="PlayPause"/>
    <method name="Stop"/><method name="Play"/>
    <method name="Seek"><arg direction="in" type="x" name="Offset"/></method>
    <method name="SetPosition">
      <arg direction="in" type="o" name="TrackId"/><arg direction="in" type="x" name="Position"/>
    </method>
    <method name="OpenUri"><arg direction="in" type="s" name="Uri"/></method>
    <signal name="Seeked"><arg type="x" name="Position"/></signal>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="Rate" type="d" access="read"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="read"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>"""

PLAYER_METHODS = {"Next": "next", "Previous": "previous", "Pause": "pause", "PlayPause": "play_pause",
                  "Stop": "stop", "Play": "play"}


def clean_phone_report(msg):
    """The phone's now-playing, checked. Returns a state dict, or None for "nothing playing"."""
    if msg.get("status") == "none":
        return None
    status = msg.get("status")
    if status not in STATUSES:
        raise ValueError("bad status")
    numbers = {}
    for key in ("length", "position"):
        value = msg.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 10 ** 6:
            raise ValueError(f"bad {key}")
        numbers[key] = float(value)
    return {"status": status, "app": str(msg.get("app", ""))[:80],
            "title": str(msg.get("title", ""))[:MAX_TEXT], "artist": str(msg.get("artist", ""))[:MAX_TEXT],
            "album": str(msg.get("album", ""))[:MAX_TEXT], **numbers,
            "can_next": bool(msg.get("can_next", True)), "can_prev": bool(msg.get("can_prev", True)),
            "can_seek": bool(msg.get("can_seek", False)) and numbers["length"] > 0,
            "track": str(msg.get("track", ""))[:40]}


class PhonePlayer:
    """The phone's now-playing as a player on this desktop's session bus.

    publish(event) sends a "media-cmd" to the phone. save_image(base64) stores a cover and returns
    its path. run_on_loop(fn) is set by attach(); reports arrive on HTTP threads and are handed to
    the loop, which owns the D-Bus objects.
    """

    def __init__(self, conf, publish, save_image, clock=time.monotonic):
        self._conf = conf
        self._publish = publish
        self._save_image = save_image
        self._clock = clock
        self._lock = threading.Lock()
        self.state = None        # clean_phone_report() output, or None
        self._at = clock()       # when state["position"] was true
        self._art = ""           # file:// path of the current cover
        self._serial = 0         # bumps with each track, for mpris:trackid
        self.bus = None
        self._owned = False
        self._context = None

    # -- reports from the phone (HTTP threads) --
    def report(self, msg):
        """/v1/media/phone: the phone's now-playing changed."""
        state = clean_phone_report(msg) if enabled(self._conf) else None
        art = self._save_image(msg.get("art")) if state and msg.get("art") else None
        with self._lock:
            old = self.state
            new_track = state is not None and (old is None or old["track"] != state["track"])
            if new_track:
                self._serial += 1
                self._art = f"file://{art}" if art else ""
            elif art:
                self._art = f"file://{art}"
            seeked = (state is not None and old is not None and not new_track
                      and abs(state["position"] - self._position_locked()) > 2)
            self.state, self._at = state, self._clock()
        self._on_loop(lambda: self._update(seeked))
        return {}

    def phone_gone(self):
        """The phone disconnected: the player would only be a stale ghost."""
        with self._lock:
            had, self.state = self.state is not None, None
        if had:
            self._on_loop(lambda: self._update(False))

    def _position_locked(self):
        if self.state is None:
            return 0.0
        position = self.state["position"]
        if self.state["status"] == "Playing":
            position += self._clock() - self._at
        return min(position, self.state["length"]) if self.state["length"] else position

    def position_us(self):
        with self._lock:
            return int(self._position_locked() * 1_000_000)

    # -- MPRIS properties --
    def metadata(self):
        from gi.repository import GLib
        with self._lock:
            s, art, serial = self.state, self._art, self._serial
        if s is None:
            return {}
        meta = {"mpris:trackid": GLib.Variant("o", f"/app/penger/phone/track/{serial}"),
                "xesam:title": GLib.Variant("s", s["title"] or s["app"] or "Phone"),
                "xesam:artist": GLib.Variant("as", [s["artist"]] if s["artist"] else []),
                "xesam:album": GLib.Variant("s", s["album"])}
        if s["length"]:
            meta["mpris:length"] = GLib.Variant("x", int(s["length"] * 1_000_000))
        if art:
            meta["mpris:artUrl"] = GLib.Variant("s", art)
        return meta

    def player_properties(self):
        from gi.repository import GLib
        with self._lock:
            s = self.state or {}
        return {"PlaybackStatus": GLib.Variant("s", s.get("status", "Stopped")),
                "Metadata": GLib.Variant("a{sv}", self.metadata()),
                "CanGoNext": GLib.Variant("b", s.get("can_next", False)),
                "CanGoPrevious": GLib.Variant("b", s.get("can_prev", False)),
                "CanPlay": GLib.Variant("b", True), "CanPause": GLib.Variant("b", True),
                "CanSeek": GLib.Variant("b", s.get("can_seek", False)),
                "CanControl": GLib.Variant("b", True)}

    def identity(self):
        with self._lock:
            app = (self.state or {}).get("app")
        return f"Phone ({app})" if app else "Phone"

    def command(self, action, position=None):
        """A desktop media control pressed: hand it to the phone."""
        cmd = {"action": action}
        if position is not None:
            cmd["position"] = round(max(0.0, position), 1)
        self._publish({"type": "media-cmd", "value": json.dumps(cmd)})

    # -- D-Bus glue, on the service's signal loop --
    def attach(self, bus, context):
        from gi.repository import Gio
        self.bus, self._context = bus, context
        node = Gio.DBusNodeInfo.new_for_xml(PHONE_XML)
        for iface in node.interfaces:
            bus.register_object(MPRIS_PATH, iface, self._method_call, self._get_property, None)

    def _on_loop(self, fn):
        if self._context is None:
            return
        from gi.repository import GLib
        source = GLib.idle_source_new()
        source.set_callback(lambda *_: fn() or False)
        source.attach(self._context)

    def _update(self, seeked):
        """On the loop: own the name while there's something to show, and tell listeners what changed."""
        from gi.repository import Gio, GLib
        with self._lock:
            active = self.state is not None
        if active and not self._owned:
            self._owned = True
            self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (PHONE_NAME, 4)), GLib.VariantType("(u)"),  # 4 = DO_NOT_QUEUE
                          Gio.DBusCallFlags.NONE, TIMEOUT_MS, None, None, None)
            return  # media widgets read every property when the name appears
        if not active and self._owned:
            self._owned = False
            self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReleaseName",
                          GLib.Variant("(s)", (PHONE_NAME,)), GLib.VariantType("(u)"),
                          Gio.DBusCallFlags.NONE, TIMEOUT_MS, None, None, None)
            return
        if not active:
            return
        self.bus.emit_signal(None, MPRIS_PATH, PROPS_IFACE, "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (PLAYER_IFACE, self.player_properties(), [])))
        self.bus.emit_signal(None, MPRIS_PATH, PROPS_IFACE, "PropertiesChanged",
                             GLib.Variant("(sa{sv}as)", (ROOT_IFACE, {"Identity": GLib.Variant("s", self.identity())},
                                                         [])))
        if seeked:
            self.bus.emit_signal(None, MPRIS_PATH, PLAYER_IFACE, "Seeked", GLib.Variant("(x)", (self.position_us(),)))

    def _method_call(self, _conn, _sender, _path, iface, method, params, invocation):
        if iface == PLAYER_IFACE and method in PLAYER_METHODS:
            self.command(PLAYER_METHODS[method])
        elif method == "Seek":
            self.command("seek", (self.position_us() + params.unpack()[0]) / 1e6)
        elif method == "SetPosition":
            self.command("seek", params.unpack()[1] / 1e6)
        invocation.return_value(None)

    def _get_property(self, _conn, _sender, _path, iface, prop):
        from gi.repository import GLib
        if iface == ROOT_IFACE:
            return {"CanQuit": GLib.Variant("b", False), "CanRaise": GLib.Variant("b", False),
                    "HasTrackList": GLib.Variant("b", False), "Identity": GLib.Variant("s", self.identity()),
                    "DesktopEntry": GLib.Variant("s", "penger"),
                    "SupportedUriSchemes": GLib.Variant("as", []),
                    "SupportedMimeTypes": GLib.Variant("as", [])}.get(prop)
        if prop == "Position":
            return GLib.Variant("x", self.position_us())
        if prop in ("Rate", "MinimumRate", "MaximumRate", "Volume"):
            return GLib.Variant("d", 1.0)
        return self.player_properties().get(prop)


class MediaRemote:
    """Both halves, as the service wires them: one loop hook and two phone endpoints."""

    def __init__(self, conf, publish, save_image, connected=lambda: True):
        to_phone = lambda event: publish(event, queue_offline=False)  # stale by the time a phone reconnects
        self.laptop = LaptopPlayers(conf, to_phone, connected=connected)
        self.phone = PhonePlayer(conf, to_phone, save_image)

    def loop_hook(self, context):
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.phone.attach(bus, context)
        self.laptop.watch(bus)

    def posts(self):
        return {"/v1/media/control": self.laptop.control, "/v1/media/phone": self.phone.report}

    def phone_disconnected(self):
        self.phone.phone_gone()
        self.laptop.resend()
