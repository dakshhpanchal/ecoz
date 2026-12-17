"""GNOME Desktop Environment backend."""
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional

from .base import DesktopCapabilities, DesktopEnvironment
from .detect import detect_session_type

GSCONNECT_CLIPBOARD = "org.gnome.Shell.Extensions.GSConnect.Clipboard"
GSCONNECT_CLIPBOARD_PATH = "/org/gnome/Shell/Extensions/GSConnect/Clipboard"
SENSITIVE_MIMETYPES = ("x-kde-passwordManagerHint",)
NOTIFICATIONS_SCHEMA = "org.gnome.desktop.notifications"  # show-banners false is GNOME's Do Not Disturb


def _notification_settings():
    """GNOME's notification settings, or None where the schema isn't installed (Gio would abort)."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(NOTIFICATIONS_SCHEMA, True) is None:
        return None
    return Gio.Settings.new(NOTIFICATIONS_SCHEMA)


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


class GnomeDesktop(DesktopEnvironment):
    """GNOME implementation using Mutter, GSConnect, and GNOME ScreenSaver."""

    def __init__(self):
        self._session_type = detect_session_type()

    def name(self) -> str:
        return "GNOME"

    def session_type(self) -> str:
        return self._session_type

    def capabilities(self) -> DesktopCapabilities:
        gsconnect_available = False
        mutter_available = False
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            names = bus.call_sync(
                "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames",
                None, None, Gio.DBusCallFlags.NONE, 500, None
            ).unpack()[0]
            gsconnect_available = GSCONNECT_CLIPBOARD in names
            mutter_available = "org.gnome.Mutter.IdleMonitor" in names
        except Exception:
            pass

        return DesktopCapabilities(
            desktop_name="GNOME",
            session_type=self._session_type,
            supports_screen_lock=True,
            supports_screen_unlock=True,
            supports_idle_detection=mutter_available or True,
            supports_clipboard_read=gsconnect_available,
            supports_clipboard_write=gsconnect_available,
            supports_clipboard_watch=gsconnect_available,
            supports_file_manager_integration=True,
            file_manager_name="Nautilus (GNOME Files)",
            lock_notes="Uses org.gnome.ScreenSaver with loginctl fallback",
            unlock_notes="Uses loginctl unlock-session for active graphical session",
            idle_notes="Uses org.gnome.Mutter.IdleMonitor",
            clipboard_notes="Requires GSConnect GNOME Shell extension clipboard bridge"
            if not gsconnect_available
            else "Active via GSConnect clipboard bridge",
            file_manager_notes="Scripts menu in GNOME Files (Nautilus)",
        )

    def is_screen_locked(self) -> bool:
        try:
            return _session_bus_call(
                "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                "org.gnome.ScreenSaver", "GetActive", reply="(b)"
            ).unpack()[0]
        except Exception:
            # Fallback to freedesktop screensaver
            try:
                return _session_bus_call(
                    "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                    "org.freedesktop.ScreenSaver", "GetActive", reply="(b)"
                ).unpack()[0]
            except Exception:
                return True  # When unsure, behave as if locked: do nothing

    def lock_screen(self) -> bool:
        try:
            _session_bus_call(
                "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver",
                "org.gnome.ScreenSaver", "Lock"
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
        try:
            ms = _session_bus_call(
                "org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                "org.gnome.Mutter.IdleMonitor", "GetIdletime", reply="(t)"
            ).unpack()[0]
            return ms / 1000.0
        except Exception:
            return None

    def get_clipboard_text(self) -> Optional[str]:
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            proxy = Gio.DBusProxy.new_sync(
                bus, 0, None, GSCONNECT_CLIPBOARD, GSCONNECT_CLIPBOARD_PATH,
                GSCONNECT_CLIPBOARD, None
            )
            return proxy.GetText("(s)")
        except Exception:
            return None

    def set_clipboard_text(self, text: str) -> bool:
        try:
            res = subprocess.run(
                ["gdbus", "call", "--session", "--dest", GSCONNECT_CLIPBOARD,
                 "--object-path", GSCONNECT_CLIPBOARD_PATH,
                 "--method", f"{GSCONNECT_CLIPBOARD}.SetText", text],
                check=False, capture_output=True, timeout=5
            )
            return res.returncode == 0
        except Exception:
            return False

    def get_clipboard_image(self, max_bytes: int) -> Optional[bytes]:
        try:
            data = bytes(_session_bus_call(GSCONNECT_CLIPBOARD, GSCONNECT_CLIPBOARD_PATH, GSCONNECT_CLIPBOARD,
                                           "GetValue", args=("(s)", ("image/png",)), reply="(ay)",
                                           timeout=3000).unpack()[0])
        except Exception:
            return None
        return data if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) <= max_bytes else None

    def set_clipboard_image(self, png: bytes) -> bool:
        try:
            _session_bus_call(GSCONNECT_CLIPBOARD, GSCONNECT_CLIPBOARD_PATH, GSCONNECT_CLIPBOARD,
                              "SetValue", args=("(ays)", (png, "image/png")), timeout=5000)
            return True
        except Exception:
            return False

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

        def call(bus, method, reply):
            return bus.call_sync(
                GSCONNECT_CLIPBOARD, GSCONNECT_CLIPBOARD_PATH, GSCONNECT_CLIPBOARD, method,
                None, GLib.VariantType(reply), Gio.DBusCallFlags.NONE, 3000, None
            ).unpack()[0]

        def changed(bus):
            try:
                if not is_enabled():
                    return False
                mimes = call(bus, "GetMimetypes", "(as)")
                if any(m in SENSITIVE_MIMETYPES for m in mimes):
                    return False
                if on_image is not None and "image/png" in mimes and not any(m.startswith("text/") for m in mimes):
                    png = self.get_clipboard_image(max_image)
                    if png:
                        on_image(png)
                    return False
                text = call(bus, "GetText", "(s)")
            except Exception:
                return False
            if not text or len(text.encode()) > max_body - 1024:
                return False
            on_change(text)
            return False

        def run():
            context = GLib.MainContext()
            context.push_thread_default()
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)

            def on_signal(*_):
                timer = GLib.timeout_source_new(150)
                timer.set_callback(changed, bus)
                timer.attach(context)

            bus.signal_subscribe(
                GSCONNECT_CLIPBOARD, GSCONNECT_CLIPBOARD, "OwnerChange", GSCONNECT_CLIPBOARD_PATH,
                None, Gio.DBusSignalFlags.NONE, on_signal
            )
            GLib.MainLoop(context).run()

        thread = threading.Thread(target=run, daemon=True, name="gnome-clipboard-watch")
        thread.start()
        return thread

    def get_dnd(self) -> Optional[bool]:
        try:
            settings = _notification_settings()
            return None if settings is None else not settings.get_boolean("show-banners")
        except Exception:
            return None

    def set_dnd(self, on: bool) -> bool:
        try:
            settings = _notification_settings()
            if settings is None:
                return False
            settings.set_boolean("show-banners", not on)
            settings.sync()
            return True
        except Exception:
            return False

    def watch_dnd(self, on_change: Callable[[bool], None]) -> Any:
        """GSettings "changed" signal: dconf tells us, nothing is polled."""
        try:
            settings = _notification_settings()
        except Exception:
            return None
        if settings is None:
            return None
        settings.connect("changed::show-banners", lambda s, key: on_change(not s.get_boolean(key)))
        settings.get_boolean("show-banners")  # GSettings only reports changes to keys it has read
        self._dnd_watch = settings  # keep it alive, or the signal goes with it
        return settings

    def install_file_manager_integration(self, repo_dir: Path, data_dir: Path) -> List[str]:
        scripts_dir = data_dir / "nautilus" / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        target = scripts_dir / "Send to Phone"
        source = repo_dir / "integrations" / "nautilus" / "Send to Phone"
        if source.exists():
            target.unlink(missing_ok=True)
            target.symlink_to(source)
            return [str(target)]
        return []

    def uninstall_file_manager_integration(self, data_dir: Path) -> List[str]:
        target = data_dir / "nautilus" / "scripts" / "Send to Phone"
        if target.exists() or target.is_symlink():
            target.unlink(missing_ok=True)
            return [str(target)]
        return []
