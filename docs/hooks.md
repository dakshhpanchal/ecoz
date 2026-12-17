# Hooks and the phone-near target

Penger already knows when your phone comes close or walks off, when it rings, and when a text or a
notification arrives. Hooks let your own scripts and systemd units do something at those moments:
mute the speakers when you leave, run Syncthing only while the phone is around, switch on a desk
lamp through Home Assistant when you sit down, or log every missed call to a file.

There are three ways to listen, and you can use any of them:

- **Scripts** in `~/.config/penger/hooks/`.
- **A systemd target**, `penger-phone-near.target`, that runs while the phone is near.
- **D-Bus signals** on `app.penger.Phone`.

Nothing runs and nothing is checked until one of these moments happens, so hooks cost nothing when
you have none.

## Events

| Event | When | Details |
|---|---|---|
| `phone-arrive` | The phone comes close | `PENGER_SOURCE`, `PENGER_RSSI`, `PENGER_DISTANCE` |
| `phone-leave` | The phone walks away | `PENGER_SOURCE`, `PENGER_RSSI`, `PENGER_DISTANCE` |
| `call-ringing` | The phone rings | `PENGER_NAME`, `PENGER_NUMBER` |
| `call-ended` | A call ends (answered or not) | `PENGER_NAME`, `PENGER_NUMBER`, `PENGER_ANSWERED` (`yes` or `no`), `PENGER_DURATION` (seconds) |
| `sms` | A text arrives | `PENGER_NAME`, `PENGER_APP`, `PENGER_KEY`, and `PENGER_TEXT` if allowed |
| `notification` | Any notification is mirrored from the phone, texts included | `PENGER_APP`, `PENGER_PACKAGE`, `PENGER_TITLE`, `PENGER_KEY`, and `PENGER_TEXT` if allowed |

Every hook also gets `PENGER_EVENT`, the event's name.

**Arrive and leave** follow the phone's Bluetooth beacon when **Listen for my phone's Bluetooth
beacon** is on (`penger proximity on`), with the same timing auto-lock uses: the phone has to be
close for a few seconds to arrive, and clearly gone for about half a minute to leave. A phone lying
still beside the laptop doesn't count as leaving. Then `PENGER_SOURCE` is `bluetooth`. Without
Bluetooth, the phone's connection to the laptop is used instead: it arrives when it connects and
leaves after a minute without a connection, and `PENGER_SOURCE` is `connection`.

**Message text stays private by default.** `PENGER_TEXT` is only set, and the D-Bus signals only
carry the `text` field, after you allow it:

```sh
penger hooks content on
```

or switch on **Pass message text to hooks** in the app's Settings. Names, numbers and app names are
always passed.

## Scripts

Put executable files in a folder named after the event, with `.d` on the end:

```
~/.config/penger/hooks/
├── phone-arrive.d/
│   └── lamp-on
├── phone-leave.d/
│   └── mute
└── call-ended.d/
    └── log-missed-calls
```

`penger hooks` lists what Penger finds, and the app's Settings has a button to open the folder.

How they run:

- In name order, one after another, so start names with `10-`, `20-` to choose the order.
- The details are **environment variables only**. Nothing is put on a command line and no shell is
  involved, so a caller called `$(rm -rf ~)` is just a name.
- Each script gets 30 seconds. After that it is stopped, together with anything it started. For
  longer jobs, start a systemd unit instead (see below), or `systemd-run --user` it.
- If an event fires again while its scripts are still running, they run once more afterwards with
  the newest details. A burst of notifications never piles up a stack of scripts.
- Files must be yours and not writable by anyone else; Penger skips them otherwise. Names starting
  with `.` or ending in `~` are skipped too.
- They run as you, with the Penger service's environment, so `notify-send`, `wpctl` and
  `systemctl --user` work. The service runs with `NoNewPrivileges`, so `sudo` doesn't.
- Their output goes to the service log: `journalctl --user -u penger`.

### Examples

Mute the speakers when you leave, and unmute them when you're back:

```sh
mkdir -p ~/.config/penger/hooks/phone-leave.d ~/.config/penger/hooks/phone-arrive.d
cat > ~/.config/penger/hooks/phone-leave.d/mute <<'EOF'
#!/bin/sh
wpctl set-mute @DEFAULT_AUDIO_SINK@ 1
EOF
cat > ~/.config/penger/hooks/phone-arrive.d/unmute <<'EOF'
#!/bin/sh
wpctl set-mute @DEFAULT_AUDIO_SINK@ 0
EOF
chmod +x ~/.config/penger/hooks/*/mute ~/.config/penger/hooks/*/unmute
```

Keep a log of missed calls:

```sh
#!/bin/sh
# ~/.config/penger/hooks/call-ended.d/log-missed-calls
[ "$PENGER_ANSWERED" = no ] || exit 0
printf '%s\t%s\t%s\n' "$(date -Iseconds)" "${PENGER_NAME:-unknown}" "$PENGER_NUMBER" >> ~/missed-calls.tsv
```

Switch on a desk lamp through Home Assistant when you sit down:

```sh
#!/bin/sh
# ~/.config/penger/hooks/phone-arrive.d/lamp-on
[ "$PENGER_SOURCE" = bluetooth ] || exit 0   # only when the phone is really at the desk
curl -s -X POST -H "Authorization: Bearer $(cat ~/.config/ha-token)" \
  -d '{"entity_id": "light.desk"}' http://homeassistant.local:8123/api/services/light/turn_on
```

## The phone-near target

`install.sh` installs `penger-phone-near.target` as a systemd user unit. Penger starts it when the
phone arrives and stops it when the phone leaves. Any user unit can hang off it. For your own unit,
put both lines in it:

```ini
[Unit]
PartOf=penger-phone-near.target

[Install]
WantedBy=penger-phone-near.target
```

`WantedBy=` starts the unit with the target (after `systemctl --user enable`), and `PartOf=` stops
it with the target. You need both.

For a unit you didn't write, such as Syncthing, which normally starts at login:

```sh
mkdir -p ~/.config/systemd/user/syncthing.service.d
printf '[Unit]\nPartOf=penger-phone-near.target\n' > ~/.config/systemd/user/syncthing.service.d/phone-near.conf
systemctl --user daemon-reload
systemctl --user disable syncthing.service                           # no longer started at login
systemctl --user add-wants penger-phone-near.target syncthing.service  # started while the phone is near
```

`systemctl --user status penger-phone-near.target` shows whether Penger thinks the phone is near.

## D-Bus signals

Penger emits one signal per event on the session bus, from the name `app.penger.Phone`, on the
object `/app/penger/Phone` and the interface `app.penger.Phone`. Each signal has one argument: a
dictionary of strings (`a{ss}`) with the same details the scripts get, in lower case and without the
`PENGER_` prefix (`name`, `number`, `answered`, ...).

| Event | Signal |
|---|---|
| `phone-arrive` | `PhoneArrive` |
| `phone-leave` | `PhoneLeave` |
| `call-ringing` | `CallRinging` |
| `call-ended` | `CallEnded` |
| `sms` | `Sms` |
| `notification` | `Notification` |

Watch them:

```sh
dbus-monitor --session "type='signal',interface='app.penger.Phone'"
```

Or from Python with PyGObject:

```python
from gi.repository import Gio, GLib

def changed(_bus, _sender, _path, _iface, signal, params):
    print(signal, params.unpack()[0])

bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.signal_subscribe(None, "app.penger.Phone", None, "/app/penger/Phone", None,
                     Gio.DBusSignalFlags.NONE, changed)
GLib.MainLoop().run()
```

## Privacy

Hooks see who called or texted you and which apps notified you. Only you can put scripts in your own
config folder, and nothing on the phone changes. The text of messages and notifications is passed on
only with `penger hooks content on`. Any program in your desktop session can listen to the D-Bus
signals, the same as for your desktop's own notifications.
