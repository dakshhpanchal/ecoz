"""Generic / Fallback Desktop Environment backend."""
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, List, Optional

from . import rich_clipboard
from .base import DesktopCapabilities, DesktopEnvironment
from .detect import detect_session_type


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


class GenericDesktop(DesktopEnvironment):
    """Fallback implementation using FreeDesktop and systemd-logind standards."""

    def __init__(self, detected_name: str = "Generic"):
        self._desktop_name = detected_name
        self._session_type = detect_session_type()

    def name(self) -> str:
        return self._desktop_name

    def session_type(self) -> str:
        return self._session_type

    def capabilities(self) -> DesktopCapabilities:
        has_screensaver = False
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            names = bus.call_sync(
                "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames",
                None, None, Gio.DBusCallFlags.NONE, 500, None
            ).unpack()[0]
            has_screensaver = "org.freedesktop.ScreenSaver" in names
        except Exception:
            pass

        has_clip = bool(shutil.which("wl-paste") or shutil.which("xclip"))
        idle_supported = self.idle_seconds() is not None

        return DesktopCapabilities(
            desktop_name=self._desktop_name,
            session_type=self._session_type,
            supports_screen_lock=has_screensaver or True,
            supports_screen_unlock=True,
            supports_idle_detection=idle_supported,
            supports_clipboard_read=has_clip,
            supports_clipboard_write=has_clip,
            supports_clipboard_watch=False,
            supports_file_manager_integration=False,
            file_manager_name="",
            lock_notes="Uses org.freedesktop.ScreenSaver with loginctl fallback",
            unlock_notes="Uses loginctl unlock-session",
            idle_notes="Supported via xprintidle/ScreenSaver" if idle_supported else "Unavailable on generic desktop",
            clipboard_notes="User-triggered only via CLI/tools; passive background watching unavailable",
            file_manager_notes="No file manager contextual actions registered for generic desktop",
        )

    def is_screen_locked(self) -> bool:
        try:
            return _session_bus_call(
                "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                "org.freedesktop.ScreenSaver", "GetActive", reply="(b)"
            ).unpack()[0]
        except Exception:
            try:
                out = subprocess.run(
                    ["loginctl", "show-session", os.environ.get("XDG_SESSION_ID", "auto"), "-p", "LockedHint", "--value"],
                    capture_output=True, text=True, timeout=2
                )
                if out.returncode == 0 and out.stdout.strip() in ("yes", "no"):
                    return out.stdout.strip() == "yes"
            except Exception:
                pass
            return True

    def lock_screen(self) -> bool:
        try:
            _session_bus_call(
                "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                "org.freedesktop.ScreenSaver", "Lock"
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
            val = _session_bus_call(
                "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                "org.freedesktop.ScreenSaver", "GetSessionIdleTime", reply="(u)"
            ).unpack()[0]
            return float(val) / 1000.0 if val > 1000 else float(val)
        except Exception:
            pass

        if shutil.which("xprintidle") and (self._session_type == "x11" or os.environ.get("DISPLAY")):
            try:
                out = subprocess.run(["xprintidle"], capture_output=True, text=True, timeout=2)
                if out.returncode == 0 and out.stdout.strip().isdigit():
                    return float(out.stdout.strip()) / 1000.0
            except Exception:
                pass
        return None

    def get_clipboard_text(self) -> Optional[str]:
        if shutil.which("wl-paste") and self._session_type == "wayland":
            try:
                out = subprocess.run(["wl-paste", "-n"], capture_output=True, text=True, timeout=2)
                if out.returncode == 0:
                    return out.stdout
            except Exception:
                pass
        elif shutil.which("xclip"):
            try:
                out = subprocess.run(["xclip", "-o", "-selection", "clipboard"], capture_output=True, text=True, timeout=2)
                if out.returncode == 0:
                    return out.stdout
            except Exception:
                pass
        return None

    def set_clipboard_text(self, text: str) -> bool:
        if shutil.which("wl-copy") and self._session_type == "wayland":
            try:
                res = subprocess.run(["wl-copy"], input=text, text=True, timeout=3, check=False)
                return res.returncode == 0
            except Exception:
                pass
        elif shutil.which("xclip"):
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
        # Passive clipboard watching is not safely supported without desktop-specific bridge
        return None

    def install_file_manager_integration(self, repo_dir: Path, data_dir: Path) -> List[str]:
        return []

    def uninstall_file_manager_integration(self, data_dir: Path) -> List[str]:
        return []
