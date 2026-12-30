"""Say so when Bluetooth is off, since that silently stops ecoz noticing the phone nearby.

Proximity (unlock when the phone is close, lock when it leaves, the hotspot call) runs on Bluetooth
LE. With the radio switched off the laptop just thinks the phone is away, so nothing unlocks and
nobody knows why. This checks the radio's rfkill switch from the service's one-second loop (two
small file reads every few seconds), and shows one notification once it has been off for GRACE
seconds. It shows another only after Bluetooth has been back on in between.
"""
import time
from pathlib import Path

RFKILL = Path("/sys/class/rfkill")
GRACE = 30  # seconds off before telling: a quick toggle, or the moments around a suspend, aren't news


def bluetooth_blocked(root=RFKILL):
    """True when every Bluetooth radio is switched off (soft or hard), None when there is none."""
    radios = [d for d in root.glob("rfkill*") if _read(d / "type") == "bluetooth"] if root.is_dir() else []
    if not radios:
        return None
    return all(_read(d / "soft") == "1" or _read(d / "hard") == "1" for d in radios)


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return None


class BluetoothCheck:
    def __init__(self, notify, blocked=bluetooth_blocked, clock=time.monotonic):
        self._notify, self._blocked, self._clock = notify, blocked, clock
        self._off_since = None
        self._told = False

    def tick(self, wanted):
        """Call every few seconds. wanted: proximity is switched on, so Bluetooth matters."""
        off = wanted and self._blocked() is True
        if not off:
            self._off_since = None
            if wanted:
                self._told = False  # back on: a later switch-off is news again
            return
        now = self._clock()
        if self._off_since is None:
            self._off_since = now
        if not self._told and now - self._off_since >= GRACE:
            self._told = True
            self._notify("Bluetooth is off",
                         "ecoz can't tell when your phone is near, so it won't unlock or lock the laptop "
                         "for you. Turn Bluetooth on to bring that back.")
