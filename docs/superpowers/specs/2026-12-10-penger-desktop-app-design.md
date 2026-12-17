# Penger desktop app: design

Date: 2026-12-10

## Intent

Penger already works in the background: clipboard sync, mirrored notifications, auto-lock and unlock
need no window. But some things are done on purpose, sitting at the laptop: reading and answering
texts, dropping files onto the phone, changing settings. Today those are scattered over separate
windows (`penger settings`, `penger sms`, `penger pair`) and commands that exist only in a terminal
(`penger ring`, `penger call`, `penger proximity`, `penger unlock forget`, ...).

The desktop app is one window where everything you do on purpose with Penger lives. It is a
convenience on top of the service, never a requirement for it.

## Goals

- One window, `Penger`, with a sidebar of pages: **Texts**, **Files**, **Clipboard**, **Calls**,
  **Settings**. A header area always shows whether the phone is connected, with a **Ring** button.
- Every laptop-side option can be switched in the app. Everything the CLI can do, the app can do.
- Drag and drop files from Dolphin (or any app) onto the window to send them to the phone.
- Production ready: no crashes on a missing optional package, clear states when the service isn't
  running or the phone isn't connected, tests for the logic, works on KDE Plasma and GNOME,
  Wayland and X11.
- As little RAM as possible.

## Non-goals

- Switches that belong to the phone (mirror notifications, texts, calls, proximity beacon, unlock,
  clipboard-from-laptop, ask before receiving, hotspot help) stay in the phone app only. The desktop
  app neither shows nor changes them. Where a laptop feature needs one of them, the page says
  "turn on X in the Penger app on your phone".
- No changes to the Android app.
- The roadmap features (animated penguin, Ollama, OTP detection, voice) are out of scope.
- Packaging (Flatpak, .deb) is out of scope; the app ships through `install.sh` like the rest.

## Anti-goals (failure even if it works)

- Any background feature that stops working when the app is closed.
- The app staying in memory after its window is closed, or adding a second always-running process.
- The app holding phone data on disk (texts, transfer names). Everything stays in memory, as today.

## Constraints

- RAM: the background service is about 34 MB and must not grow by more than a few MB. The app
  costs memory only while its window is open. Measured: a GTK4 window from Python uses ~102 MB PSS
  with GTK's default GPU renderer and ~50 MB with the software renderer (`GSK_RENDERER=cairo`).
  Target: under 60 MB PSS with all pages visited.
- No `Gtk.DrawingArea` draw functions: drawing from Python needs `python3-gi-cairo`, which is not
  installed by default (this is what left the pairing QR blank).
- Only what `install.sh` already checks for may be required: Python 3, PyGObject, GTK 4,
  libadwaita, OpenSSL, libnotify. No new dependency.
- The app talks to the service only through its local HTTPS API on 127.0.0.1, with the token from
  `~/.config/penger/token` and the service's own pinned certificate, as the CLI does today. It never
  imports the service's state.

## Approaches considered

1. **GTK4 + libadwaita in Python, software renderer.** (Chosen.) ~50 MB while open, 0 when closed.
   Reuses the texts window, pairing QR and reply window code, and the existing toolkit and tests;
   one language across Penger. Looks GNOME-styled on KDE.
2. **Qt (PySide6) in Python.** Native look on KDE, but PySide6 is not installed (~150 MB download),
   a Python + Qt process is typically 70-100 MB, and every existing window would be rewritten.
3. **Compiled native app (C++/Qt or Rust/GTK).** Lowest RAM (~30-40 MB), but a full rewrite in a
   second language next to the Python service, a new toolchain, and slower to change. It saves only
   10-20 MB, and only while the window is open.

The user picked approach 1.

## Design

### The app process

- New `daemon/penger_app.py`: one `Adw.Application` (`app.penger.Penger`, single instance). Running
  it again presents the existing window and switches page.
- Sets `GSK_RENDERER=cairo` (unless the user set `GSK_RENDERER` themselves) before importing Gtk.
- Pages are built the first time they are shown, not at start. Polling runs only while the window is
  visible and stops when it is hidden or minimised. Closing the window quits the process.
- Entry points, all opening the same app:
  - `penger app [texts|files|clipboard|calls|settings]` (new). `penger` with no argument stays
    `serve`, because the systemd unit relies on it.
  - `penger settings` opens the Settings page; `penger sms` opens the Texts page.
  - `penger pair` opens Settings with the pairing dialog shown. In a terminal it still prints the code.
  - The app launcher (`penger.desktop`) and the tray's Activate and "Open Penger" item open the app.
- `penger_settings.py` and `penger_sms.py` are removed. Their code moves into the app's pages.
  `penger_pair.py`'s `qr_png()` is reused by the app's pairing dialog; the standalone pairing window
  is removed. `penger_reply.py` stays a separate small window, because it opens from a notification
  button with the message in it.

### Layout

```
┌──────────────┬──────────────────────────────────────┐
│ ● Phone      │  <page>                               │
│   Connected  │                                       │
│   [ Ring ]   │                                       │
│              │                                       │
│ Texts        │                                       │
│ Files        │                                       │
│ Clipboard    │                                       │
│ Calls        │                                       │
│ Settings     │                                       │
└──────────────┴──────────────────────────────────────┘
```

`Adw.NavigationSplitView` (sidebar collapses on narrow windows). Sidebar status shows one of:
**Connected** (with the phone's address), **Not connected**, **Not paired**, or **Penger service isn't
running** (with a **Start** button running `systemctl --user start penger`).

### Pages

**Texts.** The current texts window, as a page: conversation list, messages, reply field. Unchanged
behaviour (8 s refresh while visible, texts sent from here kept only in memory). When the phone
answers "Texts are switched off in the Penger app", the page shows that as an empty state instead of
an error line.

**Files.** A large drop target ("Drop files here to send them to your phone") plus a **Choose
files...** button (portal file chooser). Folders are refused with a message, as the CLI does. Below
it, **Recent transfers** in both directions for this service session (name, size, direction, done /
failed / waiting for the phone), and **Open received files** (opens `~/Downloads/phone`). The switch
**Ask before accepting files from the phone** lives here.

**Clipboard.** **Send my clipboard to the phone**, **Get the phone's clipboard** (explains it needs a
tap on the phone), and the switch **Share what I copy with the phone** (the existing laptop-side sync
flag). One line notes that phone-to-laptop always needs a tap on the phone.

**Calls.** Current call state (ringing / on a call / none) with **Answer**, **Decline**, **Hang up**;
a number field with **Call**; **Call audio**: the Bluetooth hands-free status and **Connect**
(what `penger audio connect` does); the switch **Show incoming calls**.

**Settings.**
- *Phone*: paired or not, **Pair a phone** (dialog with the QR code and a Copy button, closing by
  itself after 5 minutes, as today), **Forget this phone** (confirmation dialog; makes a new token, so
  the paired phone is refused until it pairs again).
- *Proximity*: **Listen for my phone's Bluetooth beacon**, live presence (near / mid / away, signal),
  **Lock when my phone walks away**, **Unlock with my phone** with status and **Remove phone key**.
- *Internet*: **Ask my phone for a hotspot when I'm offline**, and **Test** (broadcasts for a minute).
- *System*: the desktop capability list that the settings window shows today, plus **Show tray
  icon** (starts the tray now and adds or removes an autostart entry,
  `~/.config/autostart/penger-tray.desktop`).

Every switch is the same flag file the service already reads, so changes apply immediately, and the
CLI and app always agree.

### Service changes

All new endpoints are local only (127.0.0.1) and need the token, like `/v1/presence` and `/v1/sms`.

- `GET /v1/status`: `{paired, phone_connected, phone_address, call: {state, number, name} | null,
  transfers: [...]}`. `paired` is true once any phone has connected since the token was made
  (stored as a flag file). `phone_connected` is whether an event stream is open (Hub listeners).
- Transfer history: an in-memory ring of the last 20 transfers (direction, name, size, state,
  time), updated where the service already notifies "Sent to phone" / "Received from phone" /
  "Phone declined". Never written to disk.
- Forgetting the phone (`penger forget`, or Settings > Forget): writes a new token, clears the `paired`
  flag and the unlock key, then restarts the service. As built, this is a function the app and CLI
  call rather than an endpoint: the beacon key and hotspot advertiser derive from the token at start,
  so a restart is the only way every part picks up the new one.
- Call state: `CallNotice` already tracks it; `/v1/status` exposes it.

### Errors and edge cases

- Service not running: every page shows the sidebar's "not running" state and disables actions; the
  app never hangs (2 s timeout on local calls, all calls off the UI thread).
- Phone not connected: actions that need it say so before trying (texts, ring, calls); file sends
  are queued exactly as the CLI does today ("it will be asked when it reconnects").
- Missing `python3-gi-cairo`: irrelevant by construction (no draw functions).
- Desktop without a StatusNotifierWatcher: the tray switch is disabled with a note.

### Testing

- Unit tests for the new endpoints (`/v1/status`, `/v1/forget`, transfer history) against the
  existing `Handler` with a fake socket, and for the app's non-UI logic (status client, page models,
  flag switching, autostart entry) without a display.
- A smoke test that builds every page under a GTK test display when one is available, skipped
  otherwise.
- The existing undefined-name and markup checks extend to `penger_app.py`.
- RAM check (manual, recorded in the plan): PSS after visiting every page, target under 60 MB.

## Left to the builder

- Widget-level details: exact spacing, icons (from the system icon theme), wording beyond what is
  written here.
- How the app's status polling is scheduled (target: one request every 2 s while visible).
- Splitting `penger_app.py` into modules (for example `daemon/app/` with one file per page) if it
  passes ~600 lines.

## Calls made without the user (check these)

- `penger` with no argument stays `serve`; the app is `penger app`.
- The tray icon becomes an option in Settings (with autostart) instead of a separate command only.
- "Forget this phone" exists on the laptop and invalidates the pairing.
- The standalone settings, texts and pairing windows are replaced by the app; the reply window stays.
- The phone is shown as "Phone" with its address: the laptop does not know the phone's name, and
  learning it would need a phone-app change.
