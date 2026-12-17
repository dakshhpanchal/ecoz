"""Things you can do with one click: the Home page's quick actions and the command palette share this list.

Each entry is (id, title, icon, run) and run(window) does it. They reuse the pages' own code
(and build those pages only when used), so nothing here holds memory of its own.
"""
import json

from . import client


def send_clipboard(window):
    window.page("clipboard")._send(None)


def ring(window):
    window._ring_phone(None)


def photo(window):
    window.page("photos")._camera("photo")


def scan(window):
    window.page("photos")._camera("scan")


def timer(window):
    def done(reply):
        if isinstance(reply, Exception) or "error" in reply:
            return window.toast("Couldn't reach the Penger service.")
        window.toast("Tap the notification on your phone to start the 5 minute timer"
                     if reply.get("status") == "delivered" else "Your phone isn't connected, so no timer yet.")

    client.run_async(lambda: client.push("timer", json.dumps({"seconds": 300, "label": ""})), done)


def files(window):
    window.show_page("files")


def commands(window):
    window.open_palette()


QUICK = [
    ("send-clipboard", "Send clipboard", "edit-paste-symbolic", send_clipboard),
    ("ring", "Ring phone", "call-start-symbolic", ring),
    ("photo", "Take a photo", "camera-photo-symbolic", photo),
    ("scan", "Scan a document", "scanner-symbolic", scan),
    ("timer", "5 minute timer", "alarm-symbolic", timer),
    ("files", "Send files", "folder-symbolic", files),
    ("commands", "Commands (Ctrl+K)", "system-search-symbolic", commands),
]
