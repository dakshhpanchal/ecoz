"""Find my laptop: the phone asks, and the laptop plays a loud alarm until you stop it or a minute passes.

The sound is the desktop's own freedesktop alarm, played with whichever of pw-play, paplay or
canberra-gtk-play is installed. While ringing, the output volume is raised to 100 % and unmuted,
then put back as it was. A critical notification with a Stop button shows while it rings; the phone
can stop it too. A thread exists only while ringing.
"""
import re
import shutil
import subprocess
import sys
import threading
import time

RING_SECONDS = 60
SOUNDS = ("/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
          "/usr/share/sounds/freedesktop/stereo/phone-incoming-call.oga",
          "/usr/share/sounds/freedesktop/stereo/bell.oga")


def find_sound():
    from pathlib import Path
    return next((s for s in SOUNDS if Path(s).exists()), None)


def player_command(sound):
    """The command that plays the sound once, or None if nothing can."""
    if sound and shutil.which("pw-play"):
        return ["pw-play", "--volume", "1.0", sound]
    if sound and shutil.which("paplay"):
        return ["paplay", sound]
    if shutil.which("canberra-gtk-play"):
        return ["canberra-gtk-play", "-f", sound] if sound else ["canberra-gtk-play", "-i", "alarm-clock-elapsed"]
    return None


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None


class Volume:
    """Turns the default output up to 100 % and unmuted, and back. PipeWire's wpctl first, then pactl."""

    def __init__(self):
        self.saved = None  # ("wpctl" | "pactl", volume, muted)

    def boost(self):
        got = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]) if shutil.which("wpctl") else None
        match = re.search(r"Volume:\s*([\d.]+)", got.stdout) if got and got.returncode == 0 else None
        if match:
            self.saved = ("wpctl", match.group(1), "[MUTED]" in got.stdout)
            _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1.0"])
            _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
            return
        got = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"]) if shutil.which("pactl") else None
        match = re.search(r"(\d+)%", got.stdout) if got and got.returncode == 0 else None
        if match:
            mute = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
            self.saved = ("pactl", match.group(1) + "%", bool(mute and "yes" in mute.stdout))
            _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "100%"])
            _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"])

    def restore(self):
        if not self.saved:
            return
        tool, volume, muted = self.saved
        self.saved = None
        if tool == "wpctl":
            _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", volume])
            _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"])
        else:
            _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", volume])
            _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0"])


class LaptopRing:
    """notifications is the service's PhoneNotifications (its _call reaches org.freedesktop.Notifications)."""

    def __init__(self, notifications, seconds=RING_SECONDS, volume=None):
        self._notifications = notifications
        self._seconds = seconds
        self._volume = volume or Volume()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._proc = None
        self._thread = None
        self._desktop_id = 0

    def ringing(self):
        with self._lock:
            return self._thread is not None

    def start(self):
        with self._lock:
            if self._thread is not None:
                return False
            self._stop.clear()
            self._thread = threading.Thread(target=self._ring, daemon=True, name="ring-laptop")
            self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    def request(self, msg):
        """Phone -> laptop: {"action": "start" | "stop"}."""
        action = msg.get("action")
        if action not in ("start", "stop"):
            raise ValueError("bad ring action")
        if action == "start":
            self.start()
        else:
            self.stop()
        return {"ringing": action == "start"}

    def action_invoked(self, desktop_id, button_id):
        with self._lock:
            mine = desktop_id != 0 and desktop_id == self._desktop_id
        if mine:
            self.stop()
        return mine

    def closed(self, desktop_id, reason):
        with self._lock:
            mine = desktop_id != 0 and desktop_id == self._desktop_id
        if mine and reason == 2:  # swiped away: that means stop too
            self.stop()

    # ---- the ringing thread ---------------------------------------------------------------
    def _ring(self):
        deadline = time.monotonic() + self._seconds
        command = player_command(find_sound())
        try:
            self._volume.boost()
            self._show()
            while not self._stop.is_set() and time.monotonic() < deadline:
                if command is None:
                    self._stop.wait(deadline - time.monotonic())  # nothing can play: the notification is all
                    break
                try:
                    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)
                except OSError:
                    command = None
                    continue
                with self._lock:
                    self._proc = proc
                if self._stop.is_set():  # stopped while it was starting
                    proc.terminate()
                try:
                    proc.wait(timeout=max(0.1, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait()
                with self._lock:
                    self._proc = None
                if proc.returncode not in (0, None) and not self._stop.is_set():
                    self._stop.wait(0.5)  # a player that fails at once must not spin
        except Exception as e:
            print(f"ring: {e}", file=sys.stderr, flush=True)
        finally:
            self._volume.restore()
            self._close()
            with self._lock:
                self._thread = None

    def _show(self):
        from gi.repository import GLib
        try:
            reply = self._notifications._call(
                "Notify",
                ("Penger", 0, "audio-volume-high-symbolic", "Your phone is ringing this laptop",
                 "Press Stop to silence it.", ["stop", "Stop"],
                 {"urgency": GLib.Variant("y", 2), "resident": GLib.Variant("b", True)}, 0),
                "(susssasa{sv}i)", "(u)")
            with self._lock:
                self._desktop_id = reply.unpack()[0]
        except Exception as e:  # no notification service: it still rings, and stops by itself
            print(f"ring: no notification ({e})", file=sys.stderr, flush=True)

    def _close(self):
        with self._lock:
            desktop_id, self._desktop_id = self._desktop_id, 0
        if desktop_id:
            try:
                self._notifications._call("CloseNotification", (desktop_id,), "(u)", None)
            except Exception:
                pass
