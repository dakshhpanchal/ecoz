"""Tests for the Wayland idle monitor (ext-idle-notify-v1), against a fake compositor.

The fake speaks the real Wayland wire format over a Unix socket, so these tests check the bytes the
monitor sends (registry, binds, get_input_idle_notification) and how it reads idled / resumed.
"""
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

from desktop import wayland_idle


def _string(text):
    raw = text.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _message(obj, opcode, payload=b""):
    return struct.pack("<II", obj, ((8 + len(payload)) << 16) | opcode) + payload


class FakeCompositor:
    """Just enough of a compositor: a registry with a seat and (optionally) the idle notifier."""

    def __init__(self, runtime_dir, notifier_version=2):
        self.path = os.path.join(runtime_dir, "wayland-test")
        self.notifier_version = notifier_version
        self.requests = []          # (object id, opcode, payload) as received
        self.notification_id = None
        self.ready = threading.Event()
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.path)
        self._server.listen(1)
        self._conn = None
        threading.Thread(target=self._run, daemon=True).start()

    def _recv_exact(self, n):
        data = b""
        while len(data) < n:
            chunk = self._conn.recv(n - len(data))
            if not chunk:
                raise EOFError
            data += chunk
        return data

    def _run(self):
        self._conn, _ = self._server.accept()
        try:
            while True:
                obj, word = struct.unpack("<II", self._recv_exact(8))
                size, opcode = word >> 16, word & 0xFFFF
                payload = self._recv_exact(size - 8)
                self.requests.append((obj, opcode, payload))
                self._handle(obj, opcode, payload)
        except (EOFError, OSError):
            pass

    def _handle(self, obj, opcode, payload):
        if obj == 1 and opcode == 1:  # wl_display.get_registry(new_id)
            registry = struct.unpack("<I", payload[:4])[0]
            globals_ = [(1, "wl_compositor", 6), (2, "wl_seat", 9)]
            if self.notifier_version:
                globals_.append((3, "ext_idle_notifier_v1", self.notifier_version))
            for name, interface, version in globals_:
                self._conn.sendall(_message(registry, 0, struct.pack("<I", name) + _string(interface)
                                            + struct.pack("<I", version)))
        elif obj == 1 and opcode == 0:  # wl_display.sync(new_id) -> wl_callback.done
            callback = struct.unpack("<I", payload[:4])[0]
            self._conn.sendall(_message(callback, 0, struct.pack("<I", 0)))
        elif opcode in (1, 2) and len(payload) == 12 and obj not in (1,):
            # ext_idle_notifier_v1.get_(input_)idle_notification(new_id, timeout, seat)
            self.notification_id = struct.unpack("<I", payload[:4])[0]
            self.ready.set()

    def send(self, opcode):
        self._conn.sendall(_message(self.notification_id, opcode))

    def close(self):
        if self._conn:
            try:
                self._conn.shutdown(socket.SHUT_RDWR)  # close() alone sends nothing while our reader blocks
            except OSError:
                pass
            self._conn.close()
        self._server.close()


class TestWaylandIdleMonitor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.runtime = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _monitor(self, fake):
        env = {"XDG_RUNTIME_DIR": self.runtime, "WAYLAND_DISPLAY": "wayland-test"}
        monitor = wayland_idle.IdleMonitor(env=env, timeout_ms=1000)
        self.addCleanup(monitor.close)
        self.addCleanup(fake.close)
        return monitor

    def _wait(self, predicate, seconds=2.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def test_asks_for_input_idle_notification_on_v2(self):
        fake = FakeCompositor(self.runtime, notifier_version=2)
        monitor = self._monitor(fake)
        self.assertTrue(monitor.start())
        self.assertTrue(fake.ready.wait(2))
        binds = [(o, op, p) for o, op, p in fake.requests if op == 0 and o == 2]  # registry is object 2
        interfaces = {p[8:8 + struct.unpack("<I", p[4:8])[0] - 1].decode() for _, _, p in binds}
        self.assertEqual(interfaces, {"wl_seat", "ext_idle_notifier_v1"})
        notifier_requests = [op for o, op, p in fake.requests if len(p) == 12 and o not in (1, 2)]
        self.assertEqual(notifier_requests, [2])  # get_input_idle_notification: ignores video inhibitors
        timeout = struct.unpack("<I", [p for o, op, p in fake.requests if len(p) == 12 and o not in (1, 2)][0][4:8])[0]
        self.assertEqual(timeout, 1000)

    def test_falls_back_to_idle_notification_on_v1(self):
        fake = FakeCompositor(self.runtime, notifier_version=1)
        monitor = self._monitor(fake)
        self.assertTrue(monitor.start())
        self.assertTrue(fake.ready.wait(2))
        notifier_requests = [op for o, op, p in fake.requests if len(p) == 12 and o not in (1, 2)]
        self.assertEqual(notifier_requests, [1])

    def test_active_until_idled_then_counts_up_then_resets_on_input(self):
        fake = FakeCompositor(self.runtime)
        monitor = self._monitor(fake)
        self.assertTrue(monitor.start())
        self.assertTrue(fake.ready.wait(2))
        self.assertEqual(monitor.idle_seconds(), 0.0)  # no idled yet: input within the last second

        fake.send(0)  # idled: no input for timeout_ms
        self.assertTrue(self._wait(lambda: monitor.idle_seconds() >= 1.0))
        first = monitor.idle_seconds()
        time.sleep(0.2)
        self.assertGreater(monitor.idle_seconds(), first)  # keeps counting while idle

        fake.send(1)  # resumed: the user touched something
        self.assertTrue(self._wait(lambda: monitor.idle_seconds() == 0.0))

    def test_unavailable_without_idle_protocol(self):
        fake = FakeCompositor(self.runtime, notifier_version=0)
        monitor = self._monitor(fake)
        self.assertFalse(monitor.start())
        self.assertIsNone(monitor.idle_seconds())

    def test_unavailable_without_socket(self):
        monitor = wayland_idle.IdleMonitor(env={"XDG_RUNTIME_DIR": self.runtime, "WAYLAND_DISPLAY": "nope"})
        self.assertFalse(monitor.start())
        self.assertIsNone(monitor.idle_seconds())

    def test_compositor_gone_means_unknown_not_active(self):
        fake = FakeCompositor(self.runtime)
        monitor = self._monitor(fake)
        self.assertTrue(monitor.start())
        self.assertTrue(fake.ready.wait(2))
        fake.close()
        self.assertTrue(self._wait(lambda: monitor.idle_seconds() is None))


if __name__ == "__main__":
    unittest.main()
