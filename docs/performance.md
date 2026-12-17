# Performance: what Penger costs, and how to keep it cheap

Penger runs all day on two devices, so its first job is to cost almost nothing while nothing is
happening. This page has the numbers measured on a real laptop, what costs what, and the rules
new features follow.

## The laptop

### How it was measured

The service ran from a copy of the code on a spare port (`PENGER_PORT`), with its own empty
settings folder (`XDG_CONFIG_HOME`), so it did not touch the running service or its settings.
Each figure is from a 120-second window after 20 seconds of start-up, with no phone connected and
music playing in a desktop player:

* **RSS / PSS / private** from `/proc/<pid>/smaps_rollup`. PSS splits shared libraries between the
  processes that use them, so it is the fairer "what does Penger add" number.
* **CPU** from `utime + stime` in `/proc/<pid>/stat`.
* **Wakeups** are voluntary and involuntary context switches summed over all threads, per second.
  Every wakeup takes the CPU out of its deep idle states, so this matters more for battery than
  the CPU percentage.
* The tray ran on a private session bus (`dbus-run-session`), and the app in a headless KWin
  (`kwin_wayland --virtual`), so nothing showed up on screen.

The builds compared: **before** is the code before the big feature push (a081055), **features**
is after it (c364d80), **now** is after the fixes below. Builds in one table were measured side by
side at the same time.

### The service, default settings

| | RSS | PSS | Private | Threads | CPU | Wakeups/s |
|---|---|---|---|---|---|---|
| before (a081055) | 47 MiB | 26 MiB | 25 MiB | 13 | 0.067 % | 6.7 |
| features (c364d80) | 55 MiB | 31 MiB | 29 MiB | 15 | 0.092 % | 6.7 |
| now | 50 MiB | 30 MiB | 29 MiB | 9 | 0.033 % | 1.8 |

### The service, proximity on (Bluetooth listener running)

| | RSS | PSS | Threads | CPU | Wakeups/s |
|---|---|---|---|---|---|
| before (a081055) | 47 MiB | 28 MiB | 14 | 0.26 % | 11.3 |
| features (c364d80) | 56 MiB | 32 MiB | 16 | 0.36 % | 12.5 |
| now | 50 MiB | 29 MiB | 10 | 0.32 % | 7.6 |

("before" was measured in an earlier run than the other two, next to a features build that showed
0.28 % and 10.6 wakeups/s: Bluetooth traffic nearby varies from run to run.)

With proximity on, most of the cost is BlueZ telling us about every Bluetooth advertisement
nearby (the PropertiesChanged signals); that is the price of the feature and only paid while it
is on.

### The tray and the app

| | RSS | PSS | Threads | CPU | Wakeups/s |
|---|---|---|---|---|---|
| tray, before and features | 34 MiB | 17 MiB | 4 | 0.125 % | 1.1 |
| tray, now | 35 MiB | 18 MiB | 5 | 0.000 % | 0.0 |
| app window open, all builds | 85 MiB | 40 MiB | 6 | 0.10 % | 3.4 |

The tray asked the service for its status every 5 seconds, which also cost the service about
0.06 % CPU (0.133 % with the polling tray against 0.075 % without). With today's tray the service
measured 0.042 % CPU and 1.3 wakeups/s, the tray's open feed included. The app only runs while its window is open, and its status refresh stops while the
window is hidden.

### What was fixed

* **Album art kept GdkPixbuf in the service.** The media remote built a "media" event, cover
  thumbnail included, on every player change even with no phone connected. Decoding the cover
  loaded GdkPixbuf and glycin's loader threads into the service for good: about 5 MiB of RSS and
  3 threads. Now nothing is built without a phone, and the thumbnail is made by
  `penger_imaging.py thumb` in a short-lived child process.
* **The tray polled.** It now holds `/v1/status/follow` open (the feed `penger status --follow`
  uses) and fetches the status only when that feed moves, and when its menu opens.
* **The event reaper woke every second** to look for unacknowledged events. It now sleeps until
  an event is waiting for its ack.
* **Four timer threads** (auto-lock 1 s, unlock 1 s, proximity supervisor 5 s, notes 3 s) are now
  one one-second loop that runs each at its old cadence. Lock and unlock timing is unchanged.
* **The HTTP server woke twice a second** (`serve_forever`'s default 0.5 s poll, which only checks
  for a shutdown that never comes). It now waits on the socket alone.

What's left at idle: the one-second presence loop (auto-lock, unlock and the arrive/leave hooks
need it) and the odd D-Bus message. Each Python module of a feature costs about 0.1–0.2 MiB when
imported; the 30 or so imported at start-up are most of the 4 MiB of private memory the feature
push added.

## The phone

Nothing on the phone holds a wake lock. The foreground service keeps the event stream to the
laptop open; the radio sleeps until the laptop sends something.

What changed:

* **The settings loop ran every 5 seconds** for as long as the service lived, 720 times an hour:
  permission checks, Bluetooth adapter calls and preference reads, even with every feature off.
  It is now woken by a settings change, Bluetooth being switched, or the laptop connecting or
  dropping (`SettingsWaker.kt`). Otherwise it sleeps until the beacon's 30-second tag has to
  change, only while the beacon is on, or a minute: 60 to 120 wakeups an hour. With "share the
  laptop's internet" on, it keeps the 5-second step that feature times itself by.
* **The hotspot scan was low-latency.** With hotspot help on, the phone scans for the laptop's
  "no internet" beacon whenever the laptop is out of reach, which can be all day. It now scans in
  low-power mode (about 0.5 s in every 5 s). The laptop repeats its beacon every 100–150 ms, so it
  is still heard within a few seconds.
* **Notifications were sent to an unreachable laptop.** While the event stream was down, every
  notification still had its icons encoded and tried the network, and then an mDNS lookup. They
  are now skipped until the laptop is back.

Already fine, and worth keeping that way: the proximity beacon advertises in balanced mode (the
laptop's lock timing is tuned to it, so leave it), the battery watcher uses the sticky battery
broadcast, the call watcher and the SMS and photo observers are only registered while their
feature is on, and the media and live-activity reports are dropped while disconnected.

## Rules for new features

1. **No idle cost when off.** A feature that is switched off imports nothing heavy, starts no
   thread, registers no observer or receiver, and does no work in any loop.
2. **Signals, not polling.** Use D-Bus signals, Android broadcasts and callbacks, the `/v1/events`
   stream, `MOMENTS` and `EVENTS`. If you must poll, poll slowly and only while it matters (while
   connected, while the screen is locked, while the window is visible).
3. **No new threads.** Put signal watchers on the service's GLib loop with `LOOP_HOOKS`, and
   once-a-second work in the presence loop. A thread that only waits for work blocks on an
   `Event` or a queue, never `sleep()`s in a loop.
4. **Heavy libraries in a child process.** Image decoding (GdkPixbuf, OpenCV) runs in
   `penger_imaging.py`, so the service never keeps the library or a decoded image in memory.
   Import anything else heavy inside the function that needs it.
5. **Nothing for a phone that isn't there.** Check `HUB.connected()` before building an event the
   phone has to be connected to get; on the phone, check the connection before encoding and
   sending.
6. **Bound every cache.** Lists and dicts that grow with phone traffic get a limit (see
   `MAX_LISTED`, `MAX_SEEN`, the 300-file image cache).
7. **Bluetooth stays low-power.** Scans use `SCAN_MODE_LOW_POWER` and a hardware filter; any new
   advertising reuses the existing beacons.
8. **Measure.** Before and after a feature, run the service on a spare port with an empty
   settings folder and compare RSS, threads and wakeups from `/proc/<pid>`, as above.
