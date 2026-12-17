"""How long since the user last touched the keyboard or mouse, on a Wayland session.

KWin answers org.freedesktop.ScreenSaver.GetSessionIdleTime with "not supported" on Wayland: a
Wayland compositor only tells idle time to its own clients, through the ext-idle-notify-v1 protocol.
This is a minimal Wayland client for exactly that protocol, in pure Python (no new dependency).

It asks the compositor for a notification after TIMEOUT_MS without input. "idled" means the user has
been away that long, "resumed" means they touched something. Between the two we count up, so the
answer is exact to within TIMEOUT_MS. When the compositor is unreachable the answer is None, never a
made-up 0: callers treat None as "unknown", and unlocking refuses on unknown.
"""
import os
import socket
import struct
import threading
import time

TIMEOUT_MS = 1000
RETRY_SECONDS = 30   # after a failed connection, wait this long before trying again

# object ids we allocate (the client side counts up from 2; 1 is always wl_display)
_DISPLAY, _REGISTRY, _SYNC, _SEAT, _NOTIFIER, _NOTIFICATION = 1, 2, 3, 4, 5, 6


def _string(text):
    raw = text.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _read_string(payload, offset):
    length = struct.unpack_from("<I", payload, offset)[0]
    text = payload[offset + 4:offset + 4 + length - 1].decode(errors="replace")
    return text, offset + 4 + length + (-length % 4)


def socket_path(env=None):
    env = os.environ if env is None else env
    display = env.get("WAYLAND_DISPLAY") or "wayland-0"  # libwayland's default too
    if os.path.isabs(display):
        return display
    runtime = env.get("XDG_RUNTIME_DIR")
    return os.path.join(runtime, display) if runtime else None


class IdleMonitor:
    """One connection to the compositor, read by a background thread."""

    def __init__(self, env=None, timeout_ms=TIMEOUT_MS):
        self._env = env
        self._timeout_ms = timeout_ms
        self._lock = threading.Lock()
        self._sock = None
        self._buffer = b""
        self._connected = False
        self._idle_since = None   # monotonic time the user went idle, or None while active

    # ---- the answer -------------------------------------------------------------------
    def idle_seconds(self):
        with self._lock:
            if not self._connected:
                return None
            if self._idle_since is None:
                return 0.0
            return max(0.0, time.monotonic() - self._idle_since)

    # ---- connecting -------------------------------------------------------------------
    def start(self):
        """Connects and subscribes. Returns False if this session can't tell idle time this way."""
        path = socket_path(self._env)
        if not path:
            return False
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(2)
        try:
            sock.connect(path)
            self._sock = sock
            globals_ = self._roundtrip_registry()
            seat, notifier = globals_.get("wl_seat"), globals_.get("ext_idle_notifier_v1")
            if seat is None or notifier is None:
                sock.close()
                return False
            self._bind(seat, "wl_seat", 1, _SEAT)
            notifier_version = min(notifier[1], 2)
            self._bind(notifier, "ext_idle_notifier_v1", notifier_version, _NOTIFIER)
            # v2 adds the input-only variant: it ignores idle inhibitors (a video playing), so the
            # answer is about the person, not about whether the screen should stay on.
            opcode = 2 if notifier_version >= 2 else 1
            self._send(_NOTIFIER, opcode, struct.pack("<III", _NOTIFICATION, self._timeout_ms, _SEAT))
        except (OSError, ValueError, struct.error):
            sock.close()
            return False
        sock.settimeout(None)
        with self._lock:
            self._connected = True
            self._idle_since = None
        threading.Thread(target=self._read_forever, daemon=True, name="wayland-idle").start()
        return True

    def close(self):
        with self._lock:
            self._connected = False
        if self._sock:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._sock.close()

    # ---- wire format ------------------------------------------------------------------
    def _send(self, obj, opcode, payload=b""):
        self._sock.sendall(struct.pack("<II", obj, ((8 + len(payload)) << 16) | opcode) + payload)

    def _next_message(self):
        while len(self._buffer) < 8 or len(self._buffer) < (struct.unpack_from("<I", self._buffer, 4)[0] >> 16):
            chunk = self._sock.recv(4096)
            if not chunk:
                raise OSError("compositor closed the connection")
            self._buffer += chunk
        obj, word = struct.unpack_from("<II", self._buffer)
        size = word >> 16
        if size < 8:
            raise ValueError("malformed Wayland message")
        payload, self._buffer = self._buffer[8:size], self._buffer[size:]
        return obj, word & 0xFFFF, payload

    def _roundtrip_registry(self):
        """{interface: (global name, version)} for every global the compositor advertises."""
        self._send(_DISPLAY, 1, struct.pack("<I", _REGISTRY))  # wl_display.get_registry
        self._send(_DISPLAY, 0, struct.pack("<I", _SYNC))      # wl_display.sync: done arrives after all globals
        found = {}
        while True:
            obj, opcode, payload = self._next_message()
            if obj == _REGISTRY and opcode == 0:  # wl_registry.global(name, interface, version)
                name = struct.unpack_from("<I", payload)[0]
                interface, offset = _read_string(payload, 4)
                found[interface] = (name, struct.unpack_from("<I", payload, offset)[0])
            elif obj == _SYNC and opcode == 0:
                return found
            elif obj == _DISPLAY and opcode == 0:  # wl_display.error
                raise ValueError("compositor reported an error")

    def _bind(self, advertised, interface, version, new_id):
        name = advertised[0]
        self._send(_REGISTRY, 0, struct.pack("<I", name) + _string(interface) + struct.pack("<II", version, new_id))

    def _read_forever(self):
        try:
            while True:
                obj, opcode, _ = self._next_message()
                if obj == _NOTIFICATION:
                    with self._lock:
                        if opcode == 0:    # idled: nothing touched for timeout_ms
                            self._idle_since = time.monotonic() - self._timeout_ms / 1000
                        elif opcode == 1:  # resumed
                            self._idle_since = None
                elif obj == _DISPLAY and opcode == 0:
                    break
        except (OSError, ValueError, struct.error):
            pass
        with self._lock:
            self._connected = False


_shared = None
_shared_lock = threading.Lock()
_last_attempt = None


def idle_seconds():
    """Seconds since the last input on this Wayland session, or None if the compositor can't say."""
    global _shared, _last_attempt
    with _shared_lock:
        if _shared is None or _shared.idle_seconds() is None:
            now = time.monotonic()
            if _last_attempt is not None and now - _last_attempt < RETRY_SECONDS and _shared is None:
                return None
            _last_attempt = now
            monitor = IdleMonitor()
            _shared = monitor if monitor.start() else None
        return _shared.idle_seconds() if _shared else None
