"""Home: Penger himself, how the phone and laptop are doing, and the things you reach for most.

Nothing here polls: it redraws from the status the window already fetches every two seconds while
it is on screen. The notifications and to-dos are read again only when their version changes.
"""
from gi.repository import Adw, GLib, Gtk, Pango

from . import client
from .actions import QUICK
from .common import Page, ago, escape
from .mascot import Mascot, mood

MAX_NOTIFICATIONS = 3
MAX_TODOS = 6


def headline(status):
    """(big line, small line) in Penger's voice."""
    status = status or {}
    call = status.get("call") or {}
    battery = (status.get("battery") or {}).get("phone") or {}
    if not status:
        return "Penger is asleep", "The background service isn't running. Start it from the sidebar."
    if call.get("state") == "ringing":
        return "Phone call!", call.get("name") or call.get("number") or "Someone is calling your phone."
    if not status.get("paired"):
        return "Let's meet your phone", "Pair it in Settings and I'll take it from there."
    if not status.get("phone_connected"):
        return "Your phone is out of reach", "I'll wake up when it's back on the same Wi-Fi."
    if "level" in battery and battery["level"] <= 15 and not battery.get("charging"):
        return "Your phone needs a charge", f"It's down to {battery['level']}%."
    if status.get("transfers") and any(t.get("state") in ("waiting", "receiving") for t in status["transfers"]):
        return "Moving files along", "A transfer is in progress."
    return "Your phone is here", status.get("phone_address") or "Connected."


def battery_text(info):
    if not info:
        return "Not connected"
    return f"{info['level']}%" + ("  ·  charging" if info.get("charging") else "")


class HomePage(Page):
    title = "Home"
    icon = "user-home-symbolic"

    def build(self):
        self._previous = None
        self._version = None
        self._notes_seen = None
        self._busy_notes = False
        self._todo_keys = None

        # ---- Penger and what he says -------------------------------------------------------
        self._mascot = Mascot(120)
        self._headline = Gtk.Label(xalign=0, wrap=True, css_classes=["title-2"])
        self._subline = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER, hexpand=True)
        words.append(self._headline)
        words.append(self._subline)
        hero = Gtk.Box(spacing=18, margin_bottom=6)
        hero.append(self._mascot)
        hero.append(words)

        # ---- batteries -----------------------------------------------------------------------
        self._phone_bar, self._phone_text = self._battery_tile("Phone")
        self._laptop_bar, self._laptop_text = self._battery_tile("Laptop")
        batteries = Gtk.Box(spacing=12, homogeneous=True)
        batteries.append(self._phone_tile)
        batteries.append(self._laptop_tile)

        # ---- quick actions -------------------------------------------------------------------
        quick = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                            max_children_per_line=6, column_spacing=8, row_spacing=8)
        for _id, title, icon, run in QUICK:
            button = Gtk.Button(css_classes=["card", "quick-action"], tooltip_text=title)
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=10, margin_bottom=10,
                           margin_start=6, margin_end=6)
            body.append(Gtk.Image(icon_name=icon, pixel_size=22))
            body.append(Gtk.Label(label=title, css_classes=["caption"], wrap=True, justify=Gtk.Justification.CENTER))
            button.set_child(body)
            button.connect("clicked", lambda _b, run=run: run(self.window))
            quick.append(button)

        # ---- now playing -----------------------------------------------------------------------
        self._playing = Adw.PreferencesGroup(title="Now playing", visible=False)
        self._playing_row = Adw.ActionRow(title="", subtitle="")
        self._playing_row.add_prefix(Gtk.Image(icon_name="multimedia-player-symbolic"))
        self._playing.add(self._playing_row)

        # ---- texts and notifications -------------------------------------------------------------
        see_all = Gtk.Button(label="See all", css_classes=["flat"], valign=Gtk.Align.CENTER)
        see_all.connect("clicked", lambda _b: self.window.show_page("notifications"))
        self._notes_group = Adw.PreferencesGroup(title="Latest from your phone", header_suffix=see_all)
        self._notes_rows = []
        self._notes_empty = Adw.ActionRow(title="All quiet", subtitle="Nothing new from your phone right now.")
        self._notes_group.add(self._notes_empty)

        # ---- to-dos -------------------------------------------------------------------------------
        self._todo_group = Adw.PreferencesGroup(title="At your desk today",
                                                description="Open items tagged @desk or @out in your notes.")
        self._todo_rows = []
        self._todo_empty = Adw.ActionRow(title="Nothing waiting", subtitle="Tag a to-do @desk and it shows up here.")
        self._todo_group.add(self._todo_empty)

        # ---- today's numbers ------------------------------------------------------------------------
        self._stat_labels = {}
        stats = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                            max_children_per_line=5, column_spacing=8, row_spacing=8)
        for key, caption in (("desk_minutes", "min at your desk"), ("files", "files moved"),
                             ("texts", "texts and replies"), ("todos_done", "to-dos done"),
                             ("streak_days", "day streak")):
            number = Gtk.Label(label="–", css_classes=["title-1"])
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["card"], margin_top=0)
            number.set_margin_top(10)
            tile.append(number)
            tile.append(Gtk.Label(label=caption, css_classes=["caption", "dim-label"], margin_bottom=10,
                                  wrap=True, justify=Gtk.Justification.CENTER))
            self._stat_labels[key] = number
            stats.append(tile)
        stats_title = Gtk.Label(label="Today", xalign=0, css_classes=["heading"], margin_top=6)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=18, margin_bottom=24,
                         margin_start=12, margin_end=12)
        for w in (hero, batteries, quick, self._playing, self._notes_group, self._todo_group):
            column.append(w)
        column.append(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8))
        column.get_last_child().append(stats_title)
        column.get_last_child().append(stats)
        self.widget = Gtk.ScrolledWindow(child=Adw.Clamp(child=column, maximum_size=760), vexpand=True,
                                         hscrollbar_policy=Gtk.PolicyType.NEVER)
        self._render_status(None, None)

    def _battery_tile(self, name):
        bar = Gtk.LevelBar(min_value=0, max_value=100, value=0, hexpand=True)
        text = Gtk.Label(xalign=1, css_classes=["dim-label"])
        top = Gtk.Box(spacing=6)
        top.append(Gtk.Label(label=name, xalign=0, hexpand=True, css_classes=["heading"]))
        top.append(text)
        tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["card"])
        for w in (top, bar):
            w.set_margin_start(12)
            w.set_margin_end(12)
        top.set_margin_top(10)
        bar.set_margin_bottom(12)
        tile.append(top)
        tile.append(bar)
        setattr(self, f"_{name.lower()}_tile", tile)
        return bar, text

    # ---- lifecycle -----------------------------------------------------------------------------
    def shown(self):
        self._load_todos()
        self._load_notifications()

    def on_status(self, status):
        self._render_status(status, self._previous)
        self._previous = status or {}
        version = (status or {}).get("notifications_version")
        if status is not None and version != self._version:
            self._load_notifications()
        synced = (status or {}).get("notes_synced")
        if synced != self._notes_seen:
            self._notes_seen = synced
            self._load_todos()

    # ---- status --------------------------------------------------------------------------------
    def _render_status(self, status, previous):
        big, small = headline(status)
        self._headline.set_label(big)
        self._subline.set_label(small)
        rest, moment = mood(status, previous)
        self._mascot.set_state(rest)
        if moment:
            self._mascot.play(moment)
        battery = (status or {}).get("battery") or {}
        for bar, text, info in ((self._phone_bar, self._phone_text, battery.get("phone")),
                                (self._laptop_bar, self._laptop_text, battery.get("laptop"))):
            bar.set_value(info["level"] if info else 0)
            text.set_label(battery_text(info))
        self._show_playing((status or {}).get("now_playing"))
        stats = (status or {}).get("stats") or {}
        values = {"desk_minutes": stats.get("desk_minutes"),
                  "files": _sum(stats, "files_sent", "files_received"),
                  "texts": _sum(stats, "texts_sent", "replies"),
                  "todos_done": stats.get("todos_done"), "streak_days": stats.get("streak_days")}
        for key, label in self._stat_labels.items():
            label.set_label("–" if values[key] is None else str(values[key]))

    def _show_playing(self, playing):
        self._playing.set_visible(bool(playing and playing.get("title")))
        if playing and playing.get("title"):
            self._playing_row.set_title(escape(playing["title"]))
            where = " · ".join(p for p in (playing.get("artist"), playing.get("app")) if p)
            self._playing_row.set_subtitle(escape(where))

    # ---- notifications -----------------------------------------------------------------------
    def _load_notifications(self):
        if self._busy_notes:
            return
        self._busy_notes = True

        def work():
            return client.status().get("notifications_version"), client.notifications()

        def done(result):
            self._busy_notes = False
            if isinstance(result, Exception):
                return
            self._version, items = result
            self._show_notifications(items[:MAX_NOTIFICATIONS])

        client.run_async(work, done)

    def _show_notifications(self, items):
        for row in self._notes_rows:
            self._notes_group.remove(row)
        self._notes_rows = []
        self._notes_empty.set_visible(not items)
        for n in items:
            row = Adw.ActionRow(title=escape(n.get("title") or n["app"]), subtitle=escape(n.get("text") or ""),
                                subtitle_lines=2, activatable=True)
            row.add_suffix(Gtk.Label(label=f"{n['app']} · {ago(n['time'])}", css_classes=["caption", "dim-label"],
                                     ellipsize=Pango.EllipsizeMode.END, max_width_chars=22))
            row.connect("activated", lambda _r: self.window.show_page("notifications"))
            self._notes_group.add(row)
            self._notes_rows.append(row)

    # ---- to-dos --------------------------------------------------------------------------------
    def _load_todos(self):
        def work():
            import penger_notes
            import penger_tagged
            notes = penger_notes.NoteStore().list()
            return penger_tagged.tagged(notes, "desk") + penger_tagged.tagged(notes, "out")

        def done(result):
            if isinstance(result, Exception):
                result = []
            if result != self._todo_keys:
                self._todo_keys = result
                self._show_todos(result)

        client.run_async(work, done)

    def _show_todos(self, items):
        import penger_tagged
        for row in self._todo_rows:
            self._todo_group.remove(row)
        self._todo_rows = []
        self._todo_empty.set_visible(not items)
        for nid, text in items[:MAX_TODOS]:
            row = Adw.ActionRow(title=escape(penger_tagged.shown_text(text)))
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER, tooltip_text="Mark as done")
            check.connect("toggled", lambda b, nid=nid, text=text: self._tick(b, nid, text))
            row.add_prefix(check)
            row.set_activatable_widget(check)
            self._todo_group.add(row)
            self._todo_rows.append(row)
        if len(items) > MAX_TODOS:
            more = Adw.ActionRow(title=f"and {len(items) - MAX_TODOS} more in your notes", activatable=True)
            more.connect("activated", lambda _r: self.window.show_page("notes"))
            self._todo_group.add(more)
            self._todo_rows.append(more)

    def _tick(self, button, nid, text):
        if not button.get_active():
            return
        button.set_sensitive(False)

        def work():
            import penger_notes
            import penger_tagged
            ok = penger_tagged.tick_off(penger_notes.NoteStore(), nid, text)
            if ok:  # the service keeps the numbers: tell it one more to-do is done
                client.request("POST", "/v1/stats/bump", {"key": "todos_done"})
            return ok

        def done(ok):
            if ok is True:
                self._mascot.play("cheer")
                self.window.toast("Done. Nicely done!")
                self._todo_keys = None
                self._load_todos()
                self.window.refresh_status()
            else:
                button.set_sensitive(True)
                button.set_active(False)
                self.window.toast("Couldn't tick that one off. Is it already done?")

        client.run_async(work, done)


def _sum(stats, *keys):
    values = [stats.get(k) for k in keys]
    return None if all(v is None for v in values) else sum(v or 0 for v in values)
