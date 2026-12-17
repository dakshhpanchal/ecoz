"""Data saver: while the laptop is on the phone's hotspot, keep background downloads from eating the phone's data.

When the laptop joins the phone's hotspot (the connection penger_hotspot learned or the user picked),
this marks that connection metered, which most of the desktop already respects (GNOME Software,
KDE Discover, Flatpak's own updates), and pauses the background hogs it can without root:

- GNOME Software's automatic update downloads (its `download-updates` setting),
- systemd user timers known to download a lot (Flatpak updates, plus any listed in
  ~/.config/penger/datasaver-timers, one unit name per line),
- Syncthing, through its local REST API, if it runs on this laptop.

Everything paused is written down first and restored when the laptop leaves the hotspot, also after
a crash or restart of the service. It also counts the data used on the hotspot this session, read
from the kernel's interface counters only when the app or tray asks.

Driven by penger_network: no thread or timer of its own.
"""
import json
import re
import subprocess
import time
from pathlib import Path

OFF_FLAG = "datasaver-off"           # file present = data saver off (on by default)
STATE_FILE = "datasaver-state.json"  # what is paused right now, so it can be restored after a crash
TIMERS_FILE = "datasaver-timers"     # extra systemd user timers to pause, one per line
DEFAULT_TIMERS = ("flatpak-update.timer", "flatpak-automatic-update.timer", "flatpak-user-update.timer")
UNIT = re.compile(r"[\w@.\-]+\.timer")
SYNCTHING_CONFIGS = (Path.home() / ".local/state/syncthing/config.xml", Path.home() / ".config/syncthing/config.xml")
LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "0.0.0.0", "[::]")
METERED_YES, METERED_UNKNOWN = 1, 0


def interface_bytes(iface, root=Path("/sys/class/net")):
    """Bytes received plus sent on iface since it came up, or None."""
    try:
        stats = root / iface / "statistics"
        return int((stats / "rx_bytes").read_text()) + int((stats / "tx_bytes").read_text())
    except (OSError, ValueError):
        return None


def _run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None


class GnomeSoftware:
    """GNOME Software's "download updates automatically" switch. Through GSettings: no process."""
    name = "GNOME Software updates"

    def _settings(self):
        from gi.repository import Gio
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup("org.gnome.software", True) if source else None
        if schema is None or not schema.has_key("download-updates"):
            return None
        return Gio.Settings.new("org.gnome.software")

    def pause(self):
        settings = self._settings()
        if settings is None or not settings.get_boolean("download-updates"):
            return None
        settings.set_boolean("download-updates", False)
        settings.sync()
        return True

    def resume(self, _record):
        settings = self._settings()
        if settings is not None:
            settings.set_boolean("download-updates", True)
            settings.sync()


class UserTimers:
    """systemd user timers that download a lot. Only units on the allow-list, and only those running."""
    name = "background timers"

    def __init__(self, conf):
        self.conf = conf

    def candidates(self):
        names = list(DEFAULT_TIMERS)
        try:
            names += [line.strip() for line in (self.conf / TIMERS_FILE).read_text().splitlines()]
        except OSError:
            pass
        return [n for n in dict.fromkeys(names) if UNIT.fullmatch(n)]

    def pause(self):
        units = self.candidates()
        result = _run("systemctl", "--user", "is-active", *units)
        if result is None:
            return None
        running = [u for u, state in zip(units, result.stdout.split()) if state == "active"]
        if not running:
            return None
        _run("systemctl", "--user", "stop", *running)
        return running

    def resume(self, running):
        units = [u for u in running if UNIT.fullmatch(u)]
        if units:
            _run("systemctl", "--user", "start", *units)


class Syncthing:
    """Pauses each connected Syncthing device that isn't paused already, through the local REST API."""
    name = "Syncthing"

    def _api(self):
        """(host, port, https, api key) from Syncthing's own config, or None."""
        import xml.etree.ElementTree as ET
        for path in SYNCTHING_CONFIGS:
            try:
                gui = ET.parse(path).getroot().find("gui")
            except (OSError, ET.ParseError):
                continue
            if gui is None or gui.findtext("apikey") is None:
                continue
            host, _, port = (gui.findtext("address") or "127.0.0.1:8384").rpartition(":")
            if host not in LOOPBACK or not port.isdigit():
                return None  # only ever talk to a Syncthing on this laptop
            return "127.0.0.1", int(port), gui.get("tls") == "true", gui.findtext("apikey")
        return None

    def _request(self, method, path):
        import http.client
        import ssl
        api = self._api()
        if api is None:
            return None
        host, port, tls, key = api
        conn = (http.client.HTTPSConnection(host, port, timeout=3, context=ssl._create_unverified_context())
                if tls else http.client.HTTPConnection(host, port, timeout=3))
        try:
            conn.request(method, path, headers={"X-API-Key": key})
            resp = conn.getresponse()
            body = resp.read()
            return json.loads(body or b"{}") if resp.status == 200 else None
        except (OSError, ValueError, http.client.HTTPException):
            return None  # not running
        finally:
            conn.close()

    def pause(self):
        reply = self._request("GET", "/rest/system/connections")
        if not reply:
            return None
        devices = [d for d, c in reply.get("connections", {}).items() if not c.get("paused")]
        for device in devices:
            self._request("POST", f"/rest/system/pause?device={device}")
        return devices or None

    def resume(self, devices):
        for device in devices:
            if re.fullmatch(r"[A-Z0-9-]{20,80}", device):
                self._request("POST", f"/rest/system/resume?device={device}")


class DataSaver:
    FILES = (OFF_FLAG,)

    def __init__(self, conf, nm, log=print, hogs=None, net_root=Path("/sys/class/net")):
        self.conf = conf
        self.nm = nm
        self.log = log
        self.hogs = hogs if hogs is not None else [GnomeSoftware(), UserTimers(conf), Syncthing()]
        self.net_root = net_root
        self.session = None       # {"uuid", "name", "iface", "baseline", "since"} while on the phone's hotspot
        self.paused = self._load()
        self._acted = bool(self.paused)   # left paused by a previous run: don't pause on top of it

    def _load(self):
        try:
            return json.loads((self.conf / STATE_FILE).read_text())
        except (OSError, ValueError):
            return {}

    def _save(self):
        if self.paused:
            self.conf.mkdir(parents=True, exist_ok=True)
            (self.conf / STATE_FILE).write_text(json.dumps(self.paused))
        else:
            (self.conf / STATE_FILE).unlink(missing_ok=True)

    def enabled(self):
        return not (self.conf / OFF_FLAG).exists()

    def update(self, net):
        primary = net.get("primary")
        tethered = bool(primary and net.get("hotspot_uuid") and primary["uuid"] == net["hotspot_uuid"])
        if tethered and self.session is None:
            self._begin(primary)
        elif not tethered and self.session is not None:
            self.log(f"data saver: left {self.session['name']} after {self._used() or 0} bytes")
            self.session = None
        saving = tethered and self.enabled()
        if self.paused and not saving:
            self._restore()
        elif saving and not self._acted:
            self._pause()   # once per stay: not again on every network signal if nothing needed pausing
        self._acted = saving

    def _begin(self, primary):
        iface = self.nm.iface_of(primary["devices"][0]) if primary.get("devices") else None
        self.session = {"uuid": primary["uuid"], "name": primary["id"], "iface": iface,
                        "baseline": interface_bytes(iface, self.net_root) if iface else None, "since": time.time()}
        self.log(f"data saver: on {primary['id']}")
        if self.enabled():
            self._mark_metered(primary["uuid"], iface)

    def _mark_metered(self, uuid, iface):
        """The phone's hotspot is always metered: say so in its saved profile, once (unless the user chose "no")."""
        try:
            metered = self.nm.connection_settings(self.nm.connection_path(uuid)).get("connection", {}).get(
                "metered", METERED_UNKNOWN)
        except Exception:
            return
        if metered != METERED_UNKNOWN:
            return
        _run("nmcli", "connection", "modify", uuid, "connection.metered", "yes")
        if iface:
            _run("nmcli", "device", "reapply", iface)  # take effect now, without reconnecting
        self.log("data saver: marked the phone's hotspot as metered")

    def _pause(self):
        for hog in self.hogs:
            try:
                record = hog.pause()
            except Exception as e:
                self.log(f"data saver: couldn't pause {hog.name}: {e}")
                continue
            if record:
                self.paused[hog.name] = record
                self._save()  # before the next one: a crash must not forget anything already paused
        if self.paused:
            self.log(f"data saver: paused {', '.join(self.paused)}")

    def _restore(self):
        for hog in self.hogs:
            if hog.name in self.paused:
                try:
                    hog.resume(self.paused[hog.name])
                except Exception as e:
                    self.log(f"data saver: couldn't resume {hog.name}: {e}")
        self.log(f"data saver: resumed {', '.join(self.paused)}")
        self.paused = {}
        self._save()

    def _used(self):
        s = self.session
        if not s or s["baseline"] is None:
            return None
        now = interface_bytes(s["iface"], self.net_root)
        if now is None:
            return None
        if now < s["baseline"]:   # the interface was re-created: count from zero again
            s["baseline"] = 0
        return now - s["baseline"]

    def snapshot(self):
        return {"tethered": self.session is not None, "datasaver": self.enabled(),
                "datasaver_paused": sorted(self.paused)}

    def live(self):
        if self.session is None:
            return {}
        return {"tethered_to": self.session["name"], "data_used": self._used(), "tethered_since": self.session["since"]}
