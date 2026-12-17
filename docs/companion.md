# Keeping Penger running on the phone

Android stops apps that run in the background to save battery, and Penger's connection to the
laptop is such an app. There are two ways to keep it running.

## Link the laptop as a companion device (recommended)

After pairing, the phone app shows **Keep Penger connected**. Tap **Choose laptop**, and Android
opens its own device picker, the same one a smartwatch app uses. Pick your laptop. It is listed
once the laptop and the phone are paired over Bluetooth, as they are for hearing calls on the laptop
(`penger audio`). That is all: Penger asks only once, and **Not now** hides the card for good.

What Android gives a companion app:

- **No battery optimisation.** Penger is kept out of Doze and app standby restrictions without the
  **Battery → Unrestricted** setting. The app stops suggesting that setting once this is done.
- **Woken when the laptop is back** (Android 12 and later). Android tells Penger when the laptop's
  Bluetooth connection to the phone comes and goes, and lets Penger start its connection from the
  background then, even after Android stopped it.

Without it, everything still works: set **Battery** to **Unrestricted** for Penger in the app's
settings instead (the app offers a button).

## What it saves

While the laptop can't be reached, the phone keeps trying to reconnect. Each attempt is a TLS
connection attempt (up to 4 seconds) and, if that fails, a 5-second mDNS search for the laptop on
the local network, with the radio busy for both. The phone normally retries every 30 seconds once
its backoff has grown.

With the companion link, once Android has reported the laptop gone, the phone retries only every
**5 minutes**, and at once when Android reports the laptop back. Over an hour away from the laptop
that is **12 attempts instead of 120**, so about 2 minutes of network activity instead of up to 18.
A night away (8 hours) is about 100 attempts instead of about 960.

These numbers come from counting the attempts in the code. They are not a battery measurement:
measuring the real drain needs a phone on a power monitor (or `adb shell dumpsys batterystats`
before and after a night away), and it depends on the phone.

What it doesn't change:

- "Gone" is trusted only after Android has reported the laptop present at least once, because the
  report follows the Bluetooth link and some people never connect it. Without reports, the phone
  retries as before.
- The proximity beacon, auto-lock and unlock don't use these reports. They keep their own Bluetooth
  beacon and their own timings.
- Being out of battery optimisation lets Penger use the network during Doze. Penger adds no timers
  or wake locks for it: the connection is the same one as before.
