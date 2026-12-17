"""KDE Plasma Desktop Environment backend."""
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional

from . import rich_clipboard
from .base import DesktopCapabilities, DesktopEnvironment
from .detect import detect_session_type

KLIPPER_SERVICE = "org.kde.klipper"
KLIPPER_PATH = "/klipper"
KLIPPER_IFACE = "org.kde.klipper.klipper"

SCREENSAVER_SERVICE = "org.freedesktop.ScreenSaver"
SCREENSAVER_PATH = "/org/freedesktop/ScreenSaver"
SCREENSAVER_IFACE = "org.freedesktop.ScreenSaver"

NOTIFICATIONS = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"
# The panel's "Do not disturb" is kept here as [DoNotDisturb] Until=<time>, not in the Inhibited property.
PLASMA_NOTIFY_RC = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "plasmanotifyrc"


def plasma_dnd_until(text: str) -> Optional[float]:
    """When the panel's Do Not Disturb ends, read from plasmanotifyrc's text, as a Unix time (or None).

    KConfig writes the date either as ISO 8601 or as "year,month,day,hour,minute,second".
    """
    import datetime
    group = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[DoNotDisturb]" and line.startswith("Until="):
            raw = line[len("Until="):].strip()
            try:
                if "," in raw:
                    when = datetime.datetime(*[int(float(x)) for x in raw.split(",")[:6]])
                else:
                    when = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return when.timestamp()
            except (ValueError, TypeError, OverflowError):
                return None
    return None


def _session_bus_call(dest: str, path: str, iface: str, method: str, args=None, reply=None, timeout=2000):
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    params = GLib.Variant(args[0], args[1]) if args else None
    return bus.call_sync(
        dest, path, iface, method, params,
        GLib.VariantType(reply) if reply else None,
        Gio.DBusCallFlags.NONE, timeout, None
    )


class KdeDesktop(DesktopEnvironment):
    """KDE Plasma implementation using KScreenLocker, Klipper, and Dolphin service menus."""

    def __init__(self):
        self._session_type = detect_session_type()

    def name(self) -> str:
        return "KDE Plasma"

    def session_type(self) -> str:
        return self._session_type

    def capabilities(self) -> DesktopCapabilities:
        klipper_available = False
        screensaver_available = False
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            names = bus.call_sync(
                "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames",
                None, None, Gio.DBusCallFlags.NONE, 500, None
            ).unpack()[0]
            klipper_available = KLIPPER_SERVICE in names
            screensaver_available = SCREENSAVER_SERVICE in names
        except Exception:
            pass

        idle_supported = self.idle_seconds() is not None
        has_dolphin = shutil.which("dolphin") is not None

        if self._session_type == "wayland":
            idle_notes = ("Via the compositor's ext-idle-notify-v1 Wayland protocol" if idle_supported
                          else "Unavailable: the compositor offers no ext-idle-notify-v1")
        else:
            idle_notes = ("Via org.freedesktop.ScreenSaver or xprintidle" if idle_supported
                          else "Unavailable (xprintidle or ScreenSaver idle tracking not active)")

        return DesktopCapabilities(
            desktop_name="KDE Plasma",
            session_type=self._session_type,
            supports_screen_lock=screensaver_available or True,
            supports_screen_unlock=True,
            supports_idle_detection=idle_supported,
            supports_clipboard_read=klipper_available or True,
            supports_clipboard_write=klipper_available or True,
            supports_clipboard_watch=klipper_available or True,
            supports_file_manager_integration=has_dolphin or True,
            file_manager_name="Dolphin",
            lock_notes="Uses org.freedesktop.ScreenSaver with loginctl fallback",
            unlock_notes="Uses loginctl unlock-session (KScreenLocker responds to logind Unlock signal)",
            idle_notes=idle_notes,
            clipboard_notes="Native D-Bus support via org.kde.klipper",
            file_manager_notes="KIO ServiceMenu in Dolphin context menu",
        )

    # ---- Session Management ----

    def is_screen_locked(self) -> bool:
        try:
            return _session_bus_call(
                SCREENSAVER_SERVICE, SCREENSAVER_PATH,
                SCREENSAVER_IFACE, "GetActive", reply="(b)"
            ).unpack()[0]
        except Exception:
            # Fallback to alternate path /ScreenSaver
            try:
                return _session_bus_call(
                    SCREENSAVER_SERVICE, "/ScreenSaver",
                    SCREENSAVER_IFACE, "GetActive", reply="(b)"
                ).unpack()[0]
            except Exception:
                # When unsure, behave as if locked: do nothing
                return True

    def lock_screen(self) -> bool:
        try:
            _session_bus_call(
                SCREENSAVER_SERVICE, SCREENSAVER_PATH,
                SCREENSAVER_IFACE, "Lock"
            )
            return True
        except Exception:
            try:
                _session_bus_call(
                    SCREENSAVER_SERVICE, "/ScreenSaver",
                    SCREENSAVER_IFACE, "Lock"
                )
                return True
            except Exception:
                try:
                    res = subprocess.run(["loginctl", "lock-session"], check=False)
                    return res.returncode == 0
                except Exception:
                    return False

    def unlock_session(self) -> bool:
        user_session = subprocess.run(
            ["loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value"],
            capture_output=True, text=True
        ).stdout.strip() or os.environ.get("XDG_SESSION_ID", "")
        if user_session:
            res = subprocess.run(["loginctl", "unlock-session", user_session], check=False)
            return res.returncode == 0
        return False

    def idle_seconds(self) -> Optional[float]:
        # Try org.freedesktop.ScreenSaver GetSessionIdleTime
        for path in (SCREENSAVER_PATH, "/ScreenSaver"):
            try:
                val = _session_bus_call(
                    SCREENSAVER_SERVICE, path,
                    SCREENSAVER_IFACE, "GetSessionIdleTime", reply="(u)"
                ).unpack()[0]
                # If milliseconds (standard freedesktop), convert to seconds.
                # If seconds, values will be relatively small. Values > 1000 are milliseconds.
                return float(val) / 1000.0 if val > 1000 else float(val)
            except Exception:
                pass

        # KWin refuses GetSessionIdleTime on Wayland ("not supported on this platform"); there the
        # compositor tells idle time only through the ext-idle-notify-v1 Wayland protocol.
        if self._session_type == "wayland":
            from . import wayland_idle
            return wayland_idle.idle_seconds()

        # Try xprintidle on X11 (never on Wayland: DISPLAY is Xwayland there, which only sees X11 apps' input)
        if self._session_type == "x11":
            if shutil.which("xprintidle"):
                try:
                    out = subprocess.run(["xprintidle"], capture_output=True, text=True, timeout=2)
                    if out.returncode == 0 and out.stdout.strip().isdigit():
                        return float(out.stdout.strip()) / 1000.0
                except Exception:
                    pass

        return None

    # ---- Clipboard Synchronization ----

    def get_clipboard_text(self) -> Optional[str]:
        try:
            res = _session_bus_call(
                KLIPPER_SERVICE, KLIPPER_PATH,
                KLIPPER_IFACE, "getClipboardContents", reply="(s)"
            ).unpack()[0]
            return res if res else None
        except Exception:
            pass

        # Command-line tool fallbacks
        if shutil.which("wl-paste") and self._session_type == "wayland":
            try:
                out = subprocess.run(["wl-paste", "-n"], capture_output=True, text=True, timeout=2)
                if out.returncode == 0:
                    return out.stdout
            except Exception:
                pass
        elif shutil.which("xclip") and (self._session_type == "x11" or os.environ.get("DISPLAY")):
            try:
                out = subprocess.run(["xclip", "-o", "-selection", "clipboard"], capture_output=True, text=True, timeout=2)
                if out.returncode == 0:
                    return out.stdout
            except Exception:
                pass

        return None

    def set_clipboard_text(self, text: str) -> bool:
        try:
            _session_bus_call(
                KLIPPER_SERVICE, KLIPPER_PATH,
                KLIPPER_IFACE, "setClipboardContents",
                args=("(s)", (text,)), timeout=3000
            )
            return True
        except Exception:
            pass

        # Tool fallbacks
        if shutil.which("wl-copy") and self._session_type == "wayland":
            try:
                res = subprocess.run(["wl-copy"], input=text, text=True, timeout=3, check=False)
                return res.returncode == 0
            except Exception:
                pass
        elif shutil.which("xclip") and (self._session_type == "x11" or os.environ.get("DISPLAY")):
            try:
                res = subprocess.run(["xclip", "-i", "-selection", "clipboard"], input=text, text=True, timeout=3, check=False)
                return res.returncode == 0
            except Exception:
                pass

        return False

    def get_clipboard_image(self, max_bytes: int) -> Optional[bytes]:
        return rich_clipboard.read_png(self._session_type, max_bytes)

    def set_clipboard_image(self, png: bytes) -> bool:
        return rich_clipboard.set_png(self._session_type, png)

    def set_clipboard_secret(self, text: str):
        # Klipper's D-Bus API can't add the password-manager hint, so on Wayland own the clipboard directly
        put = rich_clipboard.set_secret(self._session_type)
        clear = put(text) if put else None
        return clear or super().set_clipboard_secret(text)

    def watch_clipboard(
        self,
        on_change: Callable[[str], None],
        is_enabled: Callable[[], bool],
        max_body: int = 1024 * 1024,
        on_image: Optional[Callable[[bytes], None]] = None,
        max_image: int = 10 << 20,
    ) -> Any:
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except ImportError:
            return None

        desktop = self

        def run():
            context = GLib.MainContext()
            context.push_thread_default()
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)

            def check_clipboard():
                if not is_enabled():
                    return False
                if on_image is not None:
                    # Klipper describes an image as text ("▨ 1920x1080"): look at what is really there
                    types = rich_clipboard.types(desktop._session_type) or []
                    if rich_clipboard.SECRET_HINT in types:
                        return False
                    if "image/png" in types and not any(t in rich_clipboard.TEXT_TYPES for t in types):
                        png = desktop.get_clipboard_image(max_image)
                        if png:
                            on_image(png)
                        return False
                text = desktop.get_clipboard_text()
                if not text or len(text.encode()) > max_body - 1024:
                    return False
                on_change(text)
                return False

            def on_klipper_signal(*_):
                timer = GLib.timeout_source_new(150)
                timer.set_callback(check_clipboard)
                timer.attach(context)

            bus.signal_subscribe(
                KLIPPER_SERVICE, KLIPPER_IFACE, "clipboardHistoryUpdated", KLIPPER_PATH,
                None, Gio.DBSignalFlags.NONE if hasattr(Gio, "DBSignalFlags") else Gio.DBusSignalFlags.NONE,
                on_klipper_signal
            )
            GLib.MainLoop(context).run()

        thread = threading.Thread(target=run, daemon=True, name="kde-clipboard-watch")
        thread.start()
        return thread

    # ---- Do Not Disturb ----
    # Two things count: an Inhibit() held on the notification server (its Inhibited property, which
    # is how Penger switches it), and the panel's own "Do not disturb", which is a timer in plasmanotifyrc.

    _dnd_cookie = None

    def _panel_dnd(self) -> bool:
        import time
        try:
            until = plasma_dnd_until(PLASMA_NOTIFY_RC.read_text())
        except OSError:
            return False
        return until is not None and until > time.time()

    def get_dnd(self) -> Optional[bool]:
        try:
            inhibited = _session_bus_call(
                NOTIFICATIONS, NOTIFICATIONS_PATH, "org.freedesktop.DBus.Properties", "Get",
                args=("(ss)", (NOTIFICATIONS, "Inhibited")), reply="(v)").unpack()[0]
        except Exception:
            return None  # a notification server without inhibition
        return bool(inhibited) or self._panel_dnd()

    def set_dnd(self, on: bool) -> bool:
        """Holds or releases an inhibition. Plasma drops it by itself if this process goes away."""
        try:
            if on and self._dnd_cookie is None:
                # Plasma ties the inhibition to our bus connection, and GIO closes the shared
                # connection once nobody references it: hold on to it while we hold the cookie.
                import gi
                gi.require_version("Gio", "2.0")
                from gi.repository import Gio
                self._dnd_bus = Gio.bus_get_sync(Gio.BusType.SESSION)
                self._dnd_cookie = _session_bus_call(
                    NOTIFICATIONS, NOTIFICATIONS_PATH, NOTIFICATIONS, "Inhibit",
                    args=("(ssa{sv})", ("penger", "Your phone is in Do Not Disturb", {})), reply="(u)").unpack()[0]
            elif not on and self._dnd_cookie is not None:
                cookie, self._dnd_cookie = self._dnd_cookie, None
                _session_bus_call(NOTIFICATIONS, NOTIFICATIONS_PATH, NOTIFICATIONS, "UnInhibit", args=("(u)", (cookie,)))
            else:
                return False
            return True
        except Exception:
            return False

    def watch_dnd(self, on_change: Callable[[bool], None]) -> Any:
        """The Inhibited property's change signal, a file monitor on plasmanotifyrc, and one timer for
        the moment the panel's Do Not Disturb runs out. Nothing is polled."""
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except ImportError:
            return None
        import time
        state = {"timer": None}
        context = GLib.MainContext.get_thread_default()  # the caller's loop: GLib.timeout_add would use the default one

        def report(*_):
            if state["timer"]:
                state["timer"].destroy()
                state["timer"] = None
            try:
                until = plasma_dnd_until(PLASMA_NOTIFY_RC.read_text())
            except OSError:
                until = None
            if until is not None and until > time.time():  # wake once, when it runs out
                state["timer"] = GLib.timeout_source_new_seconds(int(min(until - time.time(), 86400)) + 1)
                state["timer"].set_callback(report)
                state["timer"].attach(context)
            on = self.get_dnd()
            if on is not None:
                on_change(on)
            return False

        def properties_changed(_bus, _sender, _path, _iface, _signal, params):
            _name, changed, _invalidated = params.unpack()
            if "Inhibited" in changed:
                report()

        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.signal_subscribe(NOTIFICATIONS, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             NOTIFICATIONS_PATH, NOTIFICATIONS, Gio.DBusSignalFlags.NONE, properties_changed)
        monitor = Gio.File.new_for_path(str(PLASMA_NOTIFY_RC)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        monitor.connect("changed", lambda *_: report())
        report()  # arm the expiry timer if the panel's Do Not Disturb is on right now
        self._dnd_watch = (bus, monitor)  # keep both alive: a dropped connection loses its subscriptions
        return monitor

    # ---- File Manager Integration ----

    def install_file_manager_integration(self, repo_dir: Path, data_dir: Path) -> List[str]:
        installed = []
        kio_dir = data_dir / "kio" / "servicemenus"
        kio_dir.mkdir(parents=True, exist_ok=True)
        desktop_file = kio_dir / "penger-send-to-phone.desktop"

        content = (
            "[Desktop Entry]\n"
            "Type=Service\n"
            "X-KDE-ServiceTypes=KonqPopupMenu/Plugin\n"
            "MimeType=all/allfiles;\n"
            "Actions=sendToPhone;\n"
            "X-KDE-Priority=TopLevel\n\n"
            "[Desktop Action sendToPhone]\n"
            "Name=Send to Phone\n"
            "Icon=phone-symbolic\n"
            "Exec=penger send-file %F\n"
        )
        desktop_file.write_text(content)
        installed.append(str(desktop_file))

        # Also support older KDE / kservices5 directory if it exists
        legacy_dir = data_dir / "kservices5" / "ServiceMenus"
        if legacy_dir.parent.exists():
            legacy_dir.mkdir(parents=True, exist_ok=True)
            legacy_file = legacy_dir / "penger-send-to-phone.desktop"
            legacy_file.write_text(content)
            installed.append(str(legacy_file))

        return installed

    def uninstall_file_manager_integration(self, data_dir: Path) -> List[str]:
        removed = []
        for p in [
            data_dir / "kio" / "servicemenus" / "penger-send-to-phone.desktop",
            data_dir / "kservices5" / "ServiceMenus" / "penger-send-to-phone.desktop",
        ]:
            if p.exists() or p.is_symlink():
                p.unlink(missing_ok=True)
                removed.append(str(p))
        return removed
