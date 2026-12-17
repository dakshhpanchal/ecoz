# Around you

Small helpers that react when you come, go, travel or take a call. Each one reacts to something
Penger already notices (the phone's beacon, the lock screen, a call, a connection), so none of them
adds a polling loop, a background service or a wake lock. Laptop switches are in **Settings → Around
you** and on the command line; phone switches are on the **Around you** card in the phone app.

## Laptop left behind

You get up from a café table with your phone and walk off. Half a minute later the phone says
**Laptop left behind**.

- The laptop sends a small Bluetooth beacon of its own while it's awake. Like the phone's, it carries
  only a tag that changes every 30 seconds and that only your phone can recognise.
- The phone doesn't scan for it. It hands Android one background scan that runs in the Bluetooth chip
  and wakes Penger only when the beacon is first heard and when it disappears. Phones whose Bluetooth
  chip can't do that say so on the card, and the switch stays off.
- It stays quiet when the laptop is on a network you marked **Home** (`penger place home`, or
  **Settings → Places**). The laptop tells the phone which kind of place it's in; the phone needs no
  location for this.
- Closing the lid is fine: the laptop tells the phone it is going to sleep, so its beacon stopping
  doesn't count. (That message needs the phone to be connected at the time.)

Off by default. Switch it on in the phone app (that switches the laptop's beacon on too), in
**Settings → Around you**, or with `penger left-behind on`. The phone needs the **Nearby devices**
permission.

## Last seen

"Where did I leave it?" Each device remembers when it last saw the other.

- The laptop keeps when it last saw the phone (its beacon or its connection), on which Wi-Fi network,
  and how strong the phone's signal was. `penger lastseen` prints it; **Settings → Around you** shows
  it too. It's written to disk only when the phone goes out of sight, so a phone lying beside the
  laptop all day costs nothing.
- The phone keeps when it last saw the laptop: its connection ending, or, with **Laptop left
  behind** on, its beacon disappearing. The **Around you** card shows it.
- On the phone, **Remember where I last saw it** (off by default) adds Android's last known rough
  location at that moment, with a **Show where on a map** button. It never switches GPS on; when
  Android has no recent location, there is none. Android may give it only while the app is open,
  unless Penger's location access is set to **Allow all the time**.

Nothing leaves the device that recorded it. The laptop's recording is on by default;
`penger lastseen off` stops it.

## At my desk, on my way out

On the bus you think "reply to the landlord when I'm at my desk". Share it from any app to **At my
desk**: it lands in an **Inbox** list as `- [ ] reply to the landlord @desk`, saved on the phone
first and synced like any note.

- **@desk** items in any note or list pop up on the laptop when you arrive with the phone (its beacon
  comes near, or you unlock with it beside you) and touch the keyboard. Each has a **Done** button
  that ticks it off in the Markdown file; the phone gets the change at the next sync.
- **@out** items show on the phone when you leave the laptop: when the laptop sees the phone walk
  away, when the laptop's beacon disappears (with **Laptop left behind** on), or when the connection
  ends after a while together. They come from the phone's own copy of the notes.
- Each shows at most once every half hour. Only open items you tagged yourself ever show.

On by default. Laptop: `penger desk-todos on|off` or **Settings → Around you**; phone: **@out
to-dos when I leave** on the **Around you** card.

## Travel time zone

You land in Berlin. The phone switches to Central European Time by itself, and the next time it
connects, the laptop asks: "Switch the laptop from Europe/London to Europe/Berlin?" with **Switch**
and **Always switch**.

- The phone sends only its time zone's name, when it connects and when Android changes the zone. No
  location permission is involved.
- The laptop accepts only zone names installed in `/usr/share/zoneinfo`, and switches through
  `org.freedesktop.timedate1`, which polkit allows for the person at the computer on most
  distributions (some show a password prompt).
- It asks once per new zone; **Always switch** stops the asking.

Off by default: `penger timezone on`, `penger timezone always`, or **Settings → Around you**.

## Call notes

Your accountant calls. Before you answer, the note you keep about her opens on the laptop: the
reference number, what you talked about last time. You jot in it during the call, and afterwards it
has a new line: `- 10 Dec 2026 14:02, call, 12 min`.

- Keep one note per person in `~/Notes/Penger/People/`, named as the contact is on the phone
  (`People/Anna Berg.md`). It opens in your usual Markdown editor. People without a note are left
  alone; nothing is created for them.
- Only answered calls are logged. It needs **Calls on the laptop** on in the phone app, so the laptop
  hears about calls and gets the contact's name.
- The People folder sits beside your synced notes but isn't synced to the phone (note sync covers
  only the top folder), so these notes stay on the laptop.

Off by default: `penger call-notes on`, or **Settings → Around you**.

## Stand-up nudge

After 50 minutes at the laptop, the phone gives one soft, silent notification: time to stand up. A
tap doesn't clear it. It goes away when you actually walk off with the phone for a minute, and the
count starts again. Skipping a break doesn't nag; it just stops counting.

- Only time you're using the laptop counts. Five minutes untouched counts as a break too, so it works
  without proximity.
- When the phone isn't connected, the reminder shows on the laptop instead.
- No timer of its own: it rides on the laptop's existing once-a-second beacon check and asks for idle
  time once a minute, only while switched on.

Off by default: `penger standup on`, `penger standup 30` for another length, or **Settings → Around
you**.

## Reading mode

You're reading a long article and not touching anything. Normally the screen would dim after a few
minutes; with your phone right beside the laptop, it doesn't. Walk away with the phone and it locks
as usual.

- While the phone reads as near, the laptop holds the screensaver off (`org.freedesktop.ScreenSaver`
  Inhibit) and lets go the moment the phone moves off.
- A phone left on the desk doesn't keep the screen on forever: the hold ends 20 minutes after your
  last keypress.
- It never holds the screen on while on battery below 20%.

Off by default (it delays the idle lock): `penger reading on`, or **Settings → Around you**. Needs
proximity.
