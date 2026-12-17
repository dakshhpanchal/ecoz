"""Share a saved Wi-Fi network with the phone: pick one, confirm, and the phone asks before saving it."""
from gi.repository import Adw, Gtk

from . import client
from .common import escape


def share_dialog(window):
    """List the laptop's saved Wi-Fi networks; Share on one sends it to the phone."""
    import penger_wifi

    def listed(networks):
        if isinstance(networks, Exception):
            return window.toast(f"Couldn't ask NetworkManager for saved networks: {networks}")
        if not networks:
            return window.toast("This laptop has no saved Wi-Fi networks.")
        dialog = Adw.AlertDialog(heading="Share Wi-Fi with your phone",
                                 body="The phone asks before saving the network. NetworkManager may ask for your "
                                      "password first.")
        dialog.add_response("close", "Close")
        dialog.set_close_response("close")
        rows = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        for network in networks:
            row = Adw.ActionRow(title=escape(network["ssid"]),
                                subtitle=escape(network["problem"] or ("Connected now" if network["active"] else "")))
            if not network["problem"]:
                button = Gtk.Button(label="Share", valign=Gtk.Align.CENTER)
                button.connect("clicked", lambda _b, n=network: (dialog.close(), share(n)))
                row.add_suffix(button)
            rows.append(row)
        scroller = Gtk.ScrolledWindow(child=rows, propagate_natural_height=True, max_content_height=360,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        dialog.set_extra_child(scroller)
        dialog.present(window)

    def share(network):
        def work():
            psk = penger_wifi.password(network)  # polkit may ask here
            return client.push("wifi", penger_wifi.payload(network, psk), timeout=10)

        def done(reply):
            if isinstance(reply, PermissionError):
                return window.toast(f"Couldn't get the password: {reply}")
            if isinstance(reply, Exception):
                return window.toast("The Penger service isn't running.")
            if "error" in reply:
                return window.toast(reply["error"])
            window.toast(f"Sent {network['ssid']}: tap Save on the phone" if reply.get("status") == "delivered"
                         else "Phone isn't connected, so nothing was sent")

        client.run_async(work, done)

    client.run_async(penger_wifi.saved_networks, listed)
