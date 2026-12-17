"""Photos: the phone's latest photos and screenshots as thumbnails. Click one for the full image, then
copy it, save it to Pictures or drag it out.

Thumbnails are asked for only while this page is on screen, and kept in memory only.
"""
import base64
import shutil
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import client
from .common import Page, escape

THUMB = 150


def ask(body, timeout=30):
    """One request to the service's /v1/photos (the service asks the phone)."""
    try:
        code, reply = client.request("POST", "/v1/photos", body, timeout=timeout)
    except client.ServiceDown:
        return {"ok": False, "error": "The Penger service isn't running."}
    return reply if code == 200 else {"ok": False, "error": reply.get("error", "The service refused that.")}


def pictures_dir():
    found = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(found or Path.home() / "Pictures") / "Phone"


def texture(b64):
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(base64.b64decode(b64)))
    except (GLib.Error, ValueError):
        return None


class PhotosPage(Page):
    title = "Photos"
    icon = "image-x-generic-symbolic"

    def build(self):
        self._version = None
        self._loading = False
        self._fetched = {}      # photo id -> local path of the full image (the service's cache)
        self._current = None    # the photo shown large: {"id", "name", ...}

        self._actions = Gtk.Box(spacing=8, margin_top=10, margin_bottom=6, margin_start=14, margin_end=14)
        for label, mode, tip in (("Take Photo", "photo", "Opens the camera on your phone; the photo lands here"),
                                 ("Scan Document", "scan", "Photograph a page with your phone; it is straightened "
                                                           "here and copied")):
            button = Gtk.Button(label=label, tooltip_text=tip)
            button.connect("clicked", lambda _b, m=mode: self._camera(m))
            self._actions.append(button)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh", halign=Gtk.Align.END,
                             hexpand=True)
        refresh.connect("clicked", lambda _b: self._load())
        self._actions.append(refresh)

        self._grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True,
                                 homogeneous=True, min_children_per_line=2, max_children_per_line=12,
                                 row_spacing=6, column_spacing=6, valign=Gtk.Align.START,
                                 margin_start=14, margin_end=14, margin_bottom=14)
        self._grid.connect("child-activated", self._picked)
        self._state = Adw.StatusPage(icon_name="image-x-generic-symbolic", vexpand=True)
        self._spinner = Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, width_request=32,
                                    height_request=32)
        self._list_stack = Gtk.Stack()
        self._list_stack.add_named(Gtk.ScrolledWindow(child=self._grid, vexpand=True), "grid")
        self._list_stack.add_named(self._state, "state")
        self._list_stack.add_named(self._spinner, "loading")
        grid_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        grid_page.append(self._actions)
        grid_page.append(self._list_stack)

        # ---- one photo, large ------------------------------------------------------
        back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="All photos")
        back.connect("clicked", lambda _b: self._stack.set_visible_child_name("grid"))
        self._name = Gtk.Label(xalign=0, hexpand=True, ellipsize=3, css_classes=["heading"])
        self._copy = Gtk.Button(label="Copy", sensitive=False)
        self._copy.connect("clicked", self._copy_photo)
        self._save = Gtk.Button(label="Save to Pictures", sensitive=False, css_classes=["suggested-action"])
        self._save.connect("clicked", self._save_photo)
        bar = Gtk.Box(spacing=8, margin_top=10, margin_bottom=6, margin_start=14, margin_end=14)
        for w in (back, self._name, self._copy, self._save):
            bar.append(w)
        self._picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, vexpand=True, hexpand=True,
                                    tooltip_text="Drag into a folder or another app to use it there")
        drag = Gtk.DragSource(actions=Gdk.DragAction.COPY)
        drag.connect("prepare", self._drag_prepare)
        self._picture.add_controller(drag)
        self._wait = Gtk.Label(label="Fetching the full photo from your phone…", css_classes=["dim-label"],
                               vexpand=True)
        self._photo_stack = Gtk.Stack()
        self._photo_stack.add_named(self._picture, "picture")
        self._photo_stack.add_named(self._wait, "wait")
        photo_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        photo_page.append(bar)
        photo_page.append(self._photo_stack)

        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self._stack.add_named(grid_page, "grid")
        self._stack.add_named(photo_page, "photo")
        self.widget = self._stack

    def _camera(self, mode):
        """Ask the phone to open its camera; the picture comes back on its own (see penger_camera)."""
        def work():
            try:
                code, reply = client.request("POST", "/v1/camera", {"mode": mode}, timeout=5)
            except client.ServiceDown:
                return "The Penger service isn't running."
            if code != 200:
                return reply.get("error", "The service refused that.")
            if reply.get("status") != "delivered":
                return "Phone isn't connected."
            return "Tap the notification on your phone to open its camera."

        client.run_async(work, lambda message: self.window.toast(str(message)))

    # ---- the list -------------------------------------------------------------------
    def shown(self):
        self._load()

    def on_status(self, status):
        version = (status or {}).get("photos_version")
        if version != self._version:
            first = self._version is None
            self._version = version
            if not first and self.window._current is self and self._stack.get_visible_child_name() == "grid":
                self._load()

    def _load(self):
        if self._loading:
            return
        self._loading = True
        if self._grid.get_first_child() is None:
            self._list_stack.set_visible_child_name("loading")
        client.run_async(lambda: ask({"op": "list"}), self._show_list)

    def _show_list(self, reply):
        self._loading = False
        if isinstance(reply, Exception) or not reply.get("ok"):
            error = "Couldn't reach the service." if isinstance(reply, Exception) else reply.get("error", "")
            return self._show_state("No photos", error)
        while (child := self._grid.get_first_child()) is not None:
            self._grid.remove(child)
        photos = reply.get("photos", [])
        if not photos:
            return self._show_state("No photos yet", "Take one, and the newest photos and screenshots land here.")
        for photo in photos:
            self._grid.append(self._tile(photo))
        self._list_stack.set_visible_child_name("grid")

    def _show_state(self, title, description):
        self._state.set_title(escape(title))
        self._state.set_description(escape(description or ""))
        self._list_stack.set_visible_child_name("state")

    def _tile(self, photo):
        picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, width_request=THUMB, height_request=THUMB,
                              css_classes=["card"], overflow=Gtk.Overflow.HIDDEN,
                              tooltip_text=photo["name"] + (f"\n{photo['folder']}" if photo["folder"] else ""))
        tex = texture(photo.get("thumb", ""))
        if tex is not None:
            picture.set_paintable(tex)
        child = Gtk.FlowBoxChild(child=picture)
        child.photo = photo
        return child

    # ---- one photo --------------------------------------------------------------------
    def _picked(self, _grid, child):
        photo = child.photo
        self._current = photo
        self._name.set_label(photo["name"] or "Photo")
        tex = texture(photo.get("thumb", ""))
        self._picture.set_paintable(tex)
        self._stack.set_visible_child_name("photo")
        if photo["id"] in self._fetched:
            return self._show_full(photo["id"], {"ok": True, "path": self._fetched[photo["id"]]})
        self._copy.set_sensitive(False)
        self._save.set_sensitive(False)
        self._photo_stack.set_visible_child_name("wait")
        client.run_async(lambda: ask({"op": "full", "id": photo["id"]}, timeout=130),
                         lambda reply, i=photo["id"]: self._show_full(i, reply))

    def _show_full(self, photo_id, reply):
        if self._current is None or self._current["id"] != photo_id:
            return
        self._photo_stack.set_visible_child_name("picture")
        if isinstance(reply, Exception) or not reply.get("ok"):
            return self.window.toast(reply.get("error", "The photo didn't arrive.") if isinstance(reply, dict)
                                     else "Couldn't reach the service.")
        self._fetched[photo_id] = reply["path"]
        try:
            self._picture.set_paintable(Gdk.Texture.new_from_filename(reply["path"]))
        except GLib.Error:  # a format GTK can't show (HEIC without its loader): still copy- and saveable
            pass
        self._copy.set_sensitive(True)
        self._save.set_sensitive(True)

    def _path(self):
        return self._fetched.get(self._current["id"]) if self._current else None

    def _drag_prepare(self, _source, _x, _y):
        path = self._path()
        return Gdk.ContentProvider.new_for_value(Gio.File.new_for_path(path)) if path else None

    def _copy_photo(self, _button):
        path = self._path()

        def done(reply):
            if isinstance(reply, Exception) or not reply.get("ok"):
                return self.window.toast(reply.get("error", "Couldn't copy it.") if isinstance(reply, dict)
                                         else "Couldn't reach the service.")
            self.window.toast("Photo copied")

        client.run_async(lambda: ask({"op": "copy", "path": path}, timeout=70), done)

    def _save_photo(self, _button):
        path = self._path()

        def work():
            folder = pictures_dir()
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / Path(path).name
            n = 1
            while target.exists():
                target = folder / f"{Path(path).stem} ({n}){Path(path).suffix}"
                n += 1
            shutil.copyfile(path, target)
            return target

        def done(result):
            if isinstance(result, Exception):
                return self.window.toast(f"Couldn't save it: {result}")
            self.window.toast(f"Saved to {result.parent.name}/{result.name}")

        client.run_async(work, done)
