"""Desktop environment abstraction layer for penger."""
from typing import Optional

from .base import DesktopCapabilities, DesktopEnvironment
from .detect import detect_desktop_name, detect_session_type
from .generic import GenericDesktop
from .gnome import GnomeDesktop
from .kde import KdeDesktop

_CURRENT_DESKTOP: Optional[DesktopEnvironment] = None


def get_desktop() -> DesktopEnvironment:
    """Returns the singleton DesktopEnvironment instance for the running system."""
    global _CURRENT_DESKTOP
    if _CURRENT_DESKTOP is None:
        name = detect_desktop_name()
        if name == "KDE":
            _CURRENT_DESKTOP = KdeDesktop()
        elif name == "GNOME":
            _CURRENT_DESKTOP = GnomeDesktop()
        else:
            _CURRENT_DESKTOP = GenericDesktop(name)
    return _CURRENT_DESKTOP


def set_desktop(desktop: Optional[DesktopEnvironment]) -> None:
    """Overrides the desktop environment singleton (useful for testing)."""
    global _CURRENT_DESKTOP
    _CURRENT_DESKTOP = desktop


__all__ = [
    "DesktopCapabilities",
    "DesktopEnvironment",
    "GnomeDesktop",
    "KdeDesktop",
    "GenericDesktop",
    "detect_desktop_name",
    "detect_session_type",
    "get_desktop",
    "set_desktop",
]
