"""Notes: notes and to-do lists that sync with the phone whenever it is connected.

They are plain Markdown files in ~/Notes/ecoz, so they can also be edited in any editor. Changes
are saved as you type; the service tells the phone, which syncs within a few seconds.
"""
import time

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from .common import Page, escape, themed

SAVE_DELAY_MS = 700


def notes_module():
    import ecoz_notes  # the daemon folder is on sys.path
    return ecoz_notes


def preview(note):
    m = notes_module()
    if note["kind"] == "todo":
        items = m.parse_checklist(note["body"])
        done = sum(1 for d, _ in items if d)
        return f"{done} of {len(items)} done" if items else "Empty list"
    first = next((line.strip() for line in note["body"].splitlines() if line.strip()), "")
    return first[:80] or "Empty note"


class NotesPage(Page):
    title = "Notes"
    icon = "note-symbolic"

    def build(self):
        self._store = notes_module().NoteStore()
        self._notes = []
        self._open = None          # the note being edited: {"id", "title", "kind", "body"}
        self._save_timer = None
        self._signature = None
        self._loading = False

        # ---- left: the list --------------------------------------------------------------
        new_note = Gtk.Button(icon_name="document-new-symbolic", tooltip_text="New note")
        new_note.connect("clicked", lambda _b: self._create("note"))
        new_list = Gtk.Button(icon_name="view-list-symbolic", tooltip_text="New to-do list")
        new_list.connect("clicked", lambda _b: self._create("todo"))
        folder = Gtk.Button(icon_name="folder-open-symbolic", tooltip_text="Open the notes folder")
        folder.connect("clicked", self._open_folder)
        tools = Gtk.Box(spacing=6, margin_top=8, margin_bottom=8, margin_start=8, margin_end=8)
        tools.append(Gtk.Label(label="Notes", xalign=0, hexpand=True, css_classes=["heading"]))
        for b in (new_note, new_list, folder):
            b.add_css_class("flat")
            tools.append(b)
        self._list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self._list.connect("row-selected", self._picked)
        self._sync_label = Gtk.Label(xalign=0, wrap=True, css_classes=["caption", "dim-label"],
                                     margin_start=12, margin_end=12, margin_bottom=10, margin_top=6)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        left.append(tools)
        left.append(Gtk.ScrolledWindow(child=self._list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        left.append(self._sync_label)

        # ---- right: the editor -----------------------------------------------------------
        self._title = Gtk.Entry(placeholder_text="Title", css_classes=["title-2", "flat"], hexpand=True)
        self._title.connect("changed", self._edited)
        delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete", css_classes=["flat"],
                            valign=Gtk.Align.CENTER)
        delete.connect("clicked", self._confirm_delete)
        head = Gtk.Box(spacing=6, margin_top=12, margin_start=16, margin_end=12)
        head.append(self._title)
        head.append(delete)

        self._text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=16, right_margin=16,
                                  top_margin=8, bottom_margin=16, vexpand=True)
        self._text.get_buffer().connect("changed", self._edited)

        self._items = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self._new_item = Gtk.Entry(placeholder_text="Add an item and press Enter", margin_top=8)
        self._new_item.connect("activate", self._add_item)
        items_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=12, margin_bottom=16,
                            margin_start=16, margin_end=16)
        items_box.append(self._items)
        items_box.append(self._new_item)

        self._body = Gtk.Stack()
        self._body.add_named(Gtk.ScrolledWindow(child=self._text, vexpand=True), "note")
        self._body.add_named(Gtk.ScrolledWindow(child=items_box, vexpand=True,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "todo")
        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        editor.append(head)
        editor.append(self._body)

        pick = Adw.StatusPage(icon_name=themed("note-symbolic"), title="Notes and to-do lists",
                              description="They live on your laptop and your phone, can be edited on either, "
                                          "and sync when your phone connects. If both change the same note "
                                          "while apart, both versions are kept.")
        self._right = Gtk.Stack()
        self._right.add_named(pick, "pick")
        self._right.add_named(editor, "edit")

        self.widget = Gtk.Paned(start_child=left, end_child=self._right, position=280,
                                shrink_start_child=False, resize_start_child=False)

    # ---- loading -------------------------------------------------------------------------
    def shown(self):
        self._reload()

    def hidden(self):
        self._flush()

    def on_status(self, status):
        synced = (status or {}).get("notes_synced")
        if status is None:
            self._sync_label.set_label("The ecoz service isn't running, so nothing syncs.")
        elif synced:
            self._sync_label.set_label(f"Synced with your phone at {time.strftime('%H:%M', time.localtime(synced))}. "
                                       f"Changes sync while it is connected.")
        else:
            self._sync_label.set_label("Syncs when your phone connects.")
        if self.widget is not None and self._signature != self._current_signature():
            self._reload()

    def _current_signature(self):
        try:
            return tuple(sorted((p.name, p.stat().st_mtime_ns) for p in self._store.folder.glob("*.md")))
        except OSError:
            return None

    def _reload(self):
        if self._save_timer is not None:
            return  # an unsaved edit: reload after it is written
        try:
            self._notes = self._store.list()
        except OSError as e:
            return self.window.toast(f"Can't read the notes folder: {e}")
        self._signature = self._current_signature()
        keep = self._open["id"] if self._open else None
        self._list.handler_block_by_func(self._picked)
        self._list.remove_all()
        selected = None
        for note in self._notes:
            row = self._row(note)
            self._list.append(row)
            if note["id"] == keep:
                selected = row
        if selected:
            self._list.select_row(selected)
        self._list.handler_unblock_by_func(self._picked)
        if keep:
            fresh = next((n for n in self._notes if n["id"] == keep), None)
            if fresh is None:  # deleted elsewhere (on the phone, or in a file manager)
                self._open = None
                self._right.set_visible_child_name("pick")
            elif (fresh["title"], fresh["body"], fresh["kind"]) != (self._open["title"], self._open["body"],
                                                                   self._open["kind"]):
                self._load_editor(fresh)  # changed elsewhere while open and not being edited here

    def _row(self, note):
        icon = Gtk.Image(icon_name="view-list-symbolic" if note["kind"] == "todo" else "text-x-generic-symbolic")
        name = Gtk.Label(label=note["title"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
        line = Gtk.Label(label=preview(note), xalign=0, ellipsize=Pango.EllipsizeMode.END,
                         css_classes=["caption", "dim-label"])
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        texts.append(name)
        texts.append(line)
        box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        box.append(icon)
        box.append(texts)
        row = Gtk.ListBoxRow(child=box)
        row.note_id = note["id"]
        return row

    # ---- editing -------------------------------------------------------------------------
    def _picked(self, _list, row):
        if row is None:
            return
        self._flush()
        note = next((n for n in self._notes if n["id"] == row.note_id), None)
        if note:
            self._load_editor(note)

    def _load_editor(self, note):
        self._loading = True
        self._open = {k: note[k] for k in ("id", "title", "kind", "body")}
        self._title.set_text(note["title"])
        if note["kind"] == "todo":
            self._fill_items(notes_module().parse_checklist(note["body"]))
        else:
            self._text.get_buffer().set_text(note["body"])
        self._body.set_visible_child_name(note["kind"])
        self._right.set_visible_child_name("edit")
        self._loading = False

    def _fill_items(self, items):
        self._items.remove_all()
        for done, text in items:
            self._items.append(self._item_row(done, text))

    def _item_row(self, done, text):
        check = Gtk.CheckButton(active=done, valign=Gtk.Align.CENTER)
        entry = Gtk.Entry(text=text, hexpand=True, css_classes=["flat"])
        remove = Gtk.Button(icon_name="list-remove-symbolic", tooltip_text="Remove", css_classes=["flat", "circular"],
                            valign=Gtk.Align.CENTER)
        box = Gtk.Box(spacing=8, margin_top=4, margin_bottom=4, margin_start=10, margin_end=6)
        for w in (check, entry, remove):
            box.append(w)
        row = Gtk.ListBoxRow(child=box, activatable=False)
        row.check, row.entry = check, entry
        check.connect("toggled", self._edited)
        entry.connect("changed", self._edited)
        remove.connect("clicked", lambda _b: (self._items.remove(row), self._edited()))
        return row

    def _add_item(self, entry):
        text = entry.get_text().strip()
        if not text:
            return
        self._items.append(self._item_row(False, text))
        entry.set_text("")
        self._edited()

    def _editor_body(self):
        if self._open["kind"] == "todo":
            items, row = [], self._items.get_first_child()
            while row is not None:
                text = row.entry.get_text().strip()
                if text:
                    items.append((row.check.get_active(), text))
                row = row.get_next_sibling()
            return notes_module().checklist_body(items)
        buffer = self._text.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def _edited(self, *_):
        if self._loading or self._open is None:
            return
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add(SAVE_DELAY_MS, self._save)

    def _save(self):
        self._save_timer = None
        if self._open is None:
            return False
        title, body = self._title.get_text().strip() or "Untitled", self._editor_body()
        try:
            self._store.save(self._open["id"], title, self._open["kind"], body)
        except OSError as e:
            self.window.toast(f"Couldn't save: {e}")
            return False
        self._open.update(title=title, body=body)
        self._reload()
        return False

    def _flush(self):
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
            self._save()

    def _create(self, kind):
        self._flush()
        title = "New list" if kind == "todo" else "New note"
        try:
            nid = self._store.save(None, title, kind, "")
        except OSError as e:
            return self.window.toast(f"Couldn't create it: {e}")
        self._open = {"id": nid, "title": title, "kind": kind, "body": ""}
        self._reload()
        fresh = next((n for n in self._notes if n["id"] == nid), self._open)
        self._load_editor(fresh)
        self._title.grab_focus()
        self._title.select_region(0, -1)

    def _confirm_delete(self, _button):
        if self._open is None:
            return
        dialog = Adw.AlertDialog(heading=f"Delete “{escape(self._open['title'])}”?",
                                 body="It is deleted on your phone too at the next sync, unless it was edited there.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: r == "delete" and self._delete())
        dialog.present(self.window)

    def _delete(self):
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
            self._save_timer = None
        nid, self._open = self._open["id"], None
        try:
            self._store.delete(nid)
        except OSError as e:
            self.window.toast(f"Couldn't delete it: {e}")
        self._right.set_visible_child_name("pick")
        self._reload()

    def _open_folder(self, _button):
        self._store.folder.mkdir(parents=True, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(self._store.folder))).launch(self.window, None, None)
