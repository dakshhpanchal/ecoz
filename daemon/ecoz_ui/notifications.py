"""Notifications: the phone's notifications mirrored to the laptop, with their buttons and inline reply.

The service keeps the list in memory while each notification is still on the phone. Hiding one here
takes it off the laptop only; it stays on the phone.
"""
import json

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from . import client
from .common import Page, ago, themed

MAX_TEXT_LINES = 4


class NotificationsPage(Page):
    title = "Notifications"
    icon = "notifications-symbolic"

    def build(self):
        self._version = None
        self._busy = False
        self._replying = None      # key of the notification whose reply box is open: no rebuild meanwhile
        self._pending = None       # a list that arrived while replying
        self._shown = []

        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self._hide_all = Gtk.Button(label="Hide All", halign=Gtk.Align.END, css_classes=["flat"])
        self._hide_all.connect("clicked", self._hide_everything)
        heading = Gtk.Box(spacing=6, margin_bottom=6)
        heading.append(Gtk.Label(label="Still on your phone", xalign=0, hexpand=True, css_classes=["heading"]))
        heading.append(self._hide_all)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=18, margin_bottom=18,
                         margin_start=12, margin_end=12)
        column.append(heading)
        column.append(self._list)
        scroller = Gtk.ScrolledWindow(child=Adw.Clamp(child=column, maximum_size=720), vexpand=True,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)

        self._empty = Adw.StatusPage(
            icon_name=themed("notifications-symbolic"), title="All quiet",
            description="Phone notifications appear here while they are still on the phone. "
                        "Needs “Mirror notifications” on in the ecoz app on your phone.")
        self._stack = Gtk.Stack()
        self._stack.add_named(self._empty, "empty")
        self._stack.add_named(scroller, "list")
        self.widget = self._stack

    # ---- keeping the list current ----------------------------------------------------
    def shown(self):
        self._fetch()

    def on_status(self, status):
        version = (status or {}).get("notifications_version")
        if status is None:
            self._render([])
        elif version != self._version:
            self._fetch()

    def _fetch(self):
        if self._busy:
            return
        self._busy = True

        def done(result):
            self._busy = False
            if isinstance(result, Exception):
                return
            if self._replying is not None:
                self._pending = result  # don't pull the reply box away from under the user
                return
            self._render(result)

        def work():
            status = client.status()
            listed = client.notifications()
            self._version = status.get("notifications_version")
            return listed

        client.run_async(work, done)

    def _render(self, notifications):
        self._shown = notifications
        self._list.remove_all()
        for n in notifications:
            self._list.append(self._row(n))
        self._stack.set_visible_child_name("list" if notifications else "empty")

    # ---- one notification ------------------------------------------------------------
    def _row(self, n):
        avatar = Adw.Avatar(size=40, text=n["title"] or n["app"], show_initials=True, valign=Gtk.Align.START)
        if n.get("image"):
            try:
                avatar.set_custom_image(Gdk.Texture.new_from_filename(n["image"]))
            except GLib.Error:  # cache pruned or unreadable: initials are fine
                pass

        app_icon = Gtk.Image(icon_name="phone-symbolic", pixel_size=16)
        if n.get("icon"):
            try:
                app_icon.set_from_paintable(Gdk.Texture.new_from_filename(n["icon"]))
            except GLib.Error:
                pass
        source = Gtk.Label(label=n["app"], xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                           css_classes=["caption", "dim-label"])
        stamp = Gtk.Label(label=ago(n["time"]), css_classes=["caption", "dim-label"])
        hide = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Hide from the laptop (it stays on the phone)",
                          css_classes=["flat", "circular"], valign=Gtk.Align.CENTER)
        hide.connect("clicked", lambda _b: self._hide(n["key"]))
        top = Gtk.Box(spacing=6)
        for w in (app_icon, source, stamp, hide):
            top.append(w)

        title = Gtk.Label(label=n["title"], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          css_classes=["heading"], visible=bool(n["title"]))
        text = Gtk.Label(label=n["text"], xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                         lines=MAX_TEXT_LINES, ellipsize=Pango.EllipsizeMode.END, selectable=True,
                         visible=bool(n["text"]))

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        for w in (top, title, text):
            body.append(w)

        if n["actions"]:
            reply_box = self._reply_box(n)
            buttons = Gtk.Box(spacing=6, margin_top=6)
            for action in n["actions"]:
                button = Gtk.Button(label=action["title"])
                if action["reply"]:
                    button.add_css_class("suggested-action")
                    button.connect("clicked", lambda _b, box=reply_box, a=action: self._open_reply(n, a, box))
                else:
                    button.connect("clicked", lambda _b, a=action: self._press(n, a))
                buttons.append(button)
            body.append(buttons)
            body.append(reply_box)

        row_box = Gtk.Box(spacing=12, margin_top=12, margin_bottom=12, margin_start=12, margin_end=8)
        row_box.append(avatar)
        row_box.append(body)
        return Gtk.ListBoxRow(child=row_box, activatable=False)

    def _reply_box(self, n):
        entry = Gtk.Entry(hexpand=True, placeholder_text="Write a reply…")
        send = Gtk.Button(icon_name="mail-send-symbolic", tooltip_text="Send",
                          css_classes=["circular", "suggested-action"])
        line = Gtk.Box(spacing=8, margin_top=6)
        line.append(entry)
        line.append(send)
        revealer = Gtk.Revealer(child=line, reveal_child=False)
        revealer.entry, revealer.send, revealer.action = entry, send, None

        def submit(*_):
            text = entry.get_text().strip()
            if text and revealer.action is not None:
                self._press(n, revealer.action, text, revealer)

        entry.connect("activate", submit)
        send.connect("clicked", submit)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, keyval, *_: keyval == Gdk.KEY_Escape and self._close_reply(revealer))
        entry.add_controller(keys)
        return revealer

    def _open_reply(self, n, action, revealer):
        revealer.action = action
        revealer.set_reveal_child(True)
        revealer.entry.grab_focus()
        self._replying = n["key"]

    def _close_reply(self, revealer):
        revealer.set_reveal_child(False)
        revealer.entry.set_text("")
        self._replying = None
        if self._pending is not None:  # catch up with what arrived meanwhile
            pending, self._pending = self._pending, None
            self._render(pending)
        return True

    # ---- talking to the phone --------------------------------------------------------
    def _press(self, n, action, text=None, revealer=None):
        command = {"key": n["key"], "index": action["index"], **({"text": text} if text else {})}

        def done(reply):
            if isinstance(reply, Exception) or "error" in reply:
                return self.window.toast("The ecoz service isn't running.")
            if reply.get("status") != "delivered":
                return self.window.toast("Phone isn't connected, so that didn't go through.")
            if revealer is not None:
                self._close_reply(revealer)
                self.window.toast("Reply sent")
            else:
                self.window.toast(f"{action['title']}: done on the phone")

        if revealer is not None:
            revealer.send.set_sensitive(False)

            def finish(reply):
                revealer.send.set_sensitive(True)
                done(reply)

            return client.run_async(lambda: client.push("notif-action", json.dumps(command)), finish)
        client.run_async(lambda: client.push("notif-action", json.dumps(command)), done)

    def _hide(self, key):
        self._shown = [n for n in self._shown if n["key"] != key]
        if self._replying == key:
            self._replying = None
        self._render(self._shown)
        client.run_async(lambda: client.hide_notification(key), lambda _ok: None)

    def _hide_everything(self, _button):
        keys = [n["key"] for n in self._shown]
        self._replying = None
        self._render([])

        def work():
            for key in keys:
                client.hide_notification(key)

        client.run_async(work, lambda _r: None)
