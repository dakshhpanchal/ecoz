# Sharing Wi-Fi with the phone

The laptop remembers every Wi-Fi network it has joined. ecoz can hand one of them, password
included, to your phone, so you don't have to read a long password off a router sticker twice.

## Send a network

From the app: **Settings → Share a Wi-Fi network with my phone → Choose…**, then **Share** next to
the network.

From a terminal:

```bash
ecoz wifi                  # list the saved networks; * marks the one in use
ecoz wifi share            # send the network the laptop is on now
ecoz wifi share "Cafe 5G"  # send another saved network
```

The phone must be connected to the laptop. Nothing is queued: if the phone isn't connected,
nothing is sent.

## Asking on both sides

1. **On the laptop**, you pick the network (and confirm in a terminal). ecoz asks NetworkManager
   for the password, and NetworkManager checks with polkit first, so you may be asked for your
   password. If the password lives in KWallet or GNOME Keyring, the wallet may need unlocking.
2. **On the phone**, a notification appears: **Wi-Fi from your laptop: Save “Cafe 5G” on this
   phone?** Tap **Save**. On Android 11 and newer, Android's own sheet asks once more and then saves
   it as an ordinary saved network. On Android 10 it becomes a suggested network: Android asks once
   whether ecoz may suggest networks, then joins it when in range.
3. The laptop shows whether the phone saved it.

## What can be shared

| Network | Shared? |
|---|---|
| Open (no password) | Yes |
| WPA / WPA2 Personal | Yes |
| WPA3 Personal (SAE) | Yes |
| Enterprise (802.1X: eduroam, work networks) | No: these need certificates and settings Android won't take from an app |
| WEP | No: Android no longer supports it |
| Hotspots the laptop itself shares | Not listed |

The password travels only over ecoz's encrypted, pinned connection. ecoz never logs it or writes
it anywhere, and only programs on the laptop itself may send one.

## Why not from the phone to the laptop?

Android doesn't let apps read the phone's saved Wi-Fi passwords. Only the system's own Settings can
show them, as a QR code under **Wi-Fi → (network) → Share**. So ecoz can't send them the other
way. To get a network from the phone onto the laptop, open that QR code on the phone and type the
password it shows below it.
