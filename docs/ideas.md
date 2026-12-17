# Ideas: where Penger goes next

This is the roadmap of things Penger could do. The first part is new: features we have not found in
Apple Continuity, KDE Connect or GSConnect, Microsoft Phone Link, Samsung Flow, Quick Share,
Pushbullet or Intel Unison. Each one leans on something Penger already has and the others don't:
Bluetooth proximity in both directions with a distance estimate, knowing whether you're using the
laptop, Markdown notes on both devices, texts, calls, notifications, and a Linux machine that you
fully own. Nothing here needs a cloud or an account.

The second part lists features that other ecosystems have and that are already planned or being
built for Penger.

Every idea follows the same rules as the rest of Penger:

- **Battery and memory come first.** Features react to events that already happen (the Bluetooth
  beacon, the idle monitor, the `/v1/events` stream, Android broadcasts). No new polling loops, no
  new background services, no wake locks.
- **Anything with a privacy or security risk is off by default.**
- **Local models are optional.** When a feature can use [Ollama](https://ollama.com/) or
  whisper.cpp, it still works without them, just more plainly.

Effort: **S** is a day or two, **M** is about a week, **L** is more than that.

---

## Invented for Penger

Ranked by how much they help compared with how much work they are.

| # | Idea | In one line | Effort |
|---|---|---|---|
| 1 | [Hooks and the phone-near target](#1-hooks-and-the-phone-near-target) | Your own scripts and systemd units run when the phone arrives, leaves, rings or gets a text | S |
| 2 | ["Was that you?"](#2-was-that-you) | The phone asks you when the laptop gets unlocked while you're away from it | S |
| 3 | [Walk and talk](#3-walk-and-talk) | Get up during a call on the laptop and the call moves back to the phone by itself | S |
| 4 | [Welcome back](#4-welcome-back) | One card when you sit down again: what you missed while you were away | S |
| 5 | [Lock your secrets when you leave](#5-lock-your-secrets-when-you-leave) | Password manager, SSH keys and keyring lock as you walk away, even if the screen doesn't | S |
| 6 | [At my desk, on my way out](#6-at-my-desk-on-my-way-out) | To-dos that appear when you sit down or when you leave | S-M |
| 7 | [Travel time zone](#7-travel-time-zone) | The laptop's clock follows the phone's time zone when you travel | S |
| 8 | [Call notes](#8-call-notes) | Your note about a caller opens while they ring, and what you jot during the call stays there | S |
| 9 | [A break that knows you moved](#9-a-break-that-knows-you-moved) | Reminds you to stand up, and only counts it once your phone has actually walked away | S |
| 10 | [Status bar module](#10-status-bar-module) | Phone status in Waybar, Polybar or your shell prompt, updated by events | S |
| 11 | [Reading mode](#11-reading-mode) | The screen doesn't dim while you're right there reading | S |
| 12 | [Bedtime backup](#12-bedtime-backup) | New photos and videos copy to the laptop overnight while both are charging | M |
| 13 | [Print through the laptop](#13-print-through-the-laptop) | The phone prints to any printer the laptop can use, including USB-only ones | M |
| 14 | [Ready before your alarm](#14-ready-before-your-alarm) | Overnight jobs finish just before your phone's alarm goes off | M |
| 15 | [Spending log from bank texts](#15-spending-log-from-bank-texts) | Bank and card texts become a monthly Markdown ledger on the laptop | M |
| 16 | [Voice jot](#16-voice-jot) | Speak a thought into the phone, find it typed in your notes | M |
| 17 | [Desk diary](#17-desk-diary) | A daily note of desk time, breaks and calls, kept only on your laptop | S |
| 18 | [Warmer, colder](#18-warmer-colder) | Find a silent phone by carrying the laptop around and watching the distance | S |
| 19 | [Search your phone from the launcher](#19-search-your-phone-from-the-launcher) | KRunner, GNOME search and `penger grep` find texts, notes, calls and notifications | M |
| 20 | [Touch to send](#20-touch-to-send) | Lay the phone on the palm rest and the laptop offers to send what you're working on | L |

### 1. Hooks and the phone-near target

**The story.** You want the laptop to mute its speakers when you leave, start Syncthing only while
the phone is around, turn on your desk lamp through Home Assistant when you sit down, or log every
missed call to a file. Drop a script into `~/.config/penger/hooks/` named `arrive`, `leave`,
`call-incoming`, `call-ended`, `text` or `notification`, and Penger runs it. Or skip scripts
entirely: write a systemd user unit with `WantedBy=penger-phone-near.target` and it starts when the
phone comes close and stops when it goes.

**Why nobody has it.** KDE Connect only runs commands that you press on the phone; running something
when a device connects or disconnects is a long-standing open request (KDE bugs 487366 and 512641).
Phone Link, Samsung Flow and Apple have no scripting at all.

**How it works.** Linux only. The daemon already knows each of these moments; it runs the matching
executable with `subprocess` and passes details (contact name, number, app, distance) as
environment variables, never in the command line and never through a shell. For systemd it calls
`StartUnit`/`StopUnit` on `penger-phone-near.target` over the systemd user D-Bus. It also emits the
same events as D-Bus signals on `app.penger.Phone`, so other programs can listen without scripts.
Nothing on Android changes.

**Battery and memory.** Zero when no hooks exist: the daemon checks the folder only when an event
fires. Hooks run as short-lived processes.

**Privacy.** Hooks see message and caller details, but only the user can put scripts in their own
config folder. Text content is passed only to the `text` and `notification` hooks, and only if
`penger hooks content on` is set; off by default.

**Effort.** S.

### 2. "Was that you?"

**The story.** You left the laptop locked in the office and went for lunch with your phone. Someone
types your password and unlocks it. Your phone buzzes: "Your laptop was just unlocked, and you're
not near it. Was that you?" with **Lock it now** and **Yes, it was me**.

**Why nobody has it.** All the listed ecosystems lock or unlock by proximity; none of them tell you
when the laptop gets unlocked while you're away. Anti-theft tools that do this (such as Prey) go
through a cloud service.

**How it works.** Linux: the daemon already follows the lock screen (`ActiveChanged` on
`org.freedesktop.ScreenSaver`, or logind's session `Unlock` signal) and already knows the phone's
distance. An unlock while the phone has been out of range for more than a minute raises an event on
the existing `/v1/events` stream. **Lock it now** comes back as an ID on `/v1/push`, and the daemon
calls `loginctl lock-session`. Android: an ordinary notification with two actions from the existing
connection. Optional and off by default: a single webcam snapshot, saved only on the laptop.

**Battery and memory.** Zero: both signals are already being watched.

**Privacy.** Low. The snapshot is the sensitive part, so it is a separate opt-in and never leaves
the laptop. It only helps while both devices share a network.

**Effort.** S.

### 3. Walk and talk

**The story.** A call comes in, you take it through the laptop's headset, and halfway through you
need to get up and find a document in the next room. You just walk. As the phone gets a few metres
away, the call moves back to the phone's earpiece. Sit down again and it jumps back to the laptop.

**Why nobody has it.** Apple, Phone Link and KDE Connect let you move call audio by hand. None of
them move it because you walked away.

**How it works.** Linux: call audio already goes over Bluetooth Hands-Free. When the proximity
reading says the phone is leaving during a call, the daemon calls `DisconnectProfile` with the
Hands-Free UUID on the phone's `org.bluez.Device1`; Android then routes the call to the earpiece by
itself. On return it calls `ConnectProfile`. Android: nothing new; the phone already reports call
state.

**Battery and memory.** Zero: it reuses the beacon readings that drive lock and unlock, and acts
only during a call.

**Privacy.** None new.

**Effort.** S. Needs tuning so a short lean back in the chair doesn't flip the audio: require a
steady trend over several seconds.

### 4. Welcome back

**The story.** You come back from a 40 minute meeting and touch the keyboard. Instead of a pile of
stale notifications, you get one card: "While you were away: 2 texts from Mum, a missed call from
Ravi, 9 notifications from Slack and Gmail." Buttons: **Open Texts**, **Call Ravi back**. If you
have Ollama, it adds one line summing up what the texts say.

**Why nobody has it.** Phone Link and KDE Connect show every notification as it arrives, whether
you're there or not. Nobody uses "you were away" as the moment to summarise.

**How it works.** Linux: the daemon already sees the phone leave and return, and the idle monitor
(`daemon/desktop/wayland_idle.py`) sees the first keypress. Between the two it holds notifications
back from the desktop and counts them; on return it shows one card. The Ollama line is lazy and
optional, and builds on the notification summaries already planned in the README. Android: nothing
new.

**Battery and memory.** Zero on the phone. On the laptop a small list while you're away.

**Privacy.** Low. The summary is local; the model is optional.

**Effort.** S.

### 5. Lock your secrets when you leave

**The story.** You keep the screen lock relaxed at home, but you never want your password manager
open while you're out of the room. When the phone walks away, KeePassXC locks its databases, the
SSH agent forgets its keys, and the GNOME keyring or KWallet locks. You unlock them again as usual
when you need them.

**Why nobody has it.** Proximity lock elsewhere is all-or-nothing: the whole screen locks. Nobody
locks just the secrets.

**How it works.** Linux: on the existing walk-away event, the daemon calls a fixed allow-list:
`lockAllDatabases` on KeePassXC's D-Bus interface, `ssh-add -D`, `gpgconf --reload gpg-agent`,
`Lock` on `org.freedesktop.secrets` or `close` on KWallet. Each one is a checkbox; nothing is a free
command. Android: nothing.

**Battery and memory.** Zero.

**Privacy.** Improves it. Defaults to off only so it never surprises someone mid-task.

**Effort.** S.

### 6. At my desk, on my way out

**The story.** On the bus you think "reply to the landlord email when I'm at my desk". You share it
from any app to **Penger: At my desk**. When you next sit down at the laptop, it pops up. It works
the other way too: in any to-do list, an item tagged `@out` ("take the charger") shows on the phone
the moment you walk away from the laptop, and `@desk` items show on the laptop when you arrive.

**Why nobody has it.** Phones have reminders by time and by place (GPS). Nobody has reminders tied to
"I'm at my own computer" or "I just left it".

**How it works.** Android: a share target that appends the text or link to an `Inbox` to-do list
with the `@desk` tag, saved with the existing note sync (works offline, syncs later). When the
laptop announces "phone left" on `/v1/events` (or the connection drops right after the phone was
near), the phone posts the `@out` items as one notification. Linux: on arrival plus the first
keypress, the daemon reads tagged items from `~/Notes/Penger` and shows them; ticking one off edits
the Markdown.

**Battery and memory.** Zero: reacts to presence events and note sync that already happen.

**Privacy.** None new: the items are your own notes.

**Effort.** S-M.

### 7. Travel time zone

**The story.** You land in Berlin. Your phone switches to Central European Time by itself, and the
moment it reconnects, so does your laptop. Calendar, clock and file times are right without opening
Settings.

**Why nobody has it.** Windows and macOS guess time zone from their own location services; Linux
desktops mostly don't, and KDE closed its request as "intentional". None of the phone link apps pass
the phone's time zone along.

**How it works.** Android: the phone already says hello on connect; add `TimeZone.getDefault().id`
to it, and send it again on `ACTION_TIMEZONE_CHANGED` (a broadcast apps may still receive). No
location permission. Linux: if it differs, ask once ("Switch the laptop to Europe/Berlin?"), then
call `SetTimezone` on `org.freedesktop.timedate1`, which polkit lets the active user do on most
distros.

**Battery and memory.** Zero.

**Privacy.** None: the time zone never leaves your two devices.

**Effort.** S.

### 8. Call notes

**The story.** Your accountant calls. Before you answer, the laptop shows the note you keep about
her: the reference number, what you discussed last time. During the call you type in it. Afterwards
the note has a new dated line, "Call, 12 min", and the note is on your phone too.

**Why nobody has it.** Phone Link and Apple show who's calling. Nobody ties a call to your own notes
about that person.

**How it works.** Linux: on the existing incoming-call event the daemon looks for
`~/Notes/Penger/People/<contact name>.md` and opens it in a side panel of the call card (or in the
app's Notes page). On hang-up it appends the date and duration. Android: nothing new; the note syncs
as usual.

**Battery and memory.** Zero.

**Privacy.** Low: notes are already local and already synced.

**Effort.** S.

### 9. A break that knows you moved

**The story.** After 50 minutes of non-stop typing, the phone gives one soft buzz: time to stand up.
It doesn't go away when you tap it. It goes away when you actually walk off with your phone for a
minute or two. Skipping breaks doesn't nag you; it just stops counting.

**Why nobody has it.** Break timers count time. Watches count steps. Nothing checks that you got up
from this desk.

**How it works.** Linux: the idle monitor already reports activity; a counter adds up active time and
resets when the phone has been far for 60 seconds. At the threshold the daemon sends one event.
Android: a low-importance notification from the existing connection, cancelled when the laptop says
you left.

**Battery and memory.** Zero: one counter, no timer thread; it updates on idle-state changes.

**Privacy.** None.

**Effort.** S.

### 10. Status bar module

**The story.** In your Waybar or Polybar you see a tiny phone icon: 64%, 2 unread texts, 1.5 m away.
Click it to open Texts. In your shell prompt, `$(penger status --short)` shows a dot when a text is
waiting.

**Why nobody has it.** KDE Connect has community scripts for Polybar that poll it. Nothing ships a
module, and the scripts poll.

**How it works.** Linux: `penger status --json` prints one line. `penger status --follow` keeps
reading a Unix socket from the daemon and prints a new line only when something changes, which is
exactly what Waybar's `exec` with continuous output expects: no polling. Android: nothing.

**Battery and memory.** Zero on the phone. One tiny reader process per bar.

**Privacy.** Counts and sender names only, never message text.

**Effort.** S.

### 11. Reading mode

**The story.** You're reading a long article and not touching anything. Normally the screen dims
after two minutes. With your phone right next to you, it doesn't. Walk away and it locks as usual.

**Why nobody has it.** Some new Windows laptops use their own presence sensors for this. No phone
link app uses the phone to say "I'm still here".

**How it works.** Linux: while the phone reads as within about a metre, the daemon holds an
`Inhibit` on `org.freedesktop.ScreenSaver` and releases it when the phone moves off. To cover a
phone left on the desk, the hold ends 20 minutes after the last keypress anyway. Android: nothing.

**Battery and memory.** Zero on the phone. On the laptop the screen stays on longer, which costs some
battery; it is off on battery power below 20%.

**Privacy.** Low, but it does delay locking, so it is opt-in.

**Effort.** S.

### 12. Bedtime backup

**The story.** Every night, with the phone on its charger and the laptop plugged in, the day's new
photos and videos copy into `~/Pictures/Phone/2026/12`. You never think about it, and you never pay
for cloud storage.

**Why nobody has it.** Phone Link shows recent photos but doesn't keep them. Samsung's backup goes to
OneDrive. KDE Connect has no automatic backup.

**How it works.** Android: a `JobScheduler` job (no new library) with `setRequiresCharging`,
`setRequiredNetworkType(NETWORK_TYPE_UNMETERED)` and `setRequiresDeviceIdle`. It queries
`MediaStore` for items newer than the last one sent and uploads them through the existing file
transfer. Linux: the daemon files them by date, skips what it already has, and only accepts while
on mains power.

**Battery and memory.** The job runs only on the charger. No service and no wake lock beyond what
`JobScheduler` gives.

**Privacy.** Medium: photos land on the laptop's disk, so it is opt-in and the folder is shown
clearly.

**Effort.** M.

### 13. Print through the laptop

**The story.** A boarding pass on your phone, and the only printer in the house is a USB one plugged
into your laptop. Tap **Print** in any Android app, pick "Your laptop: Brother HL-L2350", done.

**Why nobody has it.** Android only prints to network printers. Printing from the phone through KDE
Connect has been an open request since 2014 (KDE bug 342267). Nobody else offers it.

**How it works.** Android: Penger registers a `PrintService` (`android.printservice`), enabled once
in Settings → Connected devices → Printing. It lists the laptop's printers and sends the job's PDF
over the existing connection. Linux: printers come from `lpstat -e`; the daemon prints with
`lp -d <printer> <file>`, where the printer must be one from that list and the file is its own
temporary file. Nothing the phone sends becomes part of a command.

**Battery and memory.** Zero when nobody prints. Android starts the service only during printing.

**Privacy.** Low: the document goes to your own laptop and printer.

**Effort.** M.

### 14. Ready before your alarm

**The story.** You set your phone's alarm for 7:00 as always. At 6:30 the laptop, which stayed on
overnight, runs system updates, pulls your git repositories and syncs mail, so everything's ready
when you open it. If you'd like it to wake from sleep for this, one setup command allows that.

**Why nobody has it.** Nobody passes the phone's next alarm to the computer.

**How it works.** Android: `AlarmManager.getNextAlarmClock()` needs no permission; the phone sends it
on connect and again on `ACTION_NEXT_ALARM_CLOCK_CHANGED`. Linux: the daemon writes a transient
systemd user timer (`systemd-run --user --on-calendar=...`) for 30 minutes earlier that starts
`penger-before-alarm.target`; you hang your own units off it. Waking from suspend needs `rtcwake`
and a one-time polkit rule, so it is a separate, explained option.

**Battery and memory.** Zero on the phone. The laptop only does work you've asked it to do.

**Privacy.** Only the alarm time crosses over.

**Effort.** M.

### 15. Spending log from bank texts

**The story.** Every "Rs 450 debited from A/c XX1234 at SWIGGY" text quietly turns into a row in
`~/Notes/Penger/Spending/2026-12.md`: date, amount, where, which card. At the end of the month the
note has totals per merchant. Open it in any editor, or in the Notes tab on the phone.

**Why nobody has it.** Budgeting apps that read bank texts send them to their own servers. None of
the phone link apps do anything with the content of texts beyond showing them.

**How it works.** Android: the phone already receives texts; texts from senders that look like banks
(the usual short sender IDs) are flagged in what it already sends. Linux: a small module turns them
into rows with patterns for common banks; with Ollama it also handles odd formats. One-time codes
are recognised and dropped, never stored or logged.

**Battery and memory.** Zero on the phone. On the laptop a regex per bank text; the model loads only
if you turn it on.

**Privacy.** High sensitivity: it's financial data. Off by default, stays on your laptop, and is
excluded from note sync unless you ask.

**Effort.** M.

### 16. Voice jot

**The story.** Walking the dog, you have an idea. Tap the Penger tile, speak for 20 seconds, tap
again. When the phone next reaches the laptop, the words appear as text in your `Inbox` note. No
model installed? The recording is linked in the note instead.

**Why nobody has it.** Voice memo transcription exists on phones and in the cloud. Nobody uses your
own laptop to do it locally and files the result in your notes. (This is different from the
voice commands planned in the README: jot is for notes, not commands.)

**How it works.** Android: a Quick Settings tile starts `MediaRecorder` in a foreground service of
type `microphone`, only while recording, which Android requires. The file waits on the phone until
the laptop is reachable. Linux: if `whisper-cli` (whisper.cpp) is installed, the daemon transcribes
it in a short-lived process and appends the text with the date to `Inbox.md`.

**Battery and memory.** Only while recording on the phone. On the laptop, the model runs once per jot
and exits.

**Privacy.** Low: audio and text stay on your devices. The recording is deleted from the phone once
the laptop has it.

**Effort.** M.

### 17. Desk diary

**The story.** At the end of each day Penger writes a short note: 6 h 20 at the desk, 4 breaks, the
longest stretch 1 h 50, calls with Ravi (12 min) and the bank (4 min). Look back on a week and see
where it went.

**Why nobody has it.** Time trackers watch apps and send it to their servers. Nobody knows when you
were physically at your laptop.

**How it works.** Linux: the daemon already sees arrive, leave, idle and calls. It adds them to a
small daily summary and writes `~/Notes/Penger/Diary/2026-12-10.md` at midnight or at shutdown.
Android: nothing.

**Battery and memory.** Zero.

**Privacy.** Medium: it's a record of your day. Opt-in, and the diary folder is not synced to the
phone unless you ask.

**Effort.** S.

### 18. Warmer, colder

**The story.** The phone is on silent somewhere in the house and Ring doesn't help because it's
buried in a sofa. Open **Find** on the laptop and carry it around: a big meter says warmer as you
get closer, colder as you move away.

**Why nobody has it.** Apple's precise finding needs an iPhone and ultra-wideband. Everyone else only
rings.

**How it works.** Linux: the daemon already reads the beacon's signal strength. The page shows a
smoothed reading with the trend. While the page is open, it asks BlueZ for faster scanning, and goes
back to normal when you close it. Android: nothing; the beacon is already on.

**Battery and memory.** Faster scanning only while the page is open.

**Privacy.** None.

**Effort.** S.

### 19. Search your phone from the launcher

**The story.** Press Alt+Space in KDE, or the Super key in GNOME, and type "tracking number".
Results include the text from the courier, the note where you saved it and yesterday's notification
about it. In a terminal, `penger grep invoice` prints the same.

**Why nobody has it.** Phone Link can search texts inside its own window. Nobody puts texts, notes,
call history and recent notifications into the desktop's own search.

**How it works.** Linux: a KRunner D-Bus runner and a GNOME Shell search provider (both plain D-Bus,
started on demand). Notes are searched on the laptop. Texts and calls are asked from the phone over
the existing connection, only after you have typed 3 or more letters and paused. Android: a
`ContentResolver` query on SMS and the call log, answered and done; nothing indexed in the
background.

**Battery and memory.** A short query on the phone per search. Nothing runs between searches.

**Privacy.** Medium: texts would appear in the desktop search. Opt-in, with texts and calls as
separate switches.

**Effort.** M.

### 20. Touch to send

**The story.** You're looking at a PDF on the laptop and want it on the phone. Lay the phone flat on
the palm rest. A small bubble appears by the cursor: "Send *report.pdf* to phone?" Press Enter. The
same works for the clipboard, or the page open in the browser.

**Why nobody has it.** Huawei's OneHop does this, but only between Huawei devices with an NFC tag on
the laptop. Nobody does it with ordinary Bluetooth, and nobody on Linux.

**How it works.** Linux: during pairing, Penger asks you to lay the phone on the palm rest once and
records its signal strength. Later, a reading that strong, held for 2 seconds, triggers the bubble.
What to offer comes from the focused window (the file open in the editor or viewer through the
desktop backend, or the browser extension planned for handoff), else the clipboard. Sending reuses
the file transfer. Android: nothing new.

**Battery and memory.** Zero: same beacon readings.

**Privacy.** Low: nothing is sent until you confirm on the laptop.

**Effort.** L, mostly because signal strength is noisy and the calibration has to be good enough
that it doesn't pop up by mistake.

---

## From other ecosystems

These ideas exist elsewhere in some form, and are already planned or being built for Penger.

- **Battery panel:** the phone's battery level and charging state on the laptop.
- **Pause media on calls:** laptop music and video pause when the phone rings.
- **Ring the laptop:** make the laptop play a sound from the phone.
- **`penger notify` / `penger done`:** send a notification to the phone from scripts, or when a long command finishes.
- **Phone timers:** start and see the phone's timers from the laptop.
- **Desk mode Do Not Disturb:** the phone goes quiet while you're at the laptop.
- **Focus sync:** Do Not Disturb on one device turns it on for the other.
- **Meeting guard:** hide notification content while you share your screen or are in a call.
- **Wi-Fi place profiles:** settings that change with the Wi-Fi network you're on.
- **Suspend on walk-away:** the laptop sleeps, not just locks, when you've been gone a while.
- **One-time code copy:** login codes from texts go straight to the laptop's clipboard.
- **Image clipboard:** copy and paste images, not just text.
- **Wi-Fi password share:** send the laptop's Wi-Fi details to the phone, or the reverse.
- **Hotspot auto-join:** the laptop joins the phone's hotspot without asking.
- **Data saver:** the laptop holds back big downloads while it's on the phone's hotspot.
- **Reverse hotspot:** the laptop shares its connection with the phone.
- **Media remote:** control the laptop's music and video from the phone.
- **Live activities:** ongoing phone notifications (a delivery, a ride, a timer) as live cards on the laptop.
- **Recent photos:** the phone's latest photos one click away on the laptop.
- **Take a photo or scan from the laptop:** use the phone's camera and get the result on the laptop.
- **Recent calls:** the phone's call history on the laptop.
- **Run commands:** buttons on the phone that run chosen commands on the laptop.
- **CompanionDeviceManager:** let Android know the laptop is a companion, for steadier background work.
- **Walk-away handoff and browser extension:** what you were reading continues on the phone when you leave.
- **Browse phone files:** open the phone's storage from the laptop's file manager.
- **Left-behind alert:** the phone warns you when you walk away without the laptop, or the other way round.
- **Last seen:** where and when the two devices were last together.
- **Phone as touchpad, keyboard or presentation clicker.**
- **Laptop keyboard into the phone:** type on the phone with the laptop's keyboard.
- **Phone microphone:** use the phone as the laptop's microphone.
- **Approve `sudo` with the phone.**
- **Phone as webcam.**
- **Screen mirroring:** see and control the phone's screen on the laptop.
