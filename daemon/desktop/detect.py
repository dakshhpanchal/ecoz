"""Desktop environment and session type detection."""
import os
from typing import Optional


def detect_session_type() -> str:
    """Returns 'wayland', 'x11', or 'unknown'."""
    session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session_type in ("wayland", "x11"):
        return session_type
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def detect_desktop_name() -> str:
    """Detects current desktop environment name (e.g. 'KDE', 'GNOME', 'generic')."""
    raw_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    desktops = [d.strip().upper() for d in raw_desktop.split(":") if d.strip()]

    if any("KDE" in d or "PLASMA" in d for d in desktops):
        return "KDE"
    if any("GNOME" in d for d in desktops):
        return "GNOME"

    desktop_session = os.environ.get("DESKTOP_SESSION", "").lower()
    if "plasma" in desktop_session or "kde" in desktop_session:
        return "KDE"
    if "gnome" in desktop_session or "ubuntu" in desktop_session:
        return "GNOME"

    if os.environ.get("KDE_FULL_SESSION") == "true":
        return "KDE"
    if os.environ.get("GNOME_DESKTOP_SESSION_ID"):
        return "GNOME"

    # D-Bus session probe fallback
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        names = bus.call_sync(
            "org.freedesktop.DBus", "/", "org.freedesktop.DBus", "ListNames",
            None, None, Gio.DBusCallFlags.NONE, 500, None
        ).unpack()[0]
        if "org.kde.plasmashell" in names or "org.kde.klipper" in names:
            return "KDE"
        if "org.gnome.Shell" in names:
            return "GNOME"
    except Exception:
        pass

    return "generic"
