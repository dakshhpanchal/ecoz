"""Meeting guard: while the laptop's camera or microphone is in use, the phone keeps quiet.

"In use" means a PipeWire capture device is running: a Video/Source node (a camera) or an
Audio/Source node (a microphone). A device node runs only while some program records from it.

How it watches, and what it costs: `pw-dump --monitor` prints the PipeWire graph once and then
only the objects that change, so it sleeps between changes and wakes when a stream starts, stops
or is reconfigured (not per audio buffer). Its output is read asynchronously on the service's
existing GLib loop, so there is no extra thread. The process (a few MB) runs only while the
guard is switched on and the phone is connected, and is stopped otherwise. There is no D-Bus
signal for "a camera or microphone is in use" that works on both GNOME and Plasma, and polling
pw-dump would cost more and be late.

A short blip (a volume meter peeking at the microphone, a camera preview) shouldn't silence the
phone, so "in use" has to last START_SECONDS, and the guard ends STOP_SECONDS after the last device
stops, so a device reopened mid-meeting doesn't flip it.

When a call rings during a meeting, the laptop's call notification gets a "Reply: In a Meeting"
button that declines the call and texts the caller REPLY_TEXT from the phone.
"""
import json

CAPTURE_CLASSES = ("Audio/Source", "Video/Source")
START_SECONDS = 8
STOP_SECONDS = 30
REPLY_TEXT = "Sorry, I'm in a meeting. I'll call you back."


class CaptureTracker:
    """Follows pw-dump's output and tells whether any camera or microphone is running."""

    def __init__(self):
        self._nodes = {}  # PipeWire id -> (media class, state)
        self._block = None

    def feed_line(self, line):
        """Feed one line of pw-dump output. Returns True when a whole update was applied."""
        stripped = line.rstrip("\n")
        if stripped == "[":
            self._block = [stripped]
            return False
        if self._block is None:
            return False
        self._block.append(stripped)
        if stripped != "]":
            return False
        text, self._block = "\n".join(self._block), None
        try:
            objects = json.loads(text)
        except ValueError:
            return False
        self.apply(objects)
        return True

    def apply(self, objects):
        for obj in objects if isinstance(objects, list) else ():
            if not isinstance(obj, dict) or "id" not in obj:
                continue
            info = obj.get("info")
            if info is None:  # the object is gone
                self._nodes.pop(obj["id"], None)
                continue
            props = info.get("props") or {}
            media_class = props.get("media.class")
            if media_class not in CAPTURE_CLASSES:
                continue
            self._nodes[obj["id"]] = (media_class, info.get("state"))

    def in_use(self):
        return any(state == "running" for _cls, state in self._nodes.values())


class MeetingGuard:
    """Runs pw-dump only while wanted, and drives the "meeting" reason of a FocusService."""

    def __init__(self, service, connected, command=("pw-dump", "--monitor", "--no-colors")):
        self.service = service
        self.connected = connected
        self.command = list(command)
        self.process = None
        self.tracker = None
        self._capturing = False
        self._timer = None

    def enabled(self):
        return (self.service.conf / "meeting-on").exists()

    def sync(self):
        """Start or stop watching to match the switch and the phone's connection."""
        wanted = self.enabled() and self.connected()
        if wanted and self.process is None:
            self._start()
        elif not wanted and self.process is not None:
            self._stop()

    def _start(self):
        from gi.repository import Gio
        try:
            self.process = Gio.Subprocess.new(self.command, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except Exception as e:  # PipeWire tools missing
            self.service.log(f"meeting guard unavailable: {e}")
            self.process = None
            return
        self.tracker = CaptureTracker()
        stream = Gio.DataInputStream.new(self.process.get_stdout_pipe())
        stream.read_line_async(0, None, self._line, (self.process, stream))
        self.service.log("meeting guard watching the camera and microphone")

    def _stop(self):
        process, self.process = self.process, None
        if process is not None:
            process.force_exit()
        self._set_capturing(False, immediate=True)

    def _line(self, stream, result, data):
        process, _ = data
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except Exception:
            line = None
        if process is not self.process:
            return  # stopped meanwhile
        if line is None:  # pw-dump ended (PipeWire restarted?): try again on the next change
            self.process = None
            self._set_capturing(False, immediate=True)
            return
        if self.tracker.feed_line(line):
            self._set_capturing(self.tracker.in_use())
        stream.read_line_async(0, None, self._line, data)

    def _set_capturing(self, on, immediate=False):
        from penger_focus import timer
        if on == self._capturing and not immediate:
            return
        self._capturing = on
        if self._timer:
            self._timer.destroy()
            self._timer = None
        if immediate:
            self.service.focus.set_reason("meeting", on)
            return

        def settle():
            self._timer = None
            self.service.focus.set_reason("meeting", self._capturing)
            return False

        self._timer = timer(START_SECONDS if on else STOP_SECONDS, settle, self.service.context)


def attach(service, connected):
    guard = MeetingGuard(service, connected)
    service.on_settings_changed(guard.sync)
    service.on_phone_connected(guard.sync)
    service.on_phone_disconnected(guard.sync)
    guard.sync()
    return guard


def reply_busy(sms, number, log=print):
    """Text the caller from the phone. Runs on its own short-lived thread: the phone may take seconds."""
    answer = sms.ask({"op": "send", "address": number[:40], "text": REPLY_TEXT})
    if not (isinstance(answer, dict) and answer.get("ok")):
        log(f"meeting reply not sent: {answer.get('error') if isinstance(answer, dict) else answer}")
        return False
    return True
