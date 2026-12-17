"""The pairing QR code, and the dialog that shows it.

The QR is a PNG shown as a picture, never drawn with cairo: drawing from Python needs the optional
python3-gi-cairo package, and without it the code area stays empty.
"""
import io
import sys
from pathlib import Path

VENDOR = str(Path(__file__).resolve().parent.parent / "vendor")

SHOW_SECONDS = 300
CELL = 8          # pixels per QR module
QUIET = 4         # modules of blank border the QR format requires


def qr_png(text):
    """The QR code as PNG bytes: black on white with the required border, whatever the theme."""
    if VENDOR not in sys.path:
        sys.path.insert(0, VENDOR)
    import segno
    out = io.BytesIO()
    segno.make(text, error="m", micro=False).save(out, kind="png", scale=CELL, border=QUIET,
                                                 dark="#000000", light="#ffffff")
    return out.getvalue()


def pairing_code():
    """penger://<lan ip>:<port>/<token>/<fingerprint>?name=<laptop>, made by the service's own code."""
    import penger_daemon
    return penger_daemon.pairing_code(penger_daemon.ensure_identity())


def pair_dialog(on_closed=None):
    """A dialog with the QR code and a Copy button. Closes itself after SHOW_SECONDS: the code is a secret."""
    import socket

    from gi.repository import Adw, Gdk, GLib, Gtk

    code = pairing_code()
    dialog = Adw.Dialog(title="Pair a Phone", content_width=440)
    picture = Gtk.Picture.new_for_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(qr_png(code))))
    picture.set_can_shrink(False)
    picture.set_halign(Gtk.Align.CENTER)
    title = Gtk.Label(label="Scan with the Penger app", css_classes=["title-2"])
    steps = Gtk.Label(label=f"On the phone, open Penger and tap Scan QR code.\nThis pairs it with {socket.gethostname()}.",
                      wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"])
    warning = Gtk.Label(label="This code is a password for your laptop. Don't share a picture of it. "
                              "It closes by itself in 5 minutes.",
                        wrap=True, justify=Gtk.Justification.CENTER, css_classes=["caption", "dim-label"])
    copy = Gtk.Button(label="Copy Code Instead", halign=Gtk.Align.CENTER)

    def copied(button):
        Gdk.Display.get_default().get_clipboard().set(code)
        button.set_label("Copied")

    copy.connect("clicked", copied)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=8, margin_bottom=24,
                  margin_start=24, margin_end=24)
    for widget in (title, steps, picture, copy, warning):
        box.append(widget)
    view = Adw.ToolbarView(content=box)
    view.add_top_bar(Adw.HeaderBar())
    dialog.set_child(view)

    timer = {"id": None}

    def expire():
        timer["id"] = None
        dialog.close()
        return False

    timer["id"] = GLib.timeout_add_seconds(SHOW_SECONDS, expire)

    def closed(_dialog):
        if timer["id"] is not None:
            GLib.source_remove(timer["id"])
            timer["id"] = None
        if on_closed:
            on_closed()

    dialog.connect("closed", closed)
    return dialog
