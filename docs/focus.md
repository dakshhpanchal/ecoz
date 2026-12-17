# Quiet and focus: Do Not Disturb, desk mode and meetings

Penger can keep your phone quiet while you work at the laptop, and keep Do Not Disturb the same
on both devices.

## Setting it up

On the phone, open Penger and find **Do Not Disturb with the laptop**. Tap **Allow Do Not Disturb
access** and switch Penger on in the Android screen that opens. That's all: once access is allowed,
the phone's switches in that card are on. Without it, nothing in this page touches the phone.

Allowing access is the deliberate step, which is why the switches don't need a second one. Penger
never leaves the phone different from how it found it (see below), and you can turn each switch off.

Reporting the phone's own Do Not Disturb to the laptop also needs notification access, the same
one **Mirror notifications** uses.

## While Penger keeps the phone quiet

- Calls from your **starred contacts**, **alarms** and media still come through.
- Notifications still reach the laptop (with **Mirror notifications** on), so you see them there.
- When the last reason goes away, the phone gets back **exactly** what it had before: the same Do
  Not Disturb mode and the same list of who may break through. If you changed Do Not Disturb
  yourself in the meantime, your choice stays.
- If the phone loses its connection to the laptop, it stops being quiet on the laptop's behalf.

## Desk mode

While your phone lies beside the laptop and you are using the laptop, the phone goes into Do Not
Disturb and its notifications appear on the laptop instead. It needs **Tell the laptop when I'm
close** (the Bluetooth beacon) and **Mirror notifications** on in the phone app.

- It starts when the phone is **near** and you touched the laptop within the last minute.
- It ends when the phone goes **away**, the screen locks, the laptop has been untouched for five
  minutes, or the phone disconnects.

Switched on by default on both sides: on the laptop in **Settings → Quiet and focus** or
`penger desk on|off`, on the phone in the **Do Not Disturb with the laptop** card. The laptop checks
every 10 seconds, and only while the phone is connected.

## Meetings

Off by default. Switch it on at the laptop in **Settings → Quiet and focus** or with
`penger meeting on` (the phone's **In meetings** switch is on once Do Not Disturb access is allowed).

While a program uses the laptop's **camera or microphone** for more than a few seconds, the phone
goes into Do Not Disturb. It ends half a minute after the last one stops. When a call rings in the
meantime, the laptop's call notification has a **Reply: In a Meeting** button: it declines the call
and texts the caller "Sorry, I'm in a meeting. I'll call you back." from your phone (this needs
**Texts on the laptop** on in the phone app).

How it knows: PipeWire's `pw-dump --monitor` reports when a camera or microphone starts or stops
being recorded from. It sleeps in between, and it runs only while this is switched on and the
phone is connected. Nothing about what is recorded is read, only whether a device is running.

## Do Not Disturb in step

On by default. Switch it on the laptop in **Settings → Quiet and focus**, or `penger dnd-sync on|off`.

| You switch on Do Not Disturb… | Then… |
|---|---|
| on the phone | the laptop stops showing banners until you switch it off on the phone |
| on the laptop | the phone goes quiet until you switch it off on the laptop |

On **GNOME** this is the **Do Not Disturb** switch in the notification list (the `show-banners`
setting). On **KDE Plasma** it is the panel's **Do not disturb**; Penger itself uses the
notification server's standard inhibition, which Plasma shows the same way.

Each device only passes on changes a person made. A change Penger made is recognised when it
comes back and isn't sent again, so the two never bounce it back and forth.

## Places

Mark the Wi-Fi networks you use in **Settings → Places**, or run `penger place home`,
`penger place trusted` or `penger place public` while connected to one (`penger place forget`
removes the mark, `penger place` shows it).

| | Home | Trusted | Public |
|---|---|---|---|
| Lock when the phone walks away | after about 30 s away | after about 30 s away | after about 10 s away |
| Phone notifications on the laptop | in full | in full | the app's name and "New notification" only |
| Files from the phone | as set in Settings | always asks | always asks |

Unmarked networks, wired networks and no network at all use the Home column. Locking sooner only
matters when **Lock when my phone walks away** is on. The app's Notifications tab still shows the
full notification, since you open it yourself.

The laptop learns the network's name from NetworkManager, which tells it when the connection
changes; the marks are kept in `~/.config/penger/places.json`.

## Suspend when you stay away

Off by default. With **Lock when my phone walks away** on, switch on **Suspend when I stay away**
in **Settings → Phone proximity**, or run `penger suspend on` (`penger suspend 30` waits 30
minutes; the default is 15).

The wait starts only when Penger locked the laptop because the phone left, never when you locked
it yourself. It is cancelled when you unlock or the phone comes near again, and the laptop only
suspends if the phone is still away at the end and no meeting is going on. Suspending goes through
logind (`org.freedesktop.login1.Manager.Suspend`), which most systems allow without a password for
the person at the computer.
