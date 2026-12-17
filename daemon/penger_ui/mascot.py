"""Penger, the mascot: a round slate penguin with a cream belly and a coral beak, drawn with Cairo.

No bitmaps. Cairo draws into an image surface that GTK shows as a texture: a Gtk.DrawingArea's draw
function would need the optional python3-gi-cairo bridge, which many desktops don't have. The drawing is a plain function of (state, time), so a still frame is the same code
with t = 0. The widget animates only while it is on screen (mapped) and only if the desktop allows
animations; otherwise it draws one still frame whenever its state changes, and costs nothing.

States: idle (breathing), wave (phone arrived), sleep (phone away), cheer (battery full, to-do
done, file received), alert (incoming call, low battery), busy (a transfer is running).
"""
import math

import gi

gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

try:
    import cairo
except ImportError:  # no pycairo: Penger simply isn't drawn
    cairo = None

SLATE = (0x2B / 255, 0x34 / 255, 0x40 / 255)
CREAM = (0xF6 / 255, 0xEB / 255, 0xD9 / 255)
CORAL = (0xFF / 255, 0x8A / 255, 0x65 / 255)
STATES = ("idle", "wave", "sleep", "cheer", "alert", "busy")
ONE_SHOT = {"wave": 3.2, "cheer": 3.6}   # these play once, then settle back to idle
FRAME_MS = 50                                # 20 fps is plenty for a bob and a wave
# How long each state moves before Penger freezes on a still frame. Repainting costs the whole window
# a redraw, so idle and sleep never animate, and the rest stop after a few seconds.
RUN_FOR = {"wave": 3.2, "cheer": 3.6, "alert": 5.0, "busy": 8.0}


def _ellipse(cr, x, y, rx, ry, rot=0.0):
    cr.save()
    cr.translate(x, y)
    cr.rotate(rot)
    cr.scale(rx, ry)
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.restore()


def _eyes(cr, state, blink):
    for x in (41, 59):
        if state == "sleep" or blink:
            cr.set_source_rgb(*SLATE)
            cr.set_line_width(1.8)
            cr.arc(x, 49.5, 3.6, 0.15 * math.pi, 0.85 * math.pi)
            cr.stroke()
        elif state == "cheer":
            cr.set_source_rgb(*SLATE)
            cr.set_line_width(2)
            cr.arc(x, 51, 3.6, 1.15 * math.pi, 1.85 * math.pi)
            cr.stroke()
        else:
            r = 4.6 if state == "alert" else 3.8
            cr.set_source_rgb(*SLATE)
            _ellipse(cr, x, 49, r, r)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            _ellipse(cr, x + 1.2, 47.6, 1.3, 1.3)
            cr.fill()


def draw_penger(cr, width, height, state="idle", t=0.0):
    """Draw Penger centred in width x height. t is seconds since the animation began."""
    cr.save()
    scale = min(width / 100.0, height / 124.0)
    cr.translate((width - 100 * scale) / 2, (height - 124 * scale) / 2 + 2 * scale)
    cr.scale(scale, scale)

    breathe = math.sin(t * 2 * math.pi / (5.0 if state == "sleep" else 3.2))
    dy, sx, sy, tilt = 0.0, 1.0, 1.0, 0.0
    left_flipper, right_flipper = 0.18, -0.18        # radians from hanging down
    if state == "idle":
        sy, dy = 1 + 0.015 * breathe, -0.6 * breathe
    elif state == "sleep":
        sy, dy, tilt = 1 + 0.02 * breathe, 0.0, 0.05
    elif state == "wave":
        right_flipper = -2.3 + 0.55 * math.sin(t * 9)
        dy = -0.6 * breathe
    elif state == "cheer":
        hop = abs(math.sin(t * 5.5))
        dy = -9 * hop
        sy, sx = 1 + 0.04 * (1 - hop), 1 - 0.02 * (1 - hop)
        left_flipper, right_flipper = 2.4 + 0.2 * math.sin(t * 11), -2.4 - 0.2 * math.sin(t * 11)
    elif state == "alert":
        tilt = 0.07 * math.sin(t * 22)
        left_flipper, right_flipper = 0.7, -0.7
    elif state == "busy":
        flap = 0.45 * math.sin(t * 6)
        left_flipper, right_flipper = 0.5 + flap, -0.5 - flap
        dy = -0.8 * abs(math.sin(t * 3))
    blink = state == "idle" and (t % 4.6) > 4.45

    # shadow
    cr.set_source_rgba(0, 0, 0, 0.16)
    _ellipse(cr, 50, 116, 30 - dy * 0.3, 4)
    cr.fill()

    cr.translate(50, 112)            # pivot at the feet, so tilt and hop look right
    cr.rotate(tilt)
    cr.translate(-50, -112 + dy)

    # feet
    cr.set_source_rgb(*CORAL)
    for x, rot in ((37, -0.15), (63, 0.15)):
        _ellipse(cr, x, 112, 10, 4.5, rot)
        cr.fill()

    # flippers (behind and beside the body)
    for x, ang in ((19, left_flipper), (81, right_flipper)):
        cr.save()
        cr.translate(x, 66)
        cr.rotate(ang)
        cr.set_source_rgb(*SLATE)
        _ellipse(cr, 0, 12, 6.2, 17)
        cr.fill()
        cr.restore()

    # body
    cr.save()
    cr.translate(50, 112)
    cr.scale(sx, sy)
    cr.translate(-50, -112)
    cr.set_source_rgb(*SLATE)
    _ellipse(cr, 50, 68, 34, 44)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.18)   # a faint rim so the slate still reads on a dark window
    cr.set_line_width(1.2)
    cr.stroke()
    # belly and face patch
    cr.set_source_rgb(*CREAM)
    _ellipse(cr, 50, 82, 22, 28)
    cr.fill()
    _ellipse(cr, 41, 51, 10.5, 11)
    cr.fill()
    _ellipse(cr, 59, 51, 10.5, 11)
    cr.fill()
    cr.restore()

    _eyes(cr, state, blink)

    # beak (a little open when cheering)
    cr.set_source_rgb(*CORAL)
    _ellipse(cr, 50, 58.5, 6, 3.4)
    cr.fill()
    if state == "cheer":
        _ellipse(cr, 50, 63, 4, 2.4)
        cr.fill()
    cr.restore()

    _extras(cr, width, height, scale, state, t)


def _extras(cr, width, height, scale, state, t):
    """The little things floating around Penger: z, !, dots, sparkles."""
    cr.save()
    cr.translate((width - 100 * scale) / 2, (height - 124 * scale) / 2 + 2 * scale)
    cr.scale(scale, scale)
    cr.select_font_face("sans-serif", 0, 1)
    if state == "sleep":
        for i in range(3):
            phase = ((t / 3.0) + i / 3.0) % 1.0
            cr.set_font_size(8 + 6 * phase)
            cr.set_source_rgba(*CORAL, 1 - phase)
            cr.move_to(72 + 10 * phase, 30 - 22 * phase)
            cr.show_text("z")
    elif state == "alert":
        cr.set_font_size(26)
        cr.set_source_rgb(*CORAL)
        cr.move_to(46, 12 + 1.5 * math.sin(t * 14))
        cr.show_text("!")
    elif state == "busy":
        for i in range(3):
            lift = max(0.0, math.sin(t * 5 - i * 0.9))
            cr.set_source_rgba(*CORAL, 0.4 + 0.6 * lift)
            _ellipse(cr, 40 + i * 10, 12 - 4 * lift, 2.6, 2.6)
            cr.fill()
    elif state == "cheer":
        for i in range(8):
            phase = (t * 0.9 + i / 8.0) % 1.0
            angle = i * 0.785 + 0.4
            r = 38 + 22 * phase
            cr.set_source_rgba(*(CORAL if i % 2 else CREAM), 1 - phase)
            _ellipse(cr, 50 + r * math.cos(angle), 58 + 0.9 * r * math.sin(angle) - 6, 2.2, 2.2)
            cr.fill()
    cr.restore()


class Mascot(Gtk.Widget):
    """Penger as a widget. set_state() changes what he is doing; the rest is looked after here."""

    def __init__(self, size=120):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, accessible_role=Gtk.AccessibleRole.IMG)
        self.set_size_request(size, int(size * 1.1))
        self.state = "idle"
        self._rest = "idle"
        self._t = 0.0
        self._timer = None
        self._settle = None
        self.connect("map", self._mapped)
        self.connect("unmap", lambda *_: self._sync())
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.connect("notify::gtk-enable-animations", lambda *_: self._sync())

    def _mapped(self, *_):
        self._t = 0.0
        self._sync()

    @staticmethod
    def _animations_allowed():
        settings = Gtk.Settings.get_default()
        return bool(settings.get_property("gtk-enable-animations")) if settings is not None else True

    def do_snapshot(self, snapshot):
        if cairo is None:
            return
        width, height = self.get_width(), self.get_height()
        scale = max(1, int(self.get_scale_factor()))
        if width < 1 or height < 1:
            return
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width * scale, height * scale)
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        draw_penger(cr, width, height, self.state, self._t)
        surface.flush()
        texture = Gdk.MemoryTexture.new(width * scale, height * scale, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                        GLib.Bytes.new(surface.get_data()), surface.get_stride())
        snapshot.append_texture(texture, Graphene.Rect().init(0, 0, width, height))

    def set_state(self, state):
        """The state Penger rests in. wave and cheer play for a few seconds, then he returns to it."""
        self._rest = state if state in STATES else "idle"
        if self._settle is None:
            self._apply(self._rest)

    def play(self, state):
        """A short moment (wave, cheer) on top of whatever he is doing."""
        if state not in ONE_SHOT or not self._animations_allowed() or not self.get_mapped():
            return
        if self._settle is not None:
            GLib.source_remove(self._settle)
        self._settle = GLib.timeout_add(int(ONE_SHOT[state] * 1000), self._done_playing)
        self._t = 0.0
        self._apply(state)

    def _done_playing(self):
        self._settle = None
        self._apply(self._rest)
        return False

    def _apply(self, state):
        if state != self.state:
            self.state = state
            self._t = 0.0
            self.update_property([Gtk.AccessibleProperty.LABEL], [f"Penger, {self._describe()}"])
        self._sync()
        self.queue_draw()

    def _describe(self):
        return {"idle": "relaxed", "wave": "waving", "sleep": "asleep", "cheer": "cheering", "alert": "alert",
                "busy": "busy"}[self.state]

    def _sync(self):
        """Run the frame timer only while mapped, animations are allowed and Penger is moving."""
        want = self.get_mapped() and self._animations_allowed() and self._t < RUN_FOR.get(self.state, 0)
        if want and self._timer is None:
            self._timer = GLib.timeout_add(FRAME_MS, self._frame)
        elif not want and self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None
            if self._settle is not None:
                GLib.source_remove(self._settle)
                self._settle = None
                self.state = self._rest
        self.queue_draw()

    def _frame(self):
        self._t += FRAME_MS / 1000.0
        self.queue_draw()
        if self._t >= RUN_FOR.get(self.state, 0):
            self._timer = None  # settled: stay on this frame until something changes
            return False
        return True


def mood(status, previous=None):
    """(resting state, moment) for the service's /v1/status. The moment is "wave", "cheer" or None.

    previous is the status before this one (None for the first), so a moment happens once, on the
    change: the phone just connected, its battery just reached 100% on the charger, a file just landed.
    """
    status = status or {}
    battery = (status.get("battery") or {}).get("phone") or {}
    transfers = status.get("transfers") or []
    call = status.get("call") or {}
    connected = bool(status.get("phone_connected"))
    low = "level" in battery and battery["level"] <= 15 and not battery.get("charging")
    if call.get("state") == "ringing" or low:
        rest = "alert"
    elif any(t.get("state") in ("waiting", "receiving") for t in transfers):
        rest = "busy"
    elif not connected:
        rest = "sleep"
    else:
        rest = "idle"
    moment = None
    if previous is not None:
        old = (previous.get("battery") or {}).get("phone") or {}

        def landed(s):
            return {(t["name"], t["time"]) for t in s.get("transfers") or [] if t.get("state") == "done"}

        if connected and not previous.get("phone_connected"):
            moment = "wave"
        elif landed(status) - landed(previous):
            moment = "cheer"
        elif battery.get("level", 0) >= 100 and battery.get("charging") and old.get("level", 100) < 100:
            moment = "cheer"
    return rest, moment
