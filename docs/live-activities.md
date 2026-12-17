# Live activities

Some phone notifications keep changing while they're on screen: a food delivery on its way, a ride
arriving, a running timer, turn-by-turn directions, a download. Penger shows these on the laptop as
**live activities**: one desktop notification per item that updates in place instead of piling up,
plus a line in the app's sidebar and in the tray menu. When the notification ends or you dismiss it
on the phone, it goes away on the laptop too.

## Switching it on

It's off by default, because it sends notification content to the laptop.

1. In the phone app, switch on **Live activities on the laptop**.
2. If you haven't already for mirroring, allow Penger's **notification access** when Android asks.

On the laptop it's on as soon as the phone sends something. Switch it off in **Settings → Live
activities** or with `penger live off`.

## What counts

An ongoing notification with any of:

- a progress bar (shown as a percentage, and as a bar on KDE),
- a running clock or countdown (shown as "Since 10:42" or "Ends at 10:47"),
- Android 16's progress style or a promoted ongoing notification,
- directions from a navigation app.

Media players are left to the media remote, calls to the call card, and anything an app marks
private is never sent.

## Choosing apps

Settings → Live activities has two lists of package names, separated by commas:

- **Only from these apps**: when it isn't empty, nothing else is shown.
- **Never from these apps**: always kept out.

The **Seen lately** row lists the apps that sent live activities recently, with their package names,
so you know what to type. From a terminal:

```sh
penger live                          # on or off, the lists, and the apps seen lately
penger live deny com.example.app     # keep an app out
penger live allow com.ubercab        # only show this app (and any others you allow)
penger live clear                    # empty both lists
```

The phone learns that an app is kept out from the laptop's answer and stops sending it for a while.

## Battery

Nothing polls. The phone reacts to Android's own notification callbacks and sends at most one update
every 2 seconds per item, only while the laptop is connected. The laptop updates its notification no
more often than that either, and shows it with no sound. If you close the laptop's notification, the
item stays in the sidebar but doesn't pop up again until it ends.

On a network marked Public (see [Places](focus.md#places)), the notification shows only "Live
activity", without its content.
