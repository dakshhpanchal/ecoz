# Connectivity: networks, Bluetooth and hotspots

## Which network Penger needs

The phone and the laptop must be on the **same local network**. Either of these works:

- both on the same Wi-Fi network, or
- the laptop connected to the phone's hotspot, or the phone connected to the laptop's (the two are
  then on one network).

The phone finds the laptop through mDNS: the laptop announces `_penger._tcp` through Avahi, and the
phone looks for it with Android's `NsdManager` (`android/app/src/main/java/app/penger/Discovery.kt`).
mDNS only reaches devices on the same local network. There is no relay server, no account, and no
saved or manually entered address to fall back on. So when the two devices are on different
networks, they do not connect.

### What does not work

| Situation | Result |
|---|---|
| Different networks, or the phone on mobile data with no hotspot | No connection |
| Guest Wi-Fi or a network with client isolation | Usually no connection: such networks block mDNS and traffic between devices |
| A VPN such as Tailscale between the devices | No connection: mDNS does not cross the VPN, and an address cannot be entered by hand |

### What works without a shared network

These features use Bluetooth, not Wi-Fi:

- **Lock and unlock by distance.** The phone sends a Bluetooth LE beacon; the laptop measures how
  near it is.
- **The hotspot request** (below). The laptop sends a Bluetooth LE beacon of its own.
- **Asking the laptop for internet** (below). The phone sends a second beacon while it has none.
- **Call audio** through the laptop, after the phone is paired with the laptop over Bluetooth once.

Notes and to-do lists stay editable on both devices while they are apart. They sync as soon as the
phone connects again.

## The hotspot request

Penger cannot switch the phone's hotspot on by itself: Android does not let an ordinary app do that.
What it can do is remind you at the right moment. When the laptop loses internet and the phone is
close, the phone shows a notification. Tap it to open the hotspot switch, then switch the hotspot on.

### Set it up once

1. **On the phone:** in the Penger app, switch on **Hotspot for the laptop**. Allow the Bluetooth
   scan permission when Android asks for it.
2. **On the laptop:** run `penger hotspot on`, or in the app's Settings switch on **Ask my phone for
   a hotspot when I'm offline**. It is off by default.
3. **On the laptop:** connect to the phone's hotspot once by hand, so that NetworkManager saves it.
   While the phone is connected to Penger over it, the laptop notices that the network's gateway is
   the phone and remembers that this saved network is the phone's hotspot. You can also pick it in
   the app's Settings (**My phone's hotspot**) or with `penger hotspot network <name>`.

### What happens each time

1. The laptop loses internet. After about 3 seconds offline (`OFFLINE_AFTER` in
   `daemon/penger_hotspot.py`), it starts broadcasting its Bluetooth beacon.
2. If the phone is within a few metres, it recognises the beacon and shows a notification. It shows
   one at most every 5 minutes.
3. Tap the notification and switch on the hotspot.
4. The laptop joins the hotspot within seconds (below). The notification disappears when the laptop
   connects, and the laptop stops broadcasting once it is back online.

### How the laptop joins at once

Left alone, NetworkManager only notices a new network at its next background scan, which can be two
minutes away, and it stops trying a saved network for a while after a few failed attempts. So while
the laptop is calling for a hotspot, Penger asks the Wi-Fi card to scan every 10 seconds (every
minute after the first 5 minutes). The moment NetworkManager reports the phone's network, Penger
tells it to connect to the saved hotspot connection.

The phone does not need to send a second "the hotspot is on" message: the hotspot's own Wi-Fi
network is that message. This keeps the phone's side to one notification and costs nothing extra on
Bluetooth.

The laptop only joins on its own when it really has no internet. During `penger hotspot test` it
broadcasts the request but stays on its current network. If it does not know the phone's hotspot
yet, it leaves joining to NetworkManager, as before.

Everything is driven by NetworkManager's signals (state, internet check, new Wi-Fi networks) and by
changes to the setting files, so the laptop does no work at all while it is online.

### Test it

Run `penger hotspot test`, or press **Test the hotspot request** in the app's Settings. The laptop
then behaves as if it were offline for one minute.

### Requirements

- Bluetooth on, on both devices.
- The laptop's network managed by NetworkManager: Penger asks it over D-Bus whether the laptop is
  online, using NetworkManager's link state and its own internet check. If it cannot ask
  NetworkManager, it assumes the laptop is online and broadcasts nothing.
- The phone scans for the beacon only while it is not connected to the laptop.

### Privacy

Nothing is broadcast while the laptop is online, and nothing at all unless you switched the feature
on. The beacon uses the same tagged format as the phone's proximity beacon: the tag is derived from
the pairing secret and changes every 30 seconds, so only your phone recognises it and a bystander
cannot follow it.

## Data saver on the phone's hotspot

While the laptop is on the phone's hotspot, Penger keeps background downloads from using up the
phone's mobile data. It is on by default and only acts on the network Penger knows is the phone's
hotspot (see above). Switch it off in the app's Settings (**Save data on my phone's hotspot**) or
with `penger datasaver off`.

When the laptop joins the hotspot, Penger:

- **Marks the connection metered** in NetworkManager, once (`connection.metered yes`). GNOME
  Software, KDE Discover and Flatpak already hold back updates on a metered connection. If you set
  the connection to "not metered" yourself, Penger leaves it alone. To undo it, run
  `nmcli connection modify "<hotspot name>" connection.metered unknown`.
- **Pauses GNOME Software's automatic update downloads**, if they are on.
- **Stops systemd user timers that download a lot**, if they are running: Flatpak's update timers,
  plus any you list in `~/.config/penger/datasaver-timers`, one unit name per line (for example
  `restic-backup.timer`).
- **Pauses Syncthing**, if it runs on this laptop: each connected device that isn't paused already,
  through Syncthing's local API (the key is read from Syncthing's own config and never logged).

When the laptop leaves the hotspot, or you switch the data saver off, Penger resumes exactly what it
paused, and nothing else. What is paused is written to `~/.config/penger/datasaver-state.json`
first, so it is restored even if the service crashes or the laptop restarts.

Everything works without root. System services, such as PackageKit's own background refresh or a
system-wide timer, cannot be paused this way; most of them already skip metered connections.

### Data used

The app's Settings and the tray menu show how much data the laptop has used on the hotspot since it
joined. Penger reads the interface's counters only when the app or tray asks, so counting costs
nothing in between.

## Using the laptop's internet on the phone

The other way round: when the phone has no internet (no signal, or out of mobile data) but the
laptop is online, the laptop can start a private Wi-Fi hotspot that the phone joins by itself. It is
off by default on both devices.

### Set it up once

1. **On the phone:** in the Penger app, switch on **Use the laptop's internet**. Allow the Bluetooth
   permission when Android asks. Shortly after, Android asks whether to allow Penger's suggested
   Wi-Fi networks: allow it. This is the only time you are asked.
2. **On the laptop:** run `penger share-internet on`, or in the app's Settings switch on **Share
   this laptop's internet with my phone**. The laptop then listens for the phone's Bluetooth beacon
   (as it does for lock and unlock).

### What happens each time

1. The phone loses internet. Android tells Penger at once (no polling), and the phone broadcasts a
   Bluetooth beacon that asks for internet, for up to 15 minutes.
2. If the laptop is close and online, it starts a Wi-Fi hotspot through NetworkManager's shared
   mode.
3. Android sees the network it was told about and joins it. The phone is now online, and because it
   is on the laptop's network, it also connects to Penger.
4. The laptop stops the hotspot when nobody has used it for 5 minutes, when it loses its own
   internet, or when you switch the feature off. NetworkManager forgets the hotspot as soon as it
   stops: it is never saved.

### How the phone knows the password

Nothing is sent. Both devices work out the network name (`Penger-` and four letters) and a
24-character WPA2 password from the pairing secret and the current date. Only your phone and your
laptop know the secret, so only they can work out the password, and both change every day. The
phone keeps the networks for yesterday, today and tomorrow, so a hotspot started near midnight, or a
clock that is a little off, still matches. Pairing again (`penger forget`) changes them all.

### Requirements

- **The laptop must be online through something other than the Wi-Fi card it shares with**:
  Ethernet, USB tethering, or a second Wi-Fi card. A card cannot be connected to a network and run a
  hotspot for the phone at the same time here, and switching it over would cut the laptop off.
  Penger checks this and shows the reason in Settings when it cannot share.
- The laptop's Wi-Fi card must support access point mode. Most do; Penger asks NetworkManager.
- Wi-Fi must be on on the phone. If the phone is already connected to another Wi-Fi network that
  has no internet, Android may stay on it.
- Bluetooth on, on both devices.
- Starting a shared hotspot may ask for your password on some systems, depending on their
  NetworkManager permissions. On a normal desktop session it does not.

### Privacy

The phone's "no internet" beacon uses the same tagged format as its proximity beacon: it changes
every 30 seconds and only your laptop recognises it. The phone sends it only while it has no
internet, and stops after 15 minutes.
