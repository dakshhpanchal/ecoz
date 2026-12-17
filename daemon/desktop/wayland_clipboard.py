"""The Wayland clipboard through the data-control protocol, in pure Python (no new dependency).

wl-copy can offer only one MIME type, and Klipper's D-Bus API only plain text. A login code needs
two types at once: the text, plus "x-kde-passwordManagerHint: secret", which tells Klipper and other
clipboard managers to keep it out of their history. An image needs "image/png". Both are possible
with ext-data-control-v1 (KWin, recent wlroots compositors) or its older wlroots twin
zwlr-data-control-v1, which let a client without a window own and read the clipboard.

Owning the clipboard means serving each paste: Offer keeps a connection and one thread only while it
is the clipboard's owner, and both end as soon as anything else is copied (the "cancelled" event).
Reading (clipboard_types, read) is a short connection made only when the clipboard has just changed.
GNOME's compositor offers neither protocol; there every function here reports "unavailable".
"""
import array
import os
import select
import socket
import struct
import threading

from .wayland_idle import _read_string, _string, socket_path

PROTOCOLS = ("ext_data_control_manager_v1", "zwlr_data_control_manager_v1")
TEXT_TYPES = ("text/plain;charset=utf-8", "text/plain", "UTF8_STRING", "STRING", "TEXT")
SECRET_HINT = "x-kde-passwordManagerHint"
MAX_FDS = 28

# object ids we allocate; 1 is always wl_display
# (the compositor insists new ids come strictly in sequence, so later ones come from new_id())
_DISPLAY, _REGISTRY, _SYNC, _SEAT, _MANAGER, _DEVICE = 1, 2, 3, 4, 5, 6
_FIRST_SERVER_ID = 0xFF000000


class Unavailable(Exception):
    """This session has no data-control protocol (GNOME, X11, or no compositor at all)."""


class _Connection:
    """One Wayland connection with the data-control device bound. Messages may carry file descriptors."""

    def __init__(self, env=None):
        path = socket_path(env)
        if not path or not os.path.exists(path):
            raise Unavailable("no Wayland socket")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self._buffer = b""
        self._fds = []
        self._last_id = _DEVICE
        try:
            self.sock.connect(path)
            found = self._registry()
            protocol = next((p for p in PROTOCOLS if p in found), None)
            if protocol is None or "wl_seat" not in found:
                raise Unavailable("the compositor offers no data-control protocol")
            self._bind(found["wl_seat"][0], "wl_seat", 1, _SEAT)
            self._bind(found[protocol][0], protocol, 1, _MANAGER)
            self.send(_MANAGER, 1, struct.pack("<II", _DEVICE, _SEAT))  # get_data_device(id, seat)
        except (OSError, ValueError, struct.error) as e:
            self.close()
            raise Unavailable(str(e)) from e
        except Unavailable:
            self.close()
            raise

    def close(self):
        for fd in self._fds:
            os.close(fd)
        self._fds = []
        try:
            self.sock.close()
        except OSError:
            pass

    def send(self, obj, opcode, payload=b"", fd=None):
        message = struct.pack("<II", obj, ((8 + len(payload)) << 16) | opcode) + payload
        if fd is None:
            self.sock.sendall(message)
        else:
            self.sock.sendmsg([message], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))])

    def next_message(self):
        while len(self._buffer) < 8 or len(self._buffer) < (struct.unpack_from("<I", self._buffer, 4)[0] >> 16):
            fds = array.array("i")
            data, ancillary, _flags, _addr = self.sock.recvmsg(4096, socket.CMSG_SPACE(MAX_FDS * fds.itemsize))
            for level, kind, raw in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    fds.frombytes(raw[:len(raw) - len(raw) % fds.itemsize])
            self._fds.extend(fds)
            if not data:
                raise OSError("compositor closed the connection")
            self._buffer += data
        obj, word = struct.unpack_from("<II", self._buffer)
        size = word >> 16
        if size < 8:
            raise ValueError("malformed Wayland message")
        payload, self._buffer = self._buffer[8:size], self._buffer[size:]
        if obj == _DISPLAY and (word & 0xFFFF) == 0:
            raise ValueError("compositor reported an error")
        return obj, word & 0xFFFF, payload

    def new_id(self):
        self._last_id += 1
        return self._last_id

    def take_fd(self):
        """The file descriptor that came with the message just read (fds arrive in message order)."""
        if not self._fds:
            raise ValueError("expected a file descriptor")
        return self._fds.pop(0)

    def _registry(self):
        self.send(_DISPLAY, 1, struct.pack("<I", _REGISTRY))  # wl_display.get_registry
        self.send(_DISPLAY, 0, struct.pack("<I", _SYNC))      # wl_display.sync
        found = {}
        while True:
            obj, opcode, payload = self.next_message()
            if obj == _REGISTRY and opcode == 0:
                name = struct.unpack_from("<I", payload)[0]
                interface, offset = _read_string(payload, 4)
                found[interface] = (name, struct.unpack_from("<I", payload, offset)[0])
            elif obj == _SYNC and opcode == 0:
                return found

    def _bind(self, name, interface, version, new_id):
        self.send(_REGISTRY, 0, struct.pack("<I", name) + _string(interface) + struct.pack("<II", version, new_id))

    def current_offer(self):
        """(offer id, [mime types]) of the clipboard right now, or (None, []) when it is empty."""
        sync = self.new_id()
        self.send(_DISPLAY, 0, struct.pack("<I", sync))  # done arrives after the device's first events
        types, selection = {}, None
        while True:
            obj, opcode, payload = self.next_message()
            if obj == _DEVICE and opcode == 0:      # data_offer(new id)
                types[struct.unpack_from("<I", payload)[0]] = []
            elif obj == _DEVICE and opcode == 1:    # selection(offer or null)
                selection = struct.unpack_from("<I", payload)[0] or None
            elif obj in types and opcode == 0:      # offer.offer(mime type)
                types[obj].append(_read_string(payload, 0)[0])
            elif obj == sync and opcode == 0:
                return selection, types.get(selection, [])


def clipboard_types(env=None):
    """The MIME types on the clipboard now. Raises Unavailable without data-control."""
    conn = _Connection(env)
    try:
        return conn.current_offer()[1]
    except (OSError, ValueError, struct.error) as e:
        raise Unavailable(str(e)) from e
    finally:
        conn.close()


def read(mime, max_bytes, env=None, timeout=3.0):
    """The clipboard's content as mime, or None if it isn't offered or is bigger than max_bytes."""
    conn = _Connection(env)
    try:
        offer, types = conn.current_offer()
        if offer is None or mime not in types:
            return None
        read_end, write_end = os.pipe()
        try:
            conn.send(offer, 0, _string(mime), fd=write_end)  # offer.receive(mime, fd)
            os.close(write_end)
            write_end = None
            chunks, total = [], 0
            while True:
                ready, _, _ = select.select([read_end], [], [], timeout)
                if not ready:
                    return None  # the owner never answered
                chunk = os.read(read_end, 1 << 16)
                if not chunk:
                    return b"".join(chunks)
                total += len(chunk)
                if total > max_bytes:
                    return None
                chunks.append(chunk)
        finally:
            os.close(read_end)
            if write_end is not None:
                os.close(write_end)
    except (OSError, ValueError, struct.error) as e:
        raise Unavailable(str(e)) from e
    finally:
        conn.close()


class Offer:
    """Owns the clipboard with the given {mime type: bytes} until something else is copied or withdraw()."""

    def __init__(self, contents, env=None):
        self._contents = dict(contents)
        self._lock = threading.Lock()
        self._active = False
        self._conn = _Connection(env)  # raises Unavailable
        self._source = source = self._conn.new_id()
        try:
            self._conn.send(_MANAGER, 0, struct.pack("<I", source))  # create_data_source(id)
            for mime in self._contents:
                self._conn.send(source, 0, _string(mime))            # source.offer(mime)
            self._conn.send(_DEVICE, 0, struct.pack("<I", source))   # device.set_selection(source)
        except OSError as e:
            self._conn.close()
            raise Unavailable(str(e)) from e
        self._conn.sock.settimeout(None)
        self._active = True
        threading.Thread(target=self._serve, daemon=True, name="clipboard-offer").start()

    @property
    def active(self):
        """Still the clipboard's owner: nothing else has been copied since."""
        with self._lock:
            return self._active

    def withdraw(self):
        """Stop being the clipboard. The clipboard is left empty (a clipboard manager may restore its last item)."""
        with self._lock:
            if not self._active:
                return
            self._active = False
        try:
            self._conn.send(self._source, 1)  # source.destroy
            self._conn.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def _serve(self):
        try:
            while True:
                obj, opcode, payload = self._conn.next_message()
                if obj == self._source and opcode == 0:    # send(mime, fd): someone pastes
                    mime = _read_string(payload, 0)[0]
                    fd = self._conn.take_fd()
                    threading.Thread(target=_write_and_close, args=(fd, self._contents.get(mime, b"")),
                                     daemon=True).start()
                elif obj == self._source and opcode == 1:  # cancelled: something else was copied
                    break
                elif obj >= _FIRST_SERVER_ID:
                    pass  # offers of the clipboard we replaced; nothing to do with them
        except (OSError, ValueError, struct.error):
            pass
        with self._lock:
            self._active = False
        self._conn.close()


def _write_and_close(fd, data):
    """Write one paste. Its own short thread, so a reader that never reads can't stall the next paste."""
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
    except OSError:
        pass
    finally:
        os.close(fd)


def offer_secret_text(text, env=None):
    """Put text on the clipboard marked as a secret, so clipboard history leaves it out."""
    data = text.encode()
    return Offer({**{mime: data for mime in TEXT_TYPES}, SECRET_HINT: b"secret"}, env)


def offer_image(png, env=None):
    return Offer({"image/png": png}, env)
