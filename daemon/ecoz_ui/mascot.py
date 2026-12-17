"""ecoz, the mascot: a round slate cat with a cream muzzle and belly and a coral nose, drawn with Cairo.

No bitmaps. Cairo draws into an image surface that GTK shows as a texture: a Gtk.DrawingArea's draw
function would need the optional python3-gi-cairo bridge, which many desktops don't have. The drawing is a plain function of (state, time), so a still frame is the same code
with t = 0. The widget animates only while it is on screen (mapped) and only if the desktop allows
animations; otherwise it draws one still frame whenever its state changes, and costs nothing.

States: idle (breathing, a slow tail), wave (phone arrived: a paw up), sleep (phone away: curled
eyes, ears down), cheer (battery full, to-do done, file received: a hop, both paws up), alert
(incoming call, low battery: ears up, wide eyes), busy (a transfer is running: the tail swishes).
"""
import math

import gi

gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk  # noqa: E402

try:
    import cairo
except ImportError:  # no pycairo: ecoz simply isn't drawn
    cairo = None

SLATE = (0x2B / 255, 0x34 / 255, 0x40 / 255)
CREAM = (0xF6 / 255, 0xEB / 255, 0xD9 / 255)
CORAL = (0xFF / 255, 0x8A / 255, 0x65 / 255)
PINK = (0xFF / 255, 0xB4 / 255, 0xAB / 255)   # inside the ears
STATES = ("idle", "wave", "sleep", "cheer", "alert", "busy")
ONE_SHOT = {"wave": 3.2, "cheer": 3.6}   # these play once, then settle back to idle
FRAME_MS = 50                                # 20 fps is plenty for a bob and a wave
# How long each state moves before ecoz freezes on a still frame. Repainting costs the whole window
# a redraw, so idle and sleep never animate, and the rest stop after a few seconds.
RUN_FOR = {"wave": 3.2, "cheer": 3.6, "alert": 5.0, "busy": 8.0}


def _ellipse(cr, x, y, rx, ry, rot=0.0):
    cr.save()
    cr.translate(x, y)
    cr.rotate(rot)
    cr.scale(rx, ry)
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.restore()


def _ear(cr, side, droop):
    """One ear: side -1 is the left. droop 0 is upright, 1 is folded flat (asleep), -0.3 is pricked."""
    cx = 50 + side * 17
    cr.save()
    cr.translate(cx, 36)
    cr.rotate(side * (0.25 + 0.75 * droop))
    cr.set_source_rgb(*SLATE)
    cr.move_to(-10, 4)
    cr.line_to(side * 2, -20)
    cr.line_to(10, 4)
    cr.close_path()
    cr.fill()
    cr.set_source_rgb(*PINK)
    cr.move_to(-5.5, 2)
    cr.line_to(side * 1.5, -13)
    cr.line_to(5.5, 2)
    cr.close_path()
    cr.fill()
    cr.restore()


def _tail(cr, swish):
    """The tail curls up from behind the right hip; swish (-1..1) sways its tip."""
    cr.set_source_rgb(*SLATE)
    cr.set_line_width(8)
    cr.set_line_cap(1)   # round
    cr.move_to(70, 106)
    cr.curve_to(92, 104, 94 + 2 * swish, 84, 86 + 8 * swish, 70 - 2 * abs(swish))
    cr.stroke()


def _paw(cr, x, y, rot=0.0):
    cr.set_source_rgb(*CREAM)
    _ellipse(cr, x, y, 6.5, 5, rot)
    cr.fill()
    cr.set_source_rgba(*SLATE, 0.45)
    cr.set_line_width(0.9)
    for dx in (-2, 2):   # two toe lines
        cr.move_to(x + dx, y + 1)
        cr.line_to(x + dx, y + 4)
        cr.stroke()


def _raised_paw(cr, side, angle):
    """A front leg lifted from the shoulder; angle is radians from hanging straight down."""
    cr.save()
    cr.translate(50 + side * 19, 76)
    cr.rotate(angle)
    cr.set_source_rgb(*SLATE)
    _ellipse(cr, 0, 12, 6, 13)
    cr.fill()
    _paw(cr, 0, 24)
    cr.restore()


def _eyes(cr, state, blink):
    for x in (39, 61):
        cr.set_source_rgb(*CREAM)   # closed and happy eyes are lines on the slate face
        if state == "sleep" or blink:
            cr.set_line_width(1.8)
            cr.arc(x, 47, 4, 0.15 * math.pi, 0.85 * math.pi)
            cr.stroke()
        elif state == "cheer":
            cr.set_line_width(2)
            cr.arc(x, 50, 4, 1.15 * math.pi, 1.85 * math.pi)
            cr.stroke()
        else:
            # cream eye with an upright pupil; a round, wide one when alert
            cr.set_source_rgb(*CREAM)
            _ellipse(cr, x, 48, 5.6, 6)
            cr.fill()
            cr.set_source_rgb(*SLATE)
            _ellipse(cr, x, 48.5, 3.6 if state == "alert" else 2.2, 4.4)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            _ellipse(cr, x + 1.3, 46.4, 1.2, 1.2)
            cr.fill()


def _face(cr, state):
    # muzzle
    cr.set_source_rgb(*CREAM)
    _ellipse(cr, 50, 60, 12, 8.5)
    cr.fill()
    # nose
    cr.set_source_rgb(*CORAL)
    cr.move_to(46.5, 55.5)
    cr.line_to(53.5, 55.5)
    cr.line_to(50, 59.5)
    cr.close_path()
    cr.fill()
    # mouth: a little "w", or open when cheering
    cr.set_source_rgb(*SLATE)
    cr.set_line_width(1.3)
    if state == "cheer":
        cr.set_source_rgb(*CORAL)
        _ellipse(cr, 50, 63.5, 3.4, 2.6)
        cr.fill()
    else:
        cr.move_to(50, 59.5)
        cr.line_to(50, 61.5)
        cr.stroke()
        cr.arc(47.6, 61.5, 2.4, 0, math.pi)
        cr.stroke()
        cr.arc(52.4, 61.5, 2.4, 0, math.pi)
        cr.stroke()
    # whiskers
    cr.set_source_rgba(*SLATE, 0.7)
    cr.set_line_width(0.9)
    for side in (-1, 1):
        for dy in (-2.5, 0.5, 3.5):
            cr.move_to(50 + side * 11, 59 + dy * 0.6)
            cr.line_to(50 + side * 27, 57 + dy * 1.4)
            cr.stroke()


def draw_ecoz(cr, width, height, state="idle", t=0.0):
    """Draw ecoz centred in width x height. t is seconds since the animation began."""
    cr.save()
    scale = min(width / 100.0, height / 124.0)
    cr.translate((width - 100 * scale) / 2, (height - 124 * scale) / 2 + 2 * scale)
    cr.scale(scale, scale)

    breathe = math.sin(t * 2 * math.pi / (5.0 if state == "sleep" else 3.2))
    dy, sx, sy, tilt = 0.0, 1.0, 1.0, 0.0
    swish = 0.35 * math.sin(t * 1.6)          # the tail drifts even at rest (on the frames that are drawn)
    droop = 0.0
    raised = []                                # (side, angle) for lifted front legs
    if state == "idle":
        sy, dy = 1 + 0.015 * breathe, -0.6 * breathe
    elif state == "sleep":
        sy, dy, tilt, droop, swish = 1 + 0.02 * breathe, 1.5, 0.05, 0.7, -0.8
    elif state == "wave":
        raised = [(1, -2.75 + 0.4 * math.sin(t * 9))]
        dy = -0.6 * breathe
    elif state == "cheer":
        hop = abs(math.sin(t * 5.5))
        dy = -9 * hop
        sy, sx = 1 + 0.04 * (1 - hop), 1 - 0.02 * (1 - hop)
        wig = 0.2 * math.sin(t * 11)
        raised = [(-1, 2.6 + wig), (1, -2.6 - wig)]
        swish = math.sin(t * 8)
    elif state == "alert":
        tilt = 0.07 * math.sin(t * 22)
        droop = -0.3
        swish = 0.9
    elif state == "busy":
        swish = math.sin(t * 7)
        dy = -0.8 * abs(math.sin(t * 3))
    blink = state == "idle" and (t % 4.6) > 4.45

    # shadow
    cr.set_source_rgba(0, 0, 0, 0.16)
    _ellipse(cr, 50, 116, 32 - dy * 0.3, 4)
    cr.fill()

    cr.translate(50, 112)            # pivot at the feet, so tilt and hop look right
    cr.rotate(tilt)
    cr.translate(-50, -112 + dy)

    _tail(cr, swish)

    # body (sitting) and belly
    cr.save()
    cr.translate(50, 112)
    cr.scale(sx, sy)
    cr.translate(-50, -112)
    cr.set_source_rgb(*SLATE)
    _ellipse(cr, 50, 88, 28, 26)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.18)   # a faint rim so the slate still reads on a dark window
    cr.set_line_width(1.2)
    cr.stroke()
    cr.set_source_rgb(*CREAM)
    _ellipse(cr, 50, 92, 15, 18)
    cr.fill()
    cr.restore()

    # front paws resting on the ground, unless that leg is raised
    up = {side for side, _ in raised}
    for side in (-1, 1):
        if side not in up:
            _paw(cr, 50 + side * 9, 110)

    # head
    for side in (-1, 1):
        _ear(cr, side, droop)
    cr.set_source_rgb(*SLATE)
    _ellipse(cr, 50, 52, 30, 25)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.18)
    cr.set_line_width(1.2)
    cr.stroke()
    _eyes(cr, state, blink)
    _face(cr, state)

    for side, angle in raised:
        _raised_paw(cr, side, angle)
    cr.restore()

    _extras(cr, width, height, scale, state, t)


def _extras(cr, width, height, scale, state, t):
    """The little things floating around ecoz: z, !, dots, sparkles."""
    cr.save()
    cr.translate((width - 100 * scale) / 2, (height - 124 * scale) / 2 + 2 * scale)
    cr.scale(scale, scale)
    cr.select_font_face("sans-serif", 0, 1)
    if state == "sleep":
        for i in range(3):
            phase = ((t / 3.0) + i / 3.0) % 1.0
            cr.set_font_size(8 + 6 * phase)
            cr.set_source_rgba(*CORAL, 1 - phase)
            cr.move_to(74 + 10 * phase, 22 - 18 * phase)
            cr.show_text("z")
    elif state == "alert":
        cr.set_font_size(22)
        cr.set_source_rgb(*CORAL)
        cr.move_to(80, 22 + 1.5 * math.sin(t * 14))
        cr.show_text("!")
    elif state == "busy":
        for i in range(3):
            lift = max(0.0, math.sin(t * 5 - i * 0.9))
            cr.set_source_rgba(*CORAL, 0.4 + 0.6 * lift)
            _ellipse(cr, 40 + i * 10, 9 - 4 * lift, 2.6, 2.6)
            cr.fill()
    elif state == "cheer":
        for i in range(8):
            phase = (t * 0.9 + i / 8.0) % 1.0
            angle = i * 0.785 + 0.4
            r = 40 + 22 * phase
            cr.set_source_rgba(*(CORAL if i % 2 else CREAM), 1 - phase)
            _ellipse(cr, 50 + r * math.cos(angle), 60 + 0.9 * r * math.sin(angle) - 6, 2.2, 2.2)
            cr.fill()
    cr.restore()


class Mascot(Gtk.Widget):
    """ecoz as a widget. set_state() changes what it is doing; the rest is looked after here."""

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
        draw_ecoz(cr, width, height, self.state, self._t)
        surface.flush()
        texture = Gdk.MemoryTexture.new(width * scale, height * scale, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                        GLib.Bytes.new(surface.get_data()), surface.get_stride())
        snapshot.append_texture(texture, Graphene.Rect().init(0, 0, width, height))

    def set_state(self, state):
        """The state ecoz rests in. wave and cheer play for a few seconds, then it returns to it."""
        self._rest = state if state in STATES else "idle"
        if self._settle is None:
            self._apply(self._rest)

    def play(self, state):
        """A short moment (wave, cheer) on top of whatever it is doing."""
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
            self.update_property([Gtk.AccessibleProperty.LABEL], [f"ecoz, {self._describe()}"])
        self._sync()
        self.queue_draw()

    def _describe(self):
        return {"idle": "relaxed", "wave": "waving", "sleep": "asleep", "cheer": "cheering", "alert": "alert",
                "busy": "busy"}[self.state]

    def _sync(self):
        """Run the frame timer only while mapped, animations are allowed and ecoz is moving."""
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
