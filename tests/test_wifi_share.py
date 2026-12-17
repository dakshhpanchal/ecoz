"""Sharing a saved Wi-Fi network: what NetworkManager knows, what may go to the phone, and who may send it."""
import json
import sys
import unittest
from pathlib import Path

DAEMON = Path(__file__).resolve().parent.parent / "daemon"
sys.path.insert(0, str(DAEMON))

import penger_wifi


def wifi(ssid, key_mgmt=None, timestamp=0, hidden=False, mode="infrastructure"):
    settings = {"connection": {"type": "802-11-wireless", "timestamp": timestamp},
                "802-11-wireless": {"ssid": list(ssid.encode()), "mode": mode, "hidden": hidden}}
    if key_mgmt:
        settings["802-11-wireless-security"] = {"key-mgmt": key_mgmt}
    return settings


class FakeNM:
    def __init__(self, connections, active=(), secrets=None, refuse=False):
        self.connections, self.active, self.secrets, self.refuse = connections, active, secrets or {}, refuse
        self.calls = []

    def __call__(self, path, iface, method, args=None, reply=None, timeout=5000, interactive=False):
        self.calls.append((path, method, interactive))
        if method == "ListConnections":
            return (list(self.connections),)
        if method == "GetSettings":
            return (self.connections[path],)
        if method == "Get" and args[1][1] == "ActiveConnections":
            return ([f"/active{i}" for i, _ in enumerate(self.active)],)
        if method == "Get":
            return (self.active[int(path[len("/active"):])],)
        if method == "GetSecrets":
            if self.refuse:
                raise RuntimeError("GDBus.Error:org.freedesktop.NetworkManager.PermissionDenied: Not authorized")
            return ({"802-11-wireless-security": {"psk": self.secrets[path]}},)
        raise AssertionError(method)


class TestSavedNetworks(unittest.TestCase):
    def setUp(self):
        self.nm = FakeNM({
            "/c/home": wifi("Home", "wpa-psk", timestamp=100),
            "/c/cafe": wifi("Cafe", timestamp=300),
            "/c/new": wifi("Flat", "sae", timestamp=200, hidden=True),
            "/c/work": wifi("Work", "wpa-eap", timestamp=50),
            "/c/old": wifi("Old", "none", timestamp=10),
            "/c/eth": {"connection": {"type": "802-3-ethernet"}},
            "/c/ap": wifi("MyHotspot", "wpa-psk", mode="ap"),
            "/c/home2": wifi("Home", "wpa-psk", timestamp=1),
        }, active=["/c/home"], secrets={"/c/home": "correct horse", "/c/new": "battery staple"})

    def test_lists_wifi_only_current_first_then_recent(self):
        networks = penger_wifi.saved_networks(self.nm)
        self.assertEqual([n["ssid"] for n in networks], ["Home", "Cafe", "Flat", "Work", "Old"])
        self.assertTrue(networks[0]["active"])
        by_name = {n["ssid"]: n for n in networks}
        self.assertEqual(by_name["Home"]["path"], "/c/home")  # the duplicate kept is the one in use
        self.assertEqual((by_name["Cafe"]["security"], by_name["Flat"]["security"]), ("open", "sae"))
        self.assertTrue(by_name["Flat"]["hidden"])
        self.assertIn("enterprise", by_name["Work"]["problem"])
        self.assertIn("WEP", by_name["Old"]["problem"])

    def test_find_by_name_or_current(self):
        networks = penger_wifi.saved_networks(self.nm)
        self.assertEqual(penger_wifi.find(networks)["ssid"], "Home")
        self.assertEqual(penger_wifi.find(networks, "Flat")["ssid"], "Flat")
        self.assertIsNone(penger_wifi.find(networks, "Nope"))

    def test_password_asks_nm_interactively(self):
        network = penger_wifi.find(penger_wifi.saved_networks(self.nm), "Flat")
        self.assertEqual(penger_wifi.password(network, self.nm), "battery staple")
        self.assertIn(("/c/new", "GetSecrets", True), self.nm.calls)  # polkit may prompt

    def test_open_network_needs_no_password(self):
        network = penger_wifi.find(penger_wifi.saved_networks(self.nm), "Cafe")
        self.assertIsNone(penger_wifi.password(network, self.nm))
        self.assertNotIn("GetSecrets", [c[1] for c in self.nm.calls])

    def test_refusal_becomes_permission_error(self):
        self.nm.refuse = True
        network = penger_wifi.find(penger_wifi.saved_networks(self.nm), "Home")
        with self.assertRaises(PermissionError) as raised:
            penger_wifi.password(network, self.nm)
        self.assertEqual(str(raised.exception), "Not authorized")


class TestPayload(unittest.TestCase):
    def test_payload_passes_the_check(self):
        network = {"ssid": "Home", "security": "wpa", "hidden": False}
        value = penger_wifi.payload(network, "correct horse")
        self.assertIsNone(penger_wifi.check(value))
        self.assertEqual(json.loads(value)["password"], "correct horse")
        self.assertIsNone(penger_wifi.check(penger_wifi.payload({"ssid": "Cafe", "security": "open", "hidden": False}, None)))

    def test_check_refuses_bad_networks(self):
        for bad in ({"ssid": "", "security": "open"}, {"ssid": "x" * 33, "security": "open"},
                    {"ssid": "Home", "security": "wep", "password": "12345678"},
                    {"ssid": "Home", "security": "wpa", "password": "short"},
                    {"ssid": "Home", "security": "wpa"},
                    {"ssid": "Cafe", "security": "open", "password": "12345678"}):
            self.assertIsNotNone(penger_wifi.check(json.dumps(bad)), bad)
        self.assertIsNotNone(penger_wifi.check("not json"))
        self.assertIsNone(penger_wifi.check(json.dumps({"ssid": "Home", "security": "sae", "password": "a" * 64})))

    def test_phone_answer(self):
        self.assertEqual(penger_wifi.result_message(json.dumps({"ssid": "Home", "saved": True})),
                         ("Phone saved Wi-Fi", "Home"))
        self.assertIsNone(penger_wifi.result_message("{}"))


class TestServiceRules(unittest.TestCase):
    def test_wifi_is_only_pushed_by_the_laptop_and_checked(self):
        import penger_daemon
        good = penger_wifi.payload({"ssid": "Home", "security": "wpa", "hidden": False}, "correct horse")
        push = ("url", "text", "pull", "clip", "ring", "notif-action", "files", "call", "wifi")
        self.assertIsNone(penger_daemon.check_item("wifi", good, push))
        self.assertEqual(penger_daemon.check_item("wifi", good, ("url", "text", "clip", "code", "wifi-result")),
                         "unknown type")  # the phone can't send the laptop a network
        self.assertIsNotNone(penger_daemon.check_item("wifi", json.dumps({"ssid": "Home", "security": "wpa"}), push))
        source = (DAEMON / "penger_daemon.py").read_text()
        self.assertIn('"Wi-Fi sharing is local only"', source)


if __name__ == "__main__":
    unittest.main()
