"""Files: drop files on the window to send them to the phone; see recent transfers both ways."""
import json
import os
import subprocess
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import client
from .common import CONF, Page, ago, escape, flag_row, human_size

STATES = {"waiting": "Waiting for the phone", "receiving": "Receiving…", "done": "Done",
          "failed": "Failed", "declined": "Declined"}


RECEIVE_DIR_FILE = CONF / "receive-dir"  # the folder the user chose; absent = Downloads/phone


def chosen_receive_dir():
    """The folder the user picked, or None (same rule as the service's receive_dir)."""
    try:
        chosen = RECEIVE_DIR_FILE.read_text().strip()
    except OSError:
        return None
    path = Path(chosen).expanduser() if chosen else None
    return path if path and path.is_absolute() else None


def receive_dir():
    """Where files from the phone land: the user's choice, else Downloads/phone (as the service decides)."""
    override = os.environ.get("ECOZ_RECEIVE_DIR")
    if override:
        return Path(override)
    if chosen_receive_dir():
        return chosen_receive_dir()
    try:
        found = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        found = ""
    downloads = Path(found) if found and found != str(Path.home()) else Path.home() / "Downloads"
    return downloads / "phone"


def sendable(paths):
    """Splits dropped paths into files to send and reasons for the rest (folders aren't supported)."""
    files, problems = [], []
    for raw in paths:
        path = os.path.abspath(raw)
        name = os.path.basename(path) or path
        if os.path.isdir(path):
            problems.append(f"{name}: folders can't be sent yet")
        elif not os.path.isfile(path):
            problems.append(f"{name}: not a file")
        else:
            files.append(path)
    return files, problems


class FilesPage(Page):
    title = "Files"
    icon = "folder-symbolic"

    def build(self):
        self._shown_transfers = None

        icon = Gtk.Image(icon_name="document-send-symbolic", pixel_size=48, css_classes=["dim-label"])
        label = Gtk.Label(label="Drop files here to send them to your phone", css_classes=["title-3"], wrap=True,
                          justify=Gtk.Justification.CENTER)
        hint = Gtk.Label(label="Your phone asks before saving them, unless you turned that off on the phone.",
                         css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        choose = Gtk.Button(label="Choose Files…", halign=Gtk.Align.CENTER, css_classes=["pill"])
        choose.connect("clicked", self._choose)
        self._drop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["card", "drop-zone"],
                             margin_top=6, margin_bottom=6)
        for w in (icon, label, hint, choose):
            self._drop.append(w)
        for w in (icon,):
            w.set_margin_top(28)
        choose.set_margin_bottom(28)

        received = Adw.PreferencesGroup(title="From your phone")
        self._confirm = flag_row("Ask before accepting files",
                                 "A notification with Accept and Decline appears before anything is saved.",
                                 "confirm-incoming-off", on_when_present=False)
        received.add(self._confirm)
        self._open_row = open_row = Adw.ActionRow(title="Received files", subtitle=escape(str(receive_dir())),
                                                  activatable=True)
        self._reset_folder = Gtk.Button(label="Reset", valign=Gtk.Align.CENTER, css_classes=["flat"],
                                        tooltip_text="Save in Downloads/phone again",
                                        visible=chosen_receive_dir() is not None)
        self._reset_folder.connect("clicked", self._folder_reset)
        change = Gtk.Button(label="Change…", valign=Gtk.Align.CENTER, tooltip_text="Choose where files are saved")
        change.connect("clicked", self._folder_choose)
        open_row.add_suffix(self._reset_folder)
        open_row.add_suffix(change)
        open_row.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
        open_row.connect("activated", self._open_received)
        received.add(open_row)

        self._history = Adw.PreferencesGroup(title="Recent transfers")
        self._empty = Adw.ActionRow(title="No files yet", subtitle="Drop a file on this window and it flies off to your phone.")
        self._history.add(self._empty)
        self._rows = []

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        group.add(self._drop)
        page.add(group)
        page.add(received)
        page.add(self._history)

        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        target.connect("drop", self._dropped)
        target.connect("enter", lambda *_: self._drop.add_css_class("drop-hover") or Gdk.DragAction.COPY)
        target.connect("leave", lambda *_: self._drop.remove_css_class("drop-hover"))
        page.add_controller(target)
        self.widget = page

    def shown(self):
        self._confirm.refresh()
        self._folder_changed()  # `ecoz folder` may have changed it

    # ---- sending -------------------------------------------------------------------
    def _dropped(self, _target, value, _x, _y):
        self._drop.remove_css_class("drop-hover")
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        self.send(paths)
        return True

    def _choose(self, _button):
        dialog = Gtk.FileDialog(title="Send to Phone", modal=True)

        def picked(dlg, result):
            try:
                files = dlg.open_multiple_finish(result)
            except GLib.Error:
                return  # cancelled
            self.send([f.get_path() for f in files if f.get_path()])

        dialog.open_multiple(self.window, None, picked)

    def send(self, paths):
        files, problems = sendable(paths)
        for problem in problems:
            self.window.toast(problem)
        if not files:
            return

        def done(reply):
            if isinstance(reply, Exception):
                return self.window.toast("The ecoz service isn't running.")
            if "error" in reply:
                return self.window.toast(reply["error"])
            count = len(reply.get("files", []))
            what = "1 file" if count == 1 else f"{count} files"
            self.window.toast(f"Offered {what} to the phone" if reply.get("status") == "delivered"
                              else f"Phone not connected: it will be asked about {what} when it is")
            self.window.refresh_status()

        client.run_async(lambda: client.push("files", json.dumps(files), timeout=10), done)

    def _folder_choose(self, _button):
        dialog = Gtk.FileDialog(title="Save files from the phone in")
        dialog.set_initial_folder(Gio.File.new_for_path(str(receive_dir())) if receive_dir().is_dir() else None)

        def done(dlg, result):
            try:
                folder = dlg.select_folder_finish(result)
            except GLib.Error:
                return  # cancelled
            CONF.mkdir(parents=True, exist_ok=True)
            RECEIVE_DIR_FILE.write_text(folder.get_path())
            self._folder_changed()

        dialog.select_folder(self.window, None, done)

    def _folder_reset(self, _button):
        RECEIVE_DIR_FILE.unlink(missing_ok=True)
        self._folder_changed()

    def _folder_changed(self):
        self._open_row.set_subtitle(escape(str(receive_dir())))
        self._reset_folder.set_visible(chosen_receive_dir() is not None)

    def _open_received(self, _row):
        folder = receive_dir()
        folder.mkdir(parents=True, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(folder))).launch(self.window, None, None)

    # ---- history -------------------------------------------------------------------
    def on_status(self, status):
        transfers = (status or {}).get("transfers") or []
        signature = json.dumps(transfers, sort_keys=True)
        if signature == self._shown_transfers:
            return
        self._shown_transfers = signature
        for row in self._rows:
            self._history.remove(row)
        self._rows = []
        self._empty.set_visible(not transfers)
        for t in transfers:
            to_phone = t["direction"] == "to-phone"
            row = Adw.ActionRow(
                title=escape(t["name"]),
                subtitle=escape(f"{'To phone' if to_phone else 'From phone'} · {human_size(t['size'])} · "
                                f"{STATES.get(t['state'], t['state'])} · {ago(t['time'])}"))
            row.add_prefix(Gtk.Image(icon_name="go-up-symbolic" if to_phone else "go-down-symbolic"))
            self._history.add(row)
            self._rows.append(row)
