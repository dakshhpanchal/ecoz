<p align="center">
  <img src="docs/img/ecoz-cat.png" alt="ecoz the penguin in six moods: idle, waving, asleep, cheering, alert and busy" width="560">
</p>

# ecoz

**Your Android phone and your Linux laptop, working as one.** Texts, notifications, files, the
clipboard, calls, notes and to-do lists, plus locking and unlocking the laptop as you walk away and
come back. Everything travels directly between your two devices over your own Wi-Fi: no account, no
cloud, no server in between.

Works on **KDE Plasma** and **GNOME**, on Wayland and X11, with **Android 10 or newer**.

<p align="center">
  <img src="docs/img/app-home.png" alt="The ecoz app's Home page: ecoz, both batteries, quick actions, now playing, latest notifications, to-dos and today's numbers" width="560">
</p>

---

## What it does

Most of ecoz works in the background with no window open. The **ecoz app** is there for when you
sit down to do something with your phone, and the **tray icon** puts the everyday actions one click
away.

| | |
|---|---|
| **Home** | The app opens on Home: **ecoz** the penguin, who waves when the phone connects, sleeps when it's away, looks alert on a call or a low battery and cheers when a file lands. Under him: both batteries, quick actions (send the clipboard, ring, take a photo, scan a page, a timer), what's playing, your latest phone notifications, your `@desk` to-dos and today's numbers (time at your desk, files moved, texts and replies, to-dos done, a day streak). The phone app has the same Home. |
| **Command palette** | **Ctrl+K** in the app: type to jump to a page, run a quick action or flip any setting. |
| **Texts**  | Read and answer your phone's SMS conversations from the laptop. |
| **Notifications** | Phone notifications appear on the laptop with the sender's photo and their buttons. Reply right from the notification, or from the app's Notifications tab. Dismiss one on the phone and it disappears here too. |
| **Notes and to-do lists** | Kept on both devices and editable on either, even when they're apart. They sync as soon as the phone connects. If the same note changed on both, you get both versions: nothing is ever lost. On the laptop they are plain Markdown files in `~/Notes/ecoz`, so any editor works too. |
| **Files** | Drag files onto the app, right-click **Send to Phone** in Dolphin or Files, or use the phone's Share sheet. Each side asks before saving (you can turn that off). Big files show a progress window, and the notification at the end has **Open** and **Show in Folder**. Choose the save folder on the app's Files page. Fast: tens of MB/s on a good Wi-Fi link. |
| **Clipboard** | Copy on the laptop, paste on the phone: text and images (up to 10 MB). Getting the phone's clipboard takes one tap on the phone, because Android doesn't let apps read it in the background; to put a picture on the laptop's clipboard, use Share → **Copy to laptop**. |
| **Login codes** | A one-time code that reaches your phone by text or notification pops up on the laptop with a **Copy code** button, or goes straight to the clipboard if you like. It stays out of clipboard history and is cleared after a minute. Off by default: see [Login codes](docs/login-codes.md). |
| **Calls** | See who's calling, answer, decline or hang up from the laptop, and dial a number. The Calls page lists your recent calls with contact names, each with **Call back** and **Text** buttons; the list is fetched when you open the page and never stored on the laptop. Pair the phone over Bluetooth once to hear calls through the laptop. Music and videos playing on the laptop pause while the phone rings and resume when the call ends. |
| **Recent photos** | The app's Photos page shows the phone's newest photos and screenshots. Click one for the full photo, then copy it, save it or drag it out. A new screenshot offers **Copy screenshot**. Off by default: see [Photos](docs/photos.md). |
| **Phone camera** | **Take Photo** or **Scan Document** on the laptop (or `ecoz photo` / `ecoz scan`) opens the phone's camera with one tap; the picture lands on the laptop's clipboard and in `~/Pictures/Phone`. Scans are straightened when OpenCV is installed. See [Photos](docs/photos.md#take-a-photo-or-scan-a-page-from-the-laptop). |
| **Lock and unlock** | The laptop locks when your phone walks away and unlocks when you come back with it, but only if the phone itself is unlocked and proves it with a key kept in its secure hardware. |
| **Media remote** | What plays on the laptop shows on the phone as a media notification with play, pause, skip and a seek bar. What plays on the phone shows in the laptop's media controls (KDE's and GNOME's media widgets), and the keyboard's media keys work it. Covers travel as small thumbnails, only when the track changes. On by default; the phone's side needs notification access. |
| **Live activities** | Ongoing phone notifications with a progress bar or a clock (a delivery, a ride, a timer, directions) show on the laptop as one notification that updates in place, and in the app's sidebar and the tray. They go away when they end on the phone. Off by default: see [Live activities](docs/live-activities.md). |
| **Find my phone** | Ring the phone at full volume, even on silent. |
| **Find my laptop** | Ring the laptop from the phone app or its **Ring laptop** Quick Settings tile. It plays a loud alarm with the volume turned up for up to a minute; stop it from its notification or from the phone. |
| **Battery** | Each device shows the other's battery: the app's sidebar and the tray on the laptop, the app and the ecoz notification on the phone. The laptop tells you when the phone drops to 15% so you can plug it in, and the phone tells you when the laptop does. An optional reminder to unplug the phone at 80% helps its battery last. |
| **Wi-Fi passwords** | Send a Wi-Fi network the laptop knows, password included, to the phone. The phone asks before saving it. See [Sharing Wi-Fi](docs/wifi-sharing.md). |
| **Hotspot** | When the laptop loses internet and your phone is close, the phone offers a one-tap shortcut to its hotspot switch. Android doesn't let apps switch the hotspot on by themselves, so you still flip the switch; the laptop joins the moment it's on. Off by default: see [Connectivity](docs/connectivity.md#the-hotspot-request) to set it up. |
| **Data saver** | On the phone's hotspot, the laptop marks the connection metered and pauses automatic updates, Flatpak update timers and Syncthing, then resumes them when it leaves. The app and tray show the data used. On by default: see [Connectivity](docs/connectivity.md#data-saver-on-the-phones-hotspot). |
| **Internet for the phone** | When the phone has no internet and the laptop is online through Ethernet or a second Wi-Fi card, the laptop starts a private hotspot and the phone joins it by itself. The password is worked out on each device from the pairing secret, never sent. Off by default: see [Connectivity](docs/connectivity.md#using-the-laptops-internet-on-the-phone). |
| **Desk mode** | While your phone is beside the laptop and you're using it, the phone stays quiet (starred contacts' calls and alarms still ring) and its notifications show on the laptop. See [Quiet and focus](docs/focus.md). |
| **Meeting guard** | While the laptop's camera or microphone is in use, the phone stays quiet, and an incoming call offers **Reply: In a Meeting** on the laptop. Off by default. See [Quiet and focus](docs/focus.md#meetings). |
| **Places** | Mark Wi-Fi networks Home, Trusted or Public. On a public network the laptop locks sooner when the phone walks away, hides notification content and always asks before accepting files. See [Quiet and focus](docs/focus.md#places). |
| **Suspend when you stay away** | After the laptop locked because your phone left, it suspends if the phone stays away (15 minutes by default). Off by default: `ecoz suspend on`. |
| **Lock your secrets** | When your phone walks away, KeePassXC locks, the SSH agent forgets its keys, gpg-agent forgets its passphrases and the keyring or KWallet locks, even if the screen doesn't. Each is off by default. See [Lock your secrets](docs/lock-secrets.md). |
| **Laptop commands** | Lock, suspend or mute the laptop from the phone app or a Quick Settings tile, or run your own commands from `commands.toml`. The phone only picks from the laptop's list. See [Laptop commands](docs/phone-commands.md). |
| **Hooks** | Your own scripts and systemd units run when the phone arrives or leaves, rings, or gets a text or notification; the same moments are D-Bus signals too. See [Hooks](docs/hooks.md). |
| **Status bar** | `ecoz status --follow` puts the phone's battery, texts and calls in Waybar or Polybar, updated the moment something changes, without polling. See [Status bar](docs/status-bar.md). |
| **Do Not Disturb in step** | Switch on Do Not Disturb on either device and the other goes quiet too. See [Quiet and focus](docs/focus.md). |
| **Was that you?** | When the laptop is unlocked, or a wrong password is typed, while your phone is away from it, the phone asks you, with **Lock it now** and **It was me**. Needs proximity. See [Coming and going](docs/coming-and-going.md). |
| **Walk and talk** | Get up during a call you hear through the laptop and the call moves back to the phone; sit down again and it comes back. See [Coming and going](docs/coming-and-going.md#walk-and-talk). |
| **Welcome back** | Come back after a while and one card on the laptop sums up the texts, missed calls and notifications you missed, with **Open Texts** and **Call back**. Optionally one line about what the texts say, from a local Ollama (off by default). See [Coming and going](docs/coming-and-going.md#welcome-back). |
| **Browser extension** | **Send tab to phone**, **Send all tabs** and right-click **Send link / selection to phone** in Firefox and Chrome-family browsers, plus a list of the links the phone sent here lately. The extension has no network access; a small helper the browser starts on demand talks to ecoz. See [Browser extension](docs/browser.md). |
| **Continue on phone** | Walk away from the laptop and the phone offers the page you had open, or the video you were watching where you left it (a YouTube link with the time). Asked once, when you leave. Off by default: see [Browser extension](docs/browser.md#continue-on-phone-when-you-walk-away). |
| **Phone files** | Browse a folder you share from the phone as **Phone** in Files or Dolphin, over the existing connection; the phone never listens on the network. Read-only unless you allow changes on both sides. Off by default: see [Phone files](docs/phone-files.md). |
| **Laptop left behind** | Walk away from the laptop anywhere but Home and the phone says so. The laptop sends a small beacon; the phone's Bluetooth chip watches for it without waking the phone. Off by default: see [Around you](docs/around-you.md). |
| **Last seen** | Each device remembers when it last saw the other; the laptop also notes the Wi-Fi network and signal, the phone optionally its rough location (off by default). Kept only on the device. See [Around you](docs/around-you.md#last-seen). |
| **At my desk, on my way out** | To-dos tagged `@desk` pop up on the laptop when you sit down, `@out` ones on the phone when you leave. Share anything to **At my desk** on the phone to add it. See [Around you](docs/around-you.md#at-my-desk-on-my-way-out). |
| **Travel time zone** | When the phone changes time zone, the laptop asks once and follows. Off by default: see [Around you](docs/around-you.md#travel-time-zone). |
| **Call notes** | When someone calls, their note in `~/Notes/ecoz/People` opens; after the call it gets the date and length. Off by default: see [Around you](docs/around-you.md#call-notes). |
| **Stand-up nudge** | After a long stretch at the laptop the phone suggests a break, and the reminder clears once you've really walked off with it. Off by default: see [Around you](docs/around-you.md#stand-up-nudge). |
| **Reading mode** | With the phone right beside the laptop, the screen doesn't dim while you read; walk away and it locks as usual. Off by default: see [Around you](docs/around-you.md#reading-mode). |

<p align="center">
  <img src="docs/img/app-texts.png" alt="Texts: a conversation" width="49%">
  <img src="docs/img/app-notifications.png" alt="Phone notifications with Reply buttons" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-notes.png" alt="Notes: a to-do list being edited" width="49%">
  <img src="docs/img/app-files.png" alt="Files: drop files to send them, and recent transfers" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-settings.png" alt="Settings in six sections" width="49%">
  <img src="docs/img/app-settings-search.png" alt="Settings search narrowing the list as you type" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-palette.png" alt="The Ctrl+K command palette" width="49%">
  <img src="docs/img/app-home-light.png" alt="Home in the light theme" width="49%">
</p>

*Phone screenshots are coming soon. The phone app has the same Home, themes and grouped Settings.*

---

## Install

### What you need

- **Laptop:** Linux with KDE Plasma or GNOME. Python 3, PyGObject, GTK 4, libadwaita 1.5 or newer,
  OpenSSL, Avahi and libnotify. BlueZ for lock and unlock; `python3-cryptography` for unlock.
- **Phone:** Android 10 or newer.
- **Network:** both on the same Wi-Fi, or the laptop on the phone's hotspot. The phone finds the
  laptop through mDNS, so different networks, guest Wi-Fi with client isolation and VPNs don't work.
  Lock, unlock and the hotspot request use Bluetooth and work without a shared network. Details in
  [Connectivity](docs/connectivity.md).

```bash
# Debian / Ubuntu
sudo apt install python3-gi python3-cryptography gir1.2-gtk-4.0 gir1.2-adw-1 \
                 openssl avahi-daemon libnotify-bin xdg-utils
# Fedora
sudo dnf install python3-gobject python3-cryptography gtk4 libadwaita openssl avahi libnotify xdg-utils
# Arch
sudo pacman -S python-gobject python-cryptography gtk4 libadwaita openssl avahi libnotify xdg-utils
```

On **GNOME**, clipboard sync also needs the [GSConnect](https://extensions.gnome.org/extension/1319/gsconnect/)
extension enabled (no pairing in GSConnect is needed; ecoz only uses its clipboard bridge). On
**KDE Plasma** it works out of the box through Klipper.

### The laptop

```bash
git clone https://github.com/dakshhpanchal/ecoz.git
cd ecoz
./install.sh
```

The installer needs no `sudo`. It links the `ecoz` command into `~/.local/bin`, installs a systemd
user service that starts with your desktop session, adds **ecoz** to your app menu, and adds
**Send to Phone** to Dolphin and Files. It says what is missing, if anything.

### The phone

Build the app with JDK 17 (a full JDK: a runtime-only Java has no compiler) and install it over USB
with USB debugging switched on:

```bash
cd android
JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64 ./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### Pair them

1. On the laptop, run `ecoz pair` (or open the app: **Settings → Pair a Phone…**).
2. In the ecoz app on the phone, tap **Scan QR code**.
3. On the phone, turn on **Receive from laptop**, then whichever features you want: notification
   mirroring, texts, calls, proximity, unlock.
4. If the phone offers **Keep ecoz connected**, tap **Choose laptop** and pick the laptop (it must
   be paired with the phone over Bluetooth). Android then keeps ecoz running without you changing
   its battery settings. See [Keeping ecoz running](docs/companion.md).

The QR code is a password for your laptop: it closes by itself after five minutes, and nobody else
should photograph it.

---

## Using it

### The app

Open **ecoz** from your app menu, or run `ecoz app`. The sidebar shows whether your phone is
connected and has a **Ring** button. Pages: **Home**, **Texts**, **Notifications**, **Notes**,
**Files**, **Clipboard**, **Calls**, **Photos** and **Settings**.

- **Home** is the first page: ecoz, batteries, quick actions, now playing, latest notifications,
  `@desk` to-dos and today's numbers. Tick a to-do right there.
- **Ctrl+K** opens the command palette: start typing "files" or "hotspot" and press Enter to go to
  a page, run an action or flip a switch.
- **Settings** is grouped into six sections with a search field at the top, and holds the
  **Accent colour** choice: **ecoz** (coral, the default), **System accent** or **Ice**,
  in light or dark to match your desktop.
- **Stats** on Home are small daily counts kept in `~/.config/ecoz/stats.json` on the laptop
  only. The counters reset at midnight, the streak carries on, and nothing leaves your devices.

Settings holds only the laptop's own switches. The phone's switches live in the phone app; where a
laptop feature needs one of them, the app says which. Closing the window quits the app (it uses
about 55-60 MB while open); everything in the background keeps working.

### The tray icon

Turn it on in **Settings → Show tray icon** (it then starts at every login) or run `ecoz tray`.

- whether the phone is connected right now
- **Send Clipboard to Phone**, **Get Phone's Clipboard**, **Ring My Phone** / **Stop Ringing**
- shortcuts to **Texts**, **Notifications**, **Notes**, **Files** and **Calls**
- quick switches: **Share What I Copy**, **Lock When Phone Walks Away**, **Ask Before Accepting Files**
- **Pair a Phone…**, **Settings…**, **Hide Tray Icon**

### The command line

Everything is also a command, handy for keyboard shortcuts and scripts:

| Command | What it does |
|---|---|
| `ecoz app [page]` | Open the app, optionally on `texts`, `notifications`, `notes`, `files`, `clipboard`, `calls`, `photos`, `settings` or `pair` |
| `ecoz pair` | Show the pairing QR code (and print the code in a terminal) |
| `ecoz forget` | Unpair: the phone is refused until it pairs again |
| `ecoz send [text or link]` | Send text or a link to the phone; with nothing, sends your clipboard |
| `ecoz pull` | Ask the phone for its clipboard |
| `ecoz send-file <file>...` | Send files to the phone |
| `ecoz ring [stop]` | Ring the phone, or stop it |
| `ecoz call <number>` | Dial a number from the phone |
| `ecoz calls` | The phone's recent calls, with names from its contacts |
| `ecoz answer` / `decline` / `hangup` | Handle the phone's current call |
| `ecoz audio [connect]` | Check or connect Bluetooth call audio |
| `ecoz sms` | Open the app on Texts |
| `ecoz settings` | Open the app on Settings |
| `ecoz tray` | Show the tray icon |
| `ecoz sync [on\|off]` | Automatic clipboard sharing |
| `ecoz images [on\|off]` | Share copied images too |
| `ecoz confirm [on\|off]` | Ask before accepting files from the phone |
| `ecoz folder [path\|reset]` | Show or choose where files from the phone are saved |
| `ecoz codes [on\|off]` | Copy login codes from the phone without asking |
| `ecoz proximity [on\|off]` | Listen for the phone's Bluetooth beacon |
| `ecoz presence` | How near the phone is, with signal strength |
| `ecoz autolock [on\|off]` | Lock when the phone walks away |
| `ecoz unlock [on\|off\|forget\|status]` | Unlock with the phone |
| `ecoz hotspot [on\|off\|test]` | Ask the phone for a hotspot when offline |
| `ecoz notify <text>` | Show a notification on the phone (text can also come from standard input) |
| `ecoz done -- <command...>` | Run a command, then tell the phone whether it worked and how long it took; exits with the command's own code |
| `ecoz timer <20m\|1h30m\|90s> [label]` | Set a timer on the phone: one tap on its notification starts it in the phone's Clock app |
| `ecoz media [on\|off]` | Pause music and videos during phone calls (on by default) |
| `ecoz live [on\|off\|allow\|deny\|clear]` | Live activities from the phone, and which apps may show them |
| `ecoz remote [on\|off]` | The media remote, both ways (on by default) |
| `ecoz battery [alerts\|unplug] [on\|off]` | Both batteries; low-battery alerts (on by default) and the 80% unplug reminder (off) |
| `ecoz wifi [share [ssid]]` | List saved Wi-Fi networks, or send one to the phone |
| `ecoz hotspot network [<name>\|auto]` | Which saved Wi-Fi is the phone's hotspot (learned by itself) |
| `ecoz datasaver [on\|off]` | Save the phone's data while on its hotspot |
| `ecoz share-internet [on\|off]` | Start a hotspot for the phone when it has no internet |
| `ecoz desk [on\|off]` | Desk mode: phone quiet while you work beside it |
| `ecoz meeting [on\|off]` | Phone quiet while the camera or microphone is in use |
| `ecoz place [home\|trusted\|public\|forget]` | Mark the current Wi-Fi network |
| `ecoz suspend [on\|off\|<minutes>]` | Suspend when the phone stays away after auto-lock |
| `ecoz dnd-sync [on\|off]` | Keep Do Not Disturb in step on both devices |
| `ecoz was-that-you [on\|off]` | Ask on the phone when the laptop is unlocked while you're away (on by default) |
| `ecoz walk-talk [on\|off]` | Move a call back to the phone when you walk away from the laptop (on by default) |
| `ecoz walk-talk-return [on\|off]` | Bring the call back to the laptop when you return (on by default) |
| `ecoz welcome [on\|off]` | The "Welcome back" card after you were away (on by default) |
| `ecoz welcome-ollama [on\|off]` | Add a one-line summary of missed texts from a local Ollama (off by default) |
| `ecoz photos` | List the phone's newest photos |
| `ecoz photo` / `ecoz scan` | Take a photo or scan a page with the phone; it lands on the clipboard and in `~/Pictures/Phone` |
| `ecoz screenshots [on\|off]` | Offer **Copy screenshot** when the phone takes one (on by default) |
| `ecoz secrets [<item> on\|off\|lock]` | Lock KeePassXC, SSH keys, GPG passphrases or the keyring when the phone walks away (each off by default). See [Lock your secrets](docs/lock-secrets.md) |
| `ecoz commands [on\|off]` | The commands the phone can run on the laptop (on by default). See [Laptop commands](docs/phone-commands.md) |
| `ecoz status [--json\|--follow\|--short]` | The phone's status; `--follow` prints a JSON line per change for Waybar or Polybar. See [Status bar](docs/status-bar.md) |
| `ecoz hooks [content [on\|off]]` | List your hook scripts; let them see message text (off by default). See [Hooks](docs/hooks.md) |
| `ecoz handoff [on\|off]` | Offer what you were reading or watching on the phone when you walk away (off by default). See [Browser extension](docs/browser.md#continue-on-phone-when-you-walk-away) |
| `ecoz phone-files [on\|off\|write on\|off\|open\|close]` | Browse the phone's shared folder in the file manager (off by default; changes off too). See [Phone files](docs/phone-files.md) |
| `ecoz left-behind [on\|off]` | Warn on the phone when you leave the laptop behind, away from Home (off by default). See [Around you](docs/around-you.md) |
| `ecoz lastseen [on\|off]` | When and where the laptop last saw the phone (recording is on by default) |
| `ecoz desk-todos [on\|off]` | Show `@desk` to-dos when you sit down at the laptop (on by default) |
| `ecoz stats [--json]` | Today's numbers: desk minutes, files, texts, replies, to-dos done and your streak. Local only, reset at midnight |
| `ecoz timezone [on\|off\|always]` | Follow the phone's time zone, asking first or always (off by default) |
| `ecoz call-notes [on\|off]` | Open a caller's note in `People/` and log the call in it (off by default) |
| `ecoz standup [on\|off\|<minutes>]` | Suggest a break after this long at the laptop (off by default) |
| `ecoz reading [on\|off]` | Keep the screen on while the phone is beside you (off by default) |

---

## Privacy and security

- **Nothing leaves your network.** No accounts, no servers, no analytics. The phone talks to the
  laptop directly over your Wi-Fi or its own hotspot.
- **Encrypted and pinned.** Every connection uses TLS. The phone pins the laptop's certificate when
  you pair, and every request carries a random secret token. `ecoz forget` makes a new one.
- **Asks before acting.** Files are only saved after you accept them; only `http`/`https` links are
  ever opened; calls can only be placed by programs on the laptop itself.
- **A beacon nobody else can follow.** The Bluetooth proximity beacon changes every 30 seconds and
  only your laptop can recognise it. It carries no name and no location.
- **Unlocking needs all of it:** your phone right next to the laptop, the phone itself unlocked, a
  signature from a key that never leaves the phone's secure hardware, and someone touching the laptop.
- **Little kept on disk.** Texts and notifications stay on the phone; the laptop only shows them.
  What ecoz keeps lives in a few plain places:

| Where | What |
|---|---|
| `~/.config/ecoz` | The laptop's certificate, the pairing token, your settings and today's stats |
| `~/Notes/ecoz` | Your synced notes and to-do lists, as Markdown |
| `~/Downloads/phone` | Files received from the phone |
| `~/.cache/ecoz` | App icons and photos shown in notifications, and the last few full photos you opened from the phone |

---

## Development

```text
daemon/
  ecoz_daemon.py    the background service and the `ecoz` command
  ecoz_app.py       the desktop app (pages in ecoz_ui/)
  ecoz_tray.py      the tray icon
  ecoz_notes.py     notes storage and sync
  desktop/            KDE Plasma, GNOME and generic desktop backends
android/              the phone app (Kotlin, Jetpack Compose)
integrations/         app launcher, Dolphin and Files menu entries
tests/                unit tests
```

```bash
python3 -m unittest discover -s tests        # run the tests
python3 -I daemon/ecoz_daemon.py serve     # run the service from the source tree
python3 -I daemon/ecoz_app.py              # run the app from the source tree
```

New features keep ecoz nearly free while idle: see [Performance](docs/performance.md) for the
measured costs and the rules (no polling, no new threads, nothing done for a phone that isn't there).

### Planned

- A small animated penguin on the desktop that reacts to your phone
- Notification summaries, powered by a local model ([Ollama](https://ollama.com/))
- Push-to-talk voice commands with local speech recognition
- Sending whole folders, more than one phone, and media controls

---

## License

MIT. See [LICENSE](LICENSE).

Forked from [ecoz](https://github.com/dakshhpanchal/ecoz) by **Daksh Panchal** (MIT).
