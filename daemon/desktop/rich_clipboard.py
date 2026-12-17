"""Clipboard content beyond plain text, for desktops without a D-Bus API for it (KDE, wlroots, X11).

Wayland goes through the data-control protocol (wayland_clipboard), X11 through xclip when it is
installed. Every function returns None / False when the session can't do it, never raises.
"""
import shutil
import subprocess
from typing import Callable, List, Optional

from . import wayland_clipboard

TEXT_TYPES = wayland_clipboard.TEXT_TYPES
SECRET_HINT = wayland_clipboard.SECRET_HINT


def types(session: str) -> Optional[List[str]]:
    """MIME types on the clipboard now, or None if this session can't tell."""
    if session == "wayland":
        try:
            return wayland_clipboard.clipboard_types()
        except wayland_clipboard.Unavailable:
            return None
    if shutil.which("xclip"):
        try:
            out = subprocess.run(["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"],
                                 capture_output=True, text=True, timeout=2)
            return out.stdout.split() if out.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def read_png(session: str, max_bytes: int) -> Optional[bytes]:
    """The clipboard's PNG image, or None (none there, too big, or unreadable)."""
    if session == "wayland":
        try:
            data = wayland_clipboard.read("image/png", max_bytes)
        except wayland_clipboard.Unavailable:
            return None
    elif shutil.which("xclip"):
        try:
            out = subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"],
                                 capture_output=True, timeout=3)
            data = out.stdout if out.returncode == 0 and len(out.stdout) <= max_bytes else None
        except (OSError, subprocess.SubprocessError):
            return None
    else:
        return None
    return data if data and data.startswith(b"\x89PNG\r\n\x1a\n") else None


def set_png(session: str, png: bytes) -> bool:
    if session == "wayland":
        try:
            wayland_clipboard.offer_image(png)
            return True
        except wayland_clipboard.Unavailable:
            return False
    if shutil.which("xclip"):
        try:
            # xclip stays in the background to serve pastes: don't wait on its output
            return subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-i"], input=png,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def set_secret(session: str) -> Optional[Callable[[str], Optional[Callable[[], None]]]]:
    """A setter that marks text as secret, or None if this session can't (callers fall back to plain text)."""
    if session != "wayland":
        return None

    def put(text):
        try:
            offer = wayland_clipboard.offer_secret_text(text)
        except wayland_clipboard.Unavailable:
            return None
        return offer.withdraw  # withdrawing an offer that was already replaced does nothing

    return put
