"""Texts: read and answer the phone's SMS. The phone holds the messages; nothing is stored here.

Texts sent from here are kept in memory while the app is open, because Android only lets the
default messaging app write the phone's text history.
"""
import json
import time
from datetime import datetime

from gi.repository import Adw, GLib, Gtk, Pango

from . import client
from .common import Page

REFRESH_SECONDS = 8
SWITCHED_OFF = "switched off in the Penger app"


def when(millis):
    moment = datetime.fromtimestamp(millis / 1000)
    today = datetime.now().date()
    if moment.date() == today:
        return moment.strftime("%H:%M")
    if (today - moment.date()).days < 7:
        return moment.strftime("%a %H:%M")
    return moment.strftime("%d %b")


class TextsPage(Page):
    title = "Texts"
    icon = "mail-unread-symbolic"

    def build(self):
        self._thread = None          # {"thread_id", "address", "name"} of the open conversation
        self._local = {}             # thread_id -> texts sent from here, not yet in the phone's database
        self._shown_threads = None
        self._busy = set()
        self._timer = None

        self._list = Gtk.ListBox(css_classes=["navigation-sidebar"], selection_mode=Gtk.SelectionMode.SINGLE)
        self._list.connect("row-selected", self._picked)
        left = Gtk.ScrolledWindow(child=self._list, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)

        self._messages = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=10, margin_bottom=10,
                                 margin_start=14, margin_end=14, valign=Gtk.Align.END)
        self._scroll = Gtk.ScrolledWindow(child=self._messages, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._chat_title = Gtk.Label(xalign=0, css_classes=["heading"], margin_start=14, margin_top=10,
                                     ellipsize=Pango.EllipsizeMode.END)
        self._entry = Gtk.Entry(hexpand=True, placeholder_text="Text message", sensitive=False)
        self._entry.connect("activate", self._send)
        self._send_button = Gtk.Button(label="Send", css_classes=["suggested-action"], sensitive=False)
        self._send_button.connect("clicked", self._send)
        self._error = Gtk.Label(wrap=True, xalign=0, css_classes=["error"], visible=False, margin_start=14, margin_end=14)
        compose = Gtk.Box(spacing=8, margin_top=8, margin_bottom=10, margin_start=14, margin_end=14)
        compose.append(self._entry)
        compose.append(self._send_button)
        chat = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for w in (self._chat_title, self._scroll, self._error, compose):
            chat.append(w)
        pick = Adw.StatusPage(icon_name="mail-unread-symbolic", title="Who shall we talk to?",
                              description="Your phone's texts appear on the left.")

        self._right = Gtk.Stack()
        self._right.add_named(pick, "pick")
        self._right.add_named(chat, "chat")
        split = Gtk.Paned(start_child=left, end_child=self._right, position=280,
                          shrink_start_child=False, resize_start_child=False)

        # whole-page states: loading, phone not connected, texts switched off on the phone
        self._state = Adw.StatusPage(icon_name="phone-symbolic")
        self._stack = Gtk.Stack()
        self._stack.add_named(split, "texts")
        self._stack.add_named(self._state, "state")
        self._show_state("Fetching your texts…", "Penger is asking your phone.")
        self.widget = self._stack

    # ---- polling, only while this page is on screen ----------------------------------
    def shown(self):
        self._refresh()
        if self._timer is None:
            self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)

    def hidden(self):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None

    def _tick(self):
        self._refresh()
        return True

    def _refresh(self):
        self._background("threads", lambda: client.sms({"op": "threads"}), self._show_threads)
        if self._thread:
            self._load_messages(self._thread["thread_id"], follow=False)

    def _background(self, key, work, done):
        """Run work off the UI thread; drop a repeat of the same key while one is running."""
        if key in self._busy:
            return
        self._busy.add(key)

        def finish(result):
            self._busy.discard(key)
            done(result if isinstance(result, dict) else {"ok": False, "error": str(result)})

        client.run_async(work, finish)

    def _show_state(self, title, description, icon="phone-symbolic"):
        self._state.set_title(title)
        self._state.set_description(description)
        self._state.set_icon_name(icon)
        self._stack.set_visible_child_name("state")

    # ---- conversation list ---------------------------------------------------------
    def _show_threads(self, reply):
        if not reply.get("ok"):
            error = reply.get("error", "Couldn't load texts.")
            if SWITCHED_OFF in error:
                self._show_state("Texts are off on the phone",
                                 "Turn on “Texts on the laptop” in the Penger app on your phone.", "mail-unread-symbolic")
            elif self._shown_threads is None:  # nothing shown yet: the whole page says why
                self._show_state("Can't reach your phone", error)
            return
        self._stack.set_visible_child_name("texts")
        threads = reply["data"]["threads"]
        signature = json.dumps(threads, sort_keys=True)
        if signature == self._shown_threads:
            return
        self._shown_threads = signature
        keep = self._thread["thread_id"] if self._thread else None
        self._list.handler_block_by_func(self._picked)
        self._list.remove_all()
        select = None
        for t in threads:
            row = self._thread_row(t)
            self._list.append(row)
            if t["thread_id"] == keep:
                select = row
        if select:
            self._list.select_row(select)
        self._list.handler_unblock_by_func(self._picked)
        if not threads:
            self._show_state("No texts yet", "When someone writes to you, it will be right here.", "mail-unread-symbolic")

    def _thread_row(self, t):
        title = t.get("name") or t["address"] or "Unknown"
        name = Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                         css_classes=["heading"] if t.get("unread") else [])
        stamp = Gtk.Label(label=when(t["date"]), css_classes=["dim-label", "caption"])
        top = Gtk.Box(spacing=6)
        top.append(name)
        top.append(stamp)
        snippet = ("You: " if t.get("outgoing") else "") + t["snippet"].replace("\n", " ")
        line = Gtk.Label(label=snippet, xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["dim-label", "caption"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=8, margin_bottom=8,
                      margin_start=10, margin_end=10)
        box.append(top)
        box.append(line)
        row = Gtk.ListBoxRow(child=box)
        row.thread = t
        return row

    def _picked(self, _list, row):
        if row is None:
            return
        self._thread = {k: row.thread.get(k) for k in ("thread_id", "address", "name")}
        self._chat_title.set_label(self._thread["name"] or self._thread["address"] or "Conversation")
        self._entry.set_sensitive(True)
        self._send_button.set_sensitive(True)
        self._entry.grab_focus()
        self._load_messages(self._thread["thread_id"], follow=True)

    # ---- one conversation ----------------------------------------------------------
    def _load_messages(self, thread_id, follow):
        self._background(("messages", thread_id), lambda: client.sms({"op": "messages", "thread_id": thread_id}),
                         lambda reply: self._show_messages(thread_id, reply, follow))

    def _show_messages(self, thread_id, reply, follow):
        if not self._thread or self._thread["thread_id"] != thread_id:
            return  # the user moved on while this was loading
        if not reply.get("ok"):
            return self._fail(reply.get("error", "Couldn't load that conversation."))
        data = reply["data"]
        self._thread["address"] = data.get("address") or self._thread["address"]
        shown = list(data["messages"])
        last_body = {m["body"] for m in shown[-10:] if m["outgoing"]}
        for mine in self._local.get(thread_id, []):  # sent from here; only shown until the phone lists it
            if mine["body"] not in last_body:
                shown.append(mine)
        while (child := self._messages.get_first_child()) is not None:
            self._messages.remove(child)
        for m in shown:
            self._messages.append(self._bubble(m))
        self._right.set_visible_child_name("chat")
        self._error.set_visible(False)
        if follow:
            GLib.timeout_add(80, self._to_bottom)

    def _to_bottom(self):
        adj = self._scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def _bubble(self, m):
        mine = m["outgoing"]
        text = Gtk.Label(label=m["body"], wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0, selectable=True,
                         max_width_chars=48)
        stamp = Gtk.Label(label=when(m["date"]), xalign=1, css_classes=["caption", "dim-label"])
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=7, margin_bottom=5,
                        margin_start=11, margin_end=11)
        inner.append(text)
        inner.append(stamp)
        return Gtk.Frame(child=inner, css_classes=["card"] + (["mine"] if mine else []),
                         halign=Gtk.Align.END if mine else Gtk.Align.START)

    def _fail(self, message):
        self._error.set_label(message)
        self._error.set_visible(True)

    # ---- sending -------------------------------------------------------------------
    def _send(self, *_):
        text = self._entry.get_text().strip()
        if not text or not self._thread or not self._thread["address"]:
            return
        thread = dict(self._thread)
        self._entry.set_text("")
        self._entry.set_sensitive(False)
        self._send_button.set_sensitive(False)

        def done(reply):
            self._entry.set_sensitive(True)
            self._send_button.set_sensitive(True)
            if not reply.get("ok"):
                self._entry.set_text(text)  # nothing was sent: keep what was typed
                return self._fail(reply.get("error", "That didn't send."))
            self._local.setdefault(thread["thread_id"], []).append(
                {"body": text, "date": int(time.time() * 1000), "outgoing": True})
            self._entry.grab_focus()
            self._load_messages(thread["thread_id"], follow=True)

        self._background(("send", time.monotonic()),
                         lambda: client.sms({"op": "send", "address": thread["address"], "text": text}), done)
