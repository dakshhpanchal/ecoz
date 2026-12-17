"""The ecoz window: a sidebar with the phone's status and the pages, and the pages themselves.

Memory: pages are built the first time they are shown, polling runs only while the window is on
screen, and closing the window quits the app (the background service keeps running on its own).
"""
import subprocess

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import importlib

from . import client
from .common import themed

# name -> (module, class, sidebar title, icon). Modules are imported when their page is first shown.
PAGES = {
    "home": ("home", "HomePage", "Home", "user-home-symbolic"),
    "texts": ("texts", "TextsPage", "Texts", "mail-unread-symbolic"),
    "notifications": ("notifications", "NotificationsPage", "Notifications", "notifications-symbolic"),
    "notes": ("notes", "NotesPage", "Notes", "note-symbolic"),
    "files": ("files", "FilesPage", "Files", "folder-symbolic"),
    "clipboard": ("clipboard", "ClipboardPage", "Clipboard", "edit-paste-symbolic"),
    "calls": ("calls", "CallsPage", "Calls", "call-start-symbolic"),
    "photos": ("photos", "PhotosPage", "Photos", "image-x-generic-symbolic"),
    "settings": ("settings", "SettingsPage", "Settings", "emblem-system-symbolic"),
}


def release_memory():
    """Hand freed heap back to the system. glibc keeps it otherwise, and building a page frees a lot."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # not glibc
        pass
    return False


def page_class(name):
    module, cls, _title, _icon = PAGES[name]
    return getattr(importlib.import_module(f"{__package__}.{module}"), cls)
STATUS_SECONDS = 2

CSS = b"""
.mine { background: var(--accent-bg-color); color: var(--accent-fg-color); }
.mine .dim-label { color: var(--accent-fg-color); opacity: 0.7; }
.drop-zone { border: 2px dashed alpha(currentColor, 0.25); }
.drop-zone.drop-hover { border-color: var(--accent-color); background: alpha(var(--accent-bg-color), 0.12); }
.status-dot { font-size: 18px; }
.quick-action { padding: 0; }
.status-dot.on { color: var(--success-color); }
.status-dot.off { color: var(--warning-color); }
.status-dot.down { color: var(--error-color); }
"""


class EcozWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="ecoz", default_width=980, default_height=680)
        self.set_size_request(360, 420)
        self._pages = {}
        self._current = None
        self._status = None
        self._have_status = False
        self._status_busy = False

        css = Gtk.CssProvider()
        css.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        from . import theme
        theme.apply()  # the accent colour and light or dark, from ~/.config/ecoz/theme

        # ---- sidebar: status card + page list ----------------------------------------
        self._dot = Gtk.Label(label="●", css_classes=["status-dot", "down"], valign=Gtk.Align.CENTER)
        self._status_title = Gtk.Label(label="Phone", xalign=0, css_classes=["heading"])
        self._status_detail = Gtk.Label(label="Checking…", xalign=0, wrap=True, css_classes=["dim-label", "caption"])
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        texts.append(self._status_title)
        texts.append(self._status_detail)
        self._battery = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["dim-label", "caption"])
        texts.append(self._battery)
        self._live = Gtk.Label(xalign=0, wrap=True, visible=False, css_classes=["caption"])
        texts.append(self._live)
        header = Gtk.Box(spacing=10)
        header.append(self._dot)
        header.append(texts)
        self._ring = Gtk.Button(label="Ring", tooltip_text="Make the phone ring, even on silent", sensitive=False)
        self._ring.connect("clicked", self._ring_phone)
        self._start = Gtk.Button(label="Start Service", css_classes=["suggested-action"], visible=False)
        self._start.connect("clicked", self._start_service)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=6, margin_bottom=12,
                       margin_start=12, margin_end=12)
        for w in (header, self._ring, self._start):
            card.append(w)

        self._nav = Gtk.ListBox(css_classes=["navigation-sidebar"])
        for name, (_module, _cls, title, icon) in PAGES.items():
            row_box = Gtk.Box(spacing=12, margin_top=4, margin_bottom=4)
            row_box.append(Gtk.Image(icon_name=themed(icon)))
            row_box.append(Gtk.Label(label=title, xalign=0))
            row = Gtk.ListBoxRow(child=row_box)
            row.page_name = name
            self._nav.append(row)
        self._nav.connect("row-activated", lambda _l, row: self.show_page(row.page_name))

        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side_box.append(card)
        side_box.append(Gtk.Separator())
        side_box.append(self._nav)
        side_view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=side_box, vexpand=True,
                                                               hscrollbar_policy=Gtk.PolicyType.NEVER))
        side_view.add_top_bar(Adw.HeaderBar())
        sidebar = Adw.NavigationPage(title="ecoz", child=side_view)

        # ---- content ------------------------------------------------------------------
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=140)
        self._content_view = Adw.ToolbarView(content=self._stack)
        self._content_view.add_top_bar(Adw.HeaderBar())
        self._content = Adw.NavigationPage(title="ecoz", child=self._content_view)

        self._split = Adw.NavigationSplitView(sidebar=sidebar, content=self._content, min_sidebar_width=230)
        self._toasts = Adw.ToastOverlay(child=self._split)
        self.set_content(self._toasts)

        # collapse the sidebar on narrow windows
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 640sp"))
        breakpoint.add_setter(self._split, "collapsed", True)
        self.add_breakpoint(breakpoint)

        # polling only while the window is on screen
        self.connect("notify::visible", lambda *_: self._visibility_changed())
        self.connect("notify::suspended", lambda *_: self._visibility_changed())
        self.connect("notify::is-active", lambda *_: self._visibility_changed())
        self._timer = None
        self._visibility_changed()

        keys = Gtk.ShortcutController()
        keys.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("<Control>w"),
                                           Gtk.CallbackAction.new(lambda *_: self.close() or True)))
        keys.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("<Control>q"),
                                           Gtk.CallbackAction.new(lambda *_: self.close() or True)))
        keys.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("<Control>k"),
                                           Gtk.CallbackAction.new(lambda *_: self.open_palette() or True)))
        self.add_controller(keys)

    def open_palette(self):
        from .palette import open_palette  # built when needed
        open_palette(self)

    # ---- pages -----------------------------------------------------------------------
    def page(self, name):
        if name not in self._pages:
            page = page_class(name)(self)
            page.build()
            self._stack.add_named(page.widget, name)
            self._pages[name] = page
            if self._have_status:
                page.on_status(self._status)
        return self._pages[name]

    def show_page(self, name):
        if name not in PAGES:
            name = "home"
        page = self.page(name)
        if self._current is not None and self._current is not page:
            self._current.hidden()
        self._stack.set_visible_child_name(name)
        self._content.set_title(page.title)
        for row in self._iter_nav():
            if row.page_name == name:
                self._nav.select_row(row)
        self._split.set_show_content(True)
        self._current = page
        if self._on_screen():
            page.shown()
        GLib.timeout_add_seconds(3, release_memory)  # after the page's first data has arrived
        return page

    def _iter_nav(self):
        row = self._nav.get_first_child()
        while row is not None:
            yield row
            row = row.get_next_sibling()

    def toast(self, message):
        self._toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    # ---- status, while on screen ------------------------------------------------------
    def _on_screen(self):
        return self.get_visible() and not self.is_suspended()

    def _visibility_changed(self):
        if self._on_screen():
            if self._timer is None:
                self._timer = GLib.timeout_add_seconds(STATUS_SECONDS, self._tick)
                self.refresh_status()
                if self._current is not None:
                    self._current.shown()
        elif self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None
            if self._current is not None:
                self._current.hidden()

    def _tick(self):
        self.refresh_status()
        return True

    def refresh_status(self):
        if self._status_busy:
            return
        self._status_busy = True
        client.run_async(client.status, self._got_status)

    def _got_status(self, result):
        self._status_busy = False
        status = None if isinstance(result, Exception) else result
        self._announce_files(self._status if self._have_status else None, status)
        self._status, self._have_status = status, True
        connected = bool(status and status.get("phone_connected"))
        self._dot.set_css_classes(["status-dot", "on" if connected else "off" if status else "down"])
        if status is None:
            self._status_title.set_label("Service isn't running")
            self._status_detail.set_label("Background features are off too.")
        elif connected:
            self._status_title.set_label("Phone connected")
            self._status_detail.set_label(status.get("phone_address") or "")
        elif status.get("paired"):
            self._status_title.set_label("Phone not connected")
            self._status_detail.set_label("Same Wi-Fi? “Receive from laptop” on in the app?")
        else:
            self._status_title.set_label("No phone paired")
            self._status_detail.set_label("Pair one in Settings.")
        self._ring.set_sensitive(connected)
        from ecoz_battery import battery_line
        line = battery_line((status or {}).get("battery"))
        self._battery.set_label(line or "")
        self._battery.set_visible(bool(line))
        from ecoz_live import lines
        live = "\n".join(lines(status))
        self._live.set_label(live)
        self._live.set_visible(bool(live))
        self._start.set_visible(status is None)
        for page in self._pages.values():
            page.on_status(status)

    def _announce_files(self, before, now):
        """A little cheer when a file lands, unless you are already looking at the Files page."""
        def landed(status):
            return {(t["name"], t["time"]): t for t in (status or {}).get("transfers") or []
                    if t.get("state") == "done"}

        if before is None or now is None or self._current is self._pages.get("files"):
            return
        new = [t for key, t in landed(now).items() if key not in landed(before)]
        if new:
            names = ", ".join(t["name"] for t in new[:2]) + (" and more" if len(new) > 2 else "")
            verb = "Delivered" if new[0]["direction"] == "to-phone" else "Got"
            self.toast(f"{verb} {names}. Nice!")

    # ---- sidebar actions --------------------------------------------------------------
    def _ring_phone(self, _button):
        def done(reply):
            if isinstance(reply, Exception) or "error" in reply:
                return self.toast("Couldn't reach the phone.")
            if reply.get("status") != "delivered":
                return self.toast("Phone isn't connected.")
            self.toast("Your phone is ringing")
            self._ring.set_label("Stop Ringing")
            self._ring.disconnect_by_func(self._ring_phone)
            self._ring.connect("clicked", self._stop_ringing)

        client.run_async(lambda: client.push("ring", "start"), done)

    def _stop_ringing(self, _button):
        client.run_async(lambda: client.push("ring", "stop"), lambda _r: None)
        self._ring.set_label("Ring")
        self._ring.disconnect_by_func(self._stop_ringing)
        self._ring.connect("clicked", self._ring_phone)

    def _start_service(self, _button):
        def work():
            return subprocess.run(["systemctl", "--user", "start", "ecoz"], capture_output=True, text=True,
                                  timeout=20)

        def done(result):
            if isinstance(result, Exception) or result.returncode != 0:
                detail = result.stderr.strip() if not isinstance(result, Exception) else str(result)
                return self.toast(f"Couldn't start it: {detail or 'is ecoz installed?'}")
            GLib.timeout_add(800, lambda: self.refresh_status() and False)

        client.run_async(work, done)


class EcozApp(Adw.Application):
    """Single instance: running `ecoz app <page>` again shows the open window on that page."""

    def __init__(self):
        super().__init__(application_id="app.ecoz.ecoz", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        Gtk.Window.set_default_icon_name("ecoz")   # the cat, from install.sh (X11 and the about dialog)

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        target = args[0] if args else None
        win = self.props.active_window or EcozWindow(self)
        if target == "pair":
            win.show_page("settings").show_pairing()
        elif target in PAGES:
            win.show_page(target)
        elif win._current is None:
            win.show_page("home")
        win.present()
        return 0
