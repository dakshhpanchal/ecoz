<p align="center">
  <img src="docs/img/ecoz-cat.png" alt="ecoz the cat in six moods: idle, waving, asleep, cheering, alert and busy" width="620">
</p>

<h1 align="center">ecoz</h1>

<p align="center">
  <b>Your Android phone and your Linux laptop, working as one.</b><br>
  Texts, notifications, files, clipboard, calls, notes, and a laptop that locks when you walk away.<br>
  Straight between your two devices over your own Wi-Fi: no account, no cloud, no server.
</p>

<p align="center">
  <a href="https://github.com/dakshhpanchal/ecoz/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/dakshhpanchal/ecoz?color=ff8a65&labelColor=2b3440&style=flat"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/dakshhpanchal/ecoz?color=ff8a65&labelColor=2b3440&style=flat"></a>
  <a href="#install"><img alt="Linux: KDE Plasma and GNOME" src="https://img.shields.io/badge/Linux-KDE%20%7C%20GNOME-ff8a65?labelColor=2b3440&style=flat&logo=linux&logoColor=white"></a>
  <a href="#install"><img alt="Android 10 or newer" src="https://img.shields.io/badge/Android-10%2B-ff8a65?labelColor=2b3440&style=flat&logo=android&logoColor=white"></a>
  <a href="https://github.com/dakshhpanchal/ecoz/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/dakshhpanchal/ecoz?color=ff8a65&labelColor=2b3440&style=flat"></a>
</p>

<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#on-or-off-out-of-the-box">On or off</a> ·
  <a href="#install">Install</a> ·
  <a href="#using-it">Using it</a> ·
  <a href="#privacy-and-security">Privacy</a> ·
  <a href="#development">Development</a>
</p>

<p align="center">
  <img src="docs/img/app-home.png" alt="The ecoz app's Home page: the cat, both batteries, quick actions, now playing, latest notifications, to-dos and today's numbers" width="640">
</p>

> **Status: early, and moving fast.** Built and tested on Ubuntu 26.04 (GNOME 50, Wayland) with a
> Nothing Phone 3a on Android 16. KDE Plasma is supported too. Other setups may need fixes:
> [issues and pull requests](https://github.com/dakshhpanchal/ecoz/issues) are welcome.

---

## What it does

Most of ecoz runs quietly in the background. The **ecoz app** is there when you sit down to do
something with your phone, the **tray icon** keeps everyday actions one click away, and every feature
is also an `ecoz` command. Meet **ecoz the cat** on Home: it waves when the phone connects, sleeps
when the phone is away, perks up on a call or a low battery, and cheers when a file lands.

### 💬 Messages and notifications

| | |
|---|---|
| **Notifications** | Phone notifications appear on the laptop with the app's icon, the sender's photo and the app's own buttons. **Reply** from the notification or the app's Notifications page, and the reply goes out from the phone. Dismiss one on the phone and it disappears here too. |
| **Texts** | Read and answer your SMS conversations in the app, with contact names from the phone. (RCS chats can't be read by any app.) |
| **Calls** | See who's calling; answer, decline or hang up from the laptop, or dial a number. The Calls page lists recent calls with **Call back** and **Text**, fetched when you open it and never stored. Pair over Bluetooth once to hear calls through the laptop. |
| **Login codes** | A one-time code that reaches the phone pops up on the laptop with **Copy code**, kept out of clipboard history and cleared after a minute. [More](docs/login-codes.md) |
| **Welcome back** | Come back after a while and one card sums up the texts, calls and notifications you missed. |

### 📁 Files, clipboard and photos

| | |
|---|---|
| **Files** | Drag files onto the app, right-click **Send to Phone** in Files or Dolphin, or share to **Send to laptop** on the phone. Each side asks before saving. Big files show a progress window, the "received" notification has **Open** and **Show in Folder**, and you choose the save folder. |
| **Clipboard** | Copy on the laptop, paste on the phone: text and images up to 10 MB. Sending the phone's clipboard back takes one tap, because Android doesn't let apps read it in the background. |
| **Photos** | The Photos page shows the phone's newest photos and screenshots; a new screenshot offers **Copy screenshot**. [More](docs/photos.md) |
| **Phone camera** | **Take Photo** or **Scan Document** on the laptop opens the phone's camera; the picture lands on the laptop's clipboard and in `~/Pictures/Phone`. |
| **Phone files** | Browse a folder you share from the phone as **Phone** in Files or Dolphin. Read-only unless you allow changes on both sides. [More](docs/phone-files.md) |
| **Browser extension** | **Send tab to phone**, **Send all tabs** and **Send link / selection** in Firefox and Chrome-family browsers. [More](docs/browser.md) |
| **Notes and to-dos** | Kept on both devices and editable on either, even apart. Plain Markdown in `~/Notes/ecoz`. If the same note changed on both, you get both versions. |

### 🔒 Coming and going

| | |
|---|---|
| **Lock and unlock** | The laptop locks when your phone walks away, never while you're typing, and unlocks when you come back. Unlocking needs the phone close, the phone itself unlocked, and a signature from a key in its secure hardware. |
| **Lock your secrets** | When the phone leaves, KeePassXC locks, the SSH agent and gpg-agent forget their keys, and the keyring or KWallet locks. [More](docs/lock-secrets.md) |
| **Suspend when you stay away** | After an auto-lock, the laptop suspends if the phone stays away (15 minutes by default). |
| **Was that you?** | If the laptop is unlocked, or a wrong password is typed, while your phone is away, the phone asks, with **Lock it now** and **It was me**. |
| **Walk and talk** | Get up during a call you hear through the laptop and it moves back to the phone; sit down and it comes back. |
| **Continue on phone** | Walk away and the phone offers the page you had open, or the video at the moment you left it. |
| **Laptop left behind** | Leave the laptop anywhere but Home and the phone tells you. |
| **Last seen** | Each device remembers when, and where, it last saw the other. Kept only on the device. |
| **@desk and @out** | To-dos tagged `@desk` pop up when you sit down at the laptop, and `@out` ones on the phone when you leave. |
| **Stand-up nudge, reading mode** | A break suggestion after a long stretch, and a screen that doesn't dim while you read with the phone beside you. |

[Coming and going](docs/coming-and-going.md) · [Around you](docs/around-you.md)

### 🔕 Focus

| | |
|---|---|
| **Do Not Disturb in step** | Switch on Do Not Disturb on either device and the other goes quiet too. |
| **Desk mode** | While the phone sits beside the laptop and you're working, the phone stays quiet (starred contacts and alarms still ring) and its notifications show on the laptop. |
| **Meeting guard** | While the camera or microphone is in use, the phone stays quiet, and a call offers **Reply: In a Meeting**. |
| **Places** | Mark Wi-Fi networks Home, Trusted or Public. On Public the laptop locks sooner, hides notification content and always asks before accepting files. |
| **Media** | Music and videos on the laptop pause while the phone rings. The media remote works both ways: the laptop's player shows on the phone, the phone's in the laptop's media controls. |
| **Live activities** | A delivery, a ride, a timer or directions on the phone show on the laptop as one notification that updates in place. [More](docs/live-activities.md) |

[Quiet and focus](docs/focus.md)

### 📶 Network

| | |
|---|---|
| **Hotspot** | When the laptop loses internet and the phone is close, the phone offers a one-tap shortcut to its hotspot, and the laptop joins the moment it's on. |
| **Data saver** | On the phone's hotspot the laptop marks the connection metered and pauses updates and Syncthing until it leaves. |
| **Internet for the phone** | When the phone has no internet and the laptop does, the laptop starts a private hotspot and the phone joins by itself. |
| **Wi-Fi passwords** | Send a network the laptop knows, password included, to the phone. |
| **Travel time zone** | When the phone changes time zone, the laptop follows. |

[Connectivity](docs/connectivity.md) · [Sharing Wi-Fi](docs/wifi-sharing.md)

### 🛠️ Little helpers

| | |
|---|---|
| **Find my phone, find my laptop** | Ring either one at full volume, even on silent. |
| **Batteries** | Each device shows the other's battery and tells you when it's low. |
| **Timers and alerts** | `ecoz timer 20m tea`, `ecoz notify "done"`, or `ecoz done -- make` to hear on the phone when a long command finishes. |
| **Laptop commands** | Lock, suspend or mute the laptop from the phone, or run your own commands from a list you write. [More](docs/phone-commands.md) |
| **Hooks** | Your own scripts run when the phone arrives, leaves, rings or gets a text. [More](docs/hooks.md) |
| **Status bar** | `ecoz status --follow` feeds Waybar or Polybar the moment something changes. [More](docs/status-bar.md) |
| **Command palette** | **Ctrl+K** in the app: jump to a page, run an action or flip any setting. |

<p align="center">
  <img src="docs/img/app-texts.png" alt="Texts: a conversation" width="49%">
  <img src="docs/img/app-notifications.png" alt="Phone notifications with Reply buttons" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-notes.png" alt="Notes: a to-do list" width="49%">
  <img src="docs/img/app-files.png" alt="Files: drop files to send them, and recent transfers" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-settings-search.png" alt="Settings search narrowing the list as you type" width="49%">
  <img src="docs/img/app-settings-phone.png" alt="The phone's own settings, changed from the laptop" width="49%">
</p>
<p align="center">
  <img src="docs/img/app-palette.png" alt="The Ctrl+K command palette" width="49%">
  <img src="docs/img/app-home-light.png" alt="Home in the light theme" width="49%">
</p>

---

## On or off out of the box

Anything that watches where you are, changes what the laptop does on its own, or reads more of your
phone starts **off**. Turn things on in the app's **Settings** (laptop) or the ecoz app (phone):
either one shows and changes every setting, and a feature that needs both devices has one switch,
kept the same on each. [How settings stay in step](#settings-on-both-devices)

<table>
<tr><th width="50%">✅ On from the start</th><th width="50%">⬜ Off until you turn it on</th></tr>
<tr valign="top"><td>

**Laptop**
- Share what I copy with the phone, images too
- Ask before accepting files
- Show incoming calls *(phone: Calls on the laptop)*
- Battery alerts
- Pause music and videos during calls
- Media remote
- Offer to copy new screenshots *(phone: Recent photos)*
- Keep Do Not Disturb in step
- Desk mode
- Save data on the phone's hotspot
- Let the phone run laptop commands
- Live activities *(phone: Live activities on the laptop)*
- Was that you? *(needs proximity)*
- Walk and talk, and bring the call back
- Welcome back
- Remember where I last saw the phone
- `@desk` to-dos when I sit down

**Phone**
- Sync clipboard from the laptop
- Ask before receiving files
- Share battery with the laptop
- Media remote
- `@out` to-dos when I leave
- Do Not Disturb with the laptop *(once you allow access)*

</td><td>

**Laptop**
- Bluetooth proximity, auto-lock and unlock
- Lock my secrets when I leave
- Suspend when I stay away
- Ask the phone for a hotspot when offline
- Share this laptop's internet with the phone
- Quiet my phone in meetings
- Copy login codes automatically
- Remind me to unplug the phone at 80%
- Continue on phone when I walk away
- Browse my phone's files, and changing them
- Warn me when I leave the laptop behind
- Follow the phone's time zone
- Call notes
- Stand-up nudge
- Reading mode
- Pass message text to hooks
- Sum up missed texts with Ollama
- Tray icon

**Phone**
- Receive from laptop *(you switch it on when pairing)*
- Mirror notifications
- Texts on the laptop
- Calls on the laptop
- Tell the laptop when I'm close
- Let my phone unlock the laptop
- Hotspot for the laptop
- Use the laptop's internet
- Live activities on the laptop
- Login codes on the laptop
- Recent photos on the laptop
- Browse this phone from the laptop, and changes
- Laptop left behind, and last-seen location

</td></tr>
</table>

---

## Install

### What you need

- **Laptop:** Linux with KDE Plasma or GNOME (Wayland or X11). Python 3, PyGObject, GTK 4,
  libadwaita 1.5 or newer, OpenSSL, Avahi and libnotify. BlueZ for lock and unlock, and
  `python3-cryptography` for unlock.
- **Phone:** Android 10 or newer.
- **Network:** the same Wi-Fi, or the laptop on the phone's hotspot. The phone finds the laptop
  through mDNS, so guest Wi-Fi with client isolation and VPNs don't work. Lock, unlock and the
  hotspot request use Bluetooth and need no shared network. [Connectivity](docs/connectivity.md)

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
extension enabled (no pairing in GSConnect; ecoz only uses its clipboard bridge). On **KDE Plasma**
it works out of the box through Klipper.

### 1. The laptop

```bash
git clone https://github.com/dakshhpanchal/ecoz.git
cd ecoz
./install.sh
```

No `sudo` needed. The installer links the `ecoz` command into `~/.local/bin`, adds a systemd user
service that starts with your desktop, puts **ecoz** and its icon in your app menu, and adds
**Send to Phone** to Files and Dolphin. It tells you if anything is missing.

### 2. The phone

Build the app with JDK 17 (a full JDK) and install it over USB with USB debugging on:

```bash
cd android
JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64 ./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

### 3. Pair them

1. On the laptop, run `ecoz pair`, or open the app: **Settings → Pair a Phone…**
2. In the ecoz app on the phone, tap **Scan QR code**.
3. Turn on **Receive from laptop**, then whatever you want: notifications, texts, calls,
   proximity, unlock.
4. If the phone offers **Keep ecoz connected**, tap **Choose laptop**. Android then keeps ecoz
   running without changing its battery settings. [Keeping ecoz running](docs/companion.md)

The QR code is a password for your laptop. It closes by itself after five minutes.

---

## Using it

### The app

Open **ecoz** from your app menu or run `ecoz app`. The sidebar shows whether the phone is
connected, both batteries and a **Ring** button. Pages: **Home**, **Texts**, **Notifications**,
**Notes**, **Files**, **Clipboard**, **Calls**, **Photos** and **Settings**.

- **Ctrl+K** opens the command palette.
- **Settings** has six sections and a search field, and the accent colour: **ecoz** (coral),
  **System accent** or **Ice**, in light or dark to match your desktop.
- The **numbers on Home** (desk time, files, texts, to-dos, streak) stay on the laptop in
  `~/.config/ecoz/stats.json`.

Closing the window quits the app (about 55–60 MB while open);
everything in the background keeps working.

### The tray icon

Turn it on in **Settings → Show tray icon**, or run `ecoz tray`. It shows whether the phone is
connected, and has **Send Clipboard to Phone**, **Get Phone's Clipboard**, **Ring My Phone**,
shortcuts to the app's pages and quick switches.

### The command line

Every feature is also a command, handy for keyboard shortcuts and scripts. `ecoz <feature>` with no
argument shows whether it's on.

<details>
<summary><b>All commands</b></summary>

| Command | What it does |
|---|---|
| `ecoz app [page]` | Open the app, optionally on `texts`, `notifications`, `notes`, `files`, `clipboard`, `calls`, `photos`, `settings` or `pair` |
| `ecoz pair` | Show the pairing QR code (and print the code in a terminal) |
| `ecoz forget` | Unpair: the phone is refused until it pairs again |
| `ecoz send [text or link]` | Send text or a link to the phone; with nothing, sends your clipboard |
| `ecoz pull` | Ask the phone for its clipboard |
| `ecoz send-file <file>...` | Send files to the phone |
| `ecoz folder [path\|reset]` | Show or choose where files from the phone are saved |
| `ecoz ring [stop]` | Ring the phone, or stop it |
| `ecoz call <number>` | Dial a number from the phone |
| `ecoz calls` | The phone's recent calls, with names from its contacts |
| `ecoz answer` / `decline` / `hangup` | Handle the phone's current call |
| `ecoz audio [connect]` | Check or connect Bluetooth call audio |
| `ecoz sms` | Open the app on Texts |
| `ecoz settings` | Open the app on Settings |
| `ecoz tray` | Show the tray icon |
| `ecoz notify <text>` | Show a notification on the phone (text can also come from standard input) |
| `ecoz done -- <command...>` | Run a command, then tell the phone whether it worked and how long it took |
| `ecoz timer <20m\|1h30m\|90s> [label]` | Set a timer on the phone |
| `ecoz photos` | List the phone's newest photos |
| `ecoz photo` / `ecoz scan` | Take a photo or scan a page with the phone; it lands on the clipboard |
| `ecoz wifi [share [ssid]]` | List saved Wi-Fi networks, or send one to the phone |
| `ecoz status [--json\|--follow\|--short]` | The phone's status; `--follow` prints a line per change for Waybar or Polybar |
| `ecoz stats [--json]` | Today's numbers |
| `ecoz presence` | How near the phone is, with signal strength |
| `ecoz sync [on\|off]` | Share what you copy with the phone *(on)* |
| `ecoz images [on\|off]` | Share copied images too *(on)* |
| `ecoz confirm [on\|off]` | Ask before accepting files from the phone *(on)* |
| `ecoz codes [on\|off]` | Copy login codes without asking *(off)* |
| `ecoz battery [alerts\|unplug] [on\|off]` | Low-battery alerts *(on)* and the 80% unplug reminder *(off)* |
| `ecoz media [on\|off]` | Pause music and videos during calls *(on)* |
| `ecoz remote [on\|off]` | The media remote, both ways *(on)* |
| `ecoz live [on\|off\|allow\|deny\|clear]` | Live activities from the phone, and which apps may show them *(on)* |
| `ecoz screenshots [on\|off]` | Offer **Copy screenshot** when the phone takes one *(on)* |
| `ecoz commands [on\|off]` | Commands the phone can run on the laptop *(on)* |
| `ecoz dnd-sync [on\|off]` | Keep Do Not Disturb in step *(on)* |
| `ecoz desk [on\|off]` | Desk mode *(on)* |
| `ecoz datasaver [on\|off]` | Save the phone's data on its hotspot *(on)* |
| `ecoz was-that-you [on\|off]` | Ask on the phone when the laptop is unlocked while you're away *(on)* |
| `ecoz walk-talk [on\|off]` | Move a call to the phone when you walk away *(on)* |
| `ecoz walk-talk-return [on\|off]` | Bring the call back when you return *(on)* |
| `ecoz welcome [on\|off]` | The "Welcome back" card *(on)* |
| `ecoz lastseen [on\|off]` | Remember when and where the laptop last saw the phone *(on)* |
| `ecoz desk-todos [on\|off]` | `@desk` to-dos when you sit down *(on)* |
| `ecoz proximity [on\|off]` | Listen for the phone's Bluetooth beacon *(off)* |
| `ecoz autolock [on\|off]` | Lock when the phone walks away *(off)* |
| `ecoz unlock [on\|off\|forget\|status]` | Unlock with the phone *(off)* |
| `ecoz secrets [<item> on\|off\|lock]` | Lock KeePassXC, SSH keys, GPG or the keyring when the phone leaves *(off)* |
| `ecoz suspend [on\|off\|<minutes>]` | Suspend when the phone stays away after auto-lock *(off)* |
| `ecoz hotspot [on\|off\|test]` | Ask the phone for a hotspot when offline *(off)* |
| `ecoz hotspot network [<name>\|auto]` | Which saved Wi-Fi is the phone's hotspot |
| `ecoz share-internet [on\|off]` | Start a hotspot for the phone when it has no internet *(off)* |
| `ecoz meeting [on\|off]` | Phone quiet while the camera or microphone is in use *(off)* |
| `ecoz place [home\|trusted\|public\|forget]` | Mark the current Wi-Fi network |
| `ecoz handoff [on\|off]` | Continue on the phone when you walk away *(off)* |
| `ecoz phone-files [on\|off\|write on\|off\|open\|close]` | Browse the phone's shared folder *(off)* |
| `ecoz left-behind [on\|off]` | Warn when you leave the laptop behind *(off)* |
| `ecoz timezone [on\|off\|always]` | Follow the phone's time zone, asking first or always *(off)* |
| `ecoz call-notes [on\|off]` | Open a caller's note and log the call in it *(off)* |
| `ecoz standup [on\|off\|<minutes>]` | Suggest a break after this long at the laptop *(off)* |
| `ecoz reading [on\|off]` | Keep the screen on while the phone is beside you *(off)* |
| `ecoz hooks [content [on\|off]]` | List your hook scripts; let them see message text *(off)* |
| `ecoz welcome-ollama [on\|off]` | One-line summary of missed texts from a local Ollama *(off)* |

</details>

---

### Settings on both devices

Every setting shows up on both the laptop and the phone, in the same six sections.

- **Shared features** (calls, clipboard, desk mode, proximity, the hotspot…) have one switch. Flip it
  on either device and the other follows.
- **The phone's own settings** appear on the laptop under **On your phone**, and the laptop's under
  **On your laptop** in the phone app. A change is sent straight away, so these work while the two
  are connected.
- **When the two disagree.** A change made while they were apart is settled by whichever is newer. The
  very first time, a setting stays on only if it was on on both. A reinstalled or re-paired device
  takes the settings of the one that kept them.
- **Permissions stay on the phone.** Turning on something that needs Android's permission (texts,
  calls, notifications, Bluetooth) from the laptop sends a notification to the phone. Tap it to finish.
- **Security only tightens from afar.** The phone can turn on auto-lock, suspend when you leave, or
  asking before files arrive, but only the laptop can turn them off, and the same the other way round.

The list of settings is [`shared/settings.json`](shared/settings.json); both apps read it.

## Privacy and security

- **Nothing leaves your network.** No accounts, servers or analytics. The phone talks to the laptop
  directly over your Wi-Fi or its own hotspot.
- **Encrypted and pinned.** Every connection uses TLS. The phone pins the laptop's certificate when
  you pair, and every request carries a secret token. `ecoz forget` makes a new one.
- **Asks before acting.** Files are saved only after you accept them, only `http` and `https` links
  are opened, and calls can only be placed by programs on the laptop itself.
- **A beacon nobody else can follow.** The Bluetooth beacon changes every 30 seconds, and only your
  laptop can recognise it. It carries no name and no location.
- **Unlocking needs all of it:** the phone right next to the laptop, the phone itself unlocked, a
  signature from a key that never leaves the phone's secure hardware, and someone at the laptop.
- **Little kept on disk.** Texts and notifications stay on the phone; the laptop only shows them.

| Where | What |
|---|---|
| `~/.config/ecoz` | The laptop's certificate, the pairing token, your settings and today's stats |
| `~/Notes/ecoz` | Your synced notes and to-do lists, as Markdown |
| `~/Downloads/phone` | Files from the phone (or the folder you chose) |
| `~/.cache/ecoz` | App icons and photos shown in notifications, and the last few photos you opened |

---

## Development

```text
daemon/
  ecoz_daemon.py      the background service and the `ecoz` command
  ecoz_app.py         the desktop app (pages in ecoz_ui/, the cat in ecoz_ui/mascot.py)
  ecoz_tray.py        the tray icon
  ecoz_notes.py       notes storage and sync
  desktop/            KDE Plasma, GNOME and generic desktop backends
android/              the phone app (Kotlin, Jetpack Compose)
integrations/         app launcher, icons, browser extension, Files and Dolphin menu entries
tests/                unit tests
tools/screenshots.py  remakes the app pictures in this README with sample data
tools/make_icons.py   writes every icon (laptop, phone, browser) from one cat design
```

```bash
python3 -m pytest -q tests                 # run the tests
python3 -I daemon/ecoz_daemon.py serve     # run the service from the source tree
python3 -I daemon/ecoz_app.py              # run the app from the source tree
python3 -I tools/screenshots.py            # remake docs/img/app-*.png
python3 -I tools/make_icons.py             # rewrite the icons
```

ecoz stays nearly free while idle: no polling, no new threads, and nothing done for a phone that
isn't there. [Performance](docs/performance.md) has the measured costs.

### Planned

- Notification summaries from a local model ([Ollama](https://ollama.com/))
- Push-to-talk voice commands with local speech recognition
- Sending whole folders, and more than one phone

---

## Credits

ecoz is by **Daksh Panchal**. Many of its features (the desktop app, notes, focus, places, the
network tools and much more) were built by **Vedant** ([@vedantsinggh](https://github.com/vedantsinggh)) in his fork,
[Penger](https://github.com/vedantsinggh/penger), and merged back here with thanks.

## License

MIT. See [LICENSE](LICENSE).
