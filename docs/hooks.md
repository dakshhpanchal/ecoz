# Hooks and the phone-near target

ecoz already knows when your phone comes close or walks off, when it rings, and when a text or a
notification arrives. Hooks let your own scripts and systemd units do something at those moments:
mute the speakers when you leave, run Syncthing only while the phone is around, switch on a desk
lamp through Home Assistant when you sit down, or log every missed call to a file.

There are three ways to listen, and you can use any of them:

- **Scripts** in `~/.config/ecoz/hooks/`.
- **A systemd target**, `ecoz-phone-near.target`, that runs while the phone is near.
- **D-Bus signals** on `app.ecoz.Phone`.

Nothing runs and nothing is checked until one of these moments happens, so hooks cost nothing when
you have none.

## Events

| Event | When | Details |
|---|---|---|
| `phone-arrive` | The phone comes close | `ECOZ_SOURCE`, `ECOZ_RSSI`, `ECOZ_DISTANCE` |
| `phone-leave` | The phone walks away | `ECOZ_SOURCE`, `ECOZ_RSSI`, `ECOZ_DISTANCE` |
| `call-ringing` | The phone rings | `ECOZ_NAME`, `ECOZ_NUMBER` |
| `call-ended` | A call ends (answered or not) | `ECOZ_NAME`, `ECOZ_NUMBER`, `ECOZ_ANSWERED` (`yes` or `no`), `ECOZ_DURATION` (seconds) |
| `sms` | A text arrives | `ECOZ_NAME`, `ECOZ_APP`, `ECOZ_KEY`, and `ECOZ_TEXT` if allowed |
| `notification` | Any notification is mirrored from the phone, texts included | `ECOZ_APP`, `ECOZ_PACKAGE`, `ECOZ_TITLE`, `ECOZ_KEY`, and `ECOZ_TEXT` if allowed |

Every hook also gets `ECOZ_EVENT`, the event's name.

**Arrive and leave** follow the phone's Bluetooth beacon when **Listen for my phone's Bluetooth
beacon** is on (`ecoz proximity on`), with the same timing auto-lock uses: the phone has to be
close for a few seconds to arrive, and clearly gone for about half a minute to leave. A phone lying
still beside the laptop doesn't count as leaving. Then `ECOZ_SOURCE` is `bluetooth`. Without
Bluetooth, the phone's connection to the laptop is used instead: it arrives when it connects and
leaves after a minute without a connection, and `ECOZ_SOURCE` is `connection`.

**Message text stays private by default.** `ECOZ_TEXT` is only set, and the D-Bus signals only
carry the `text` field, after you allow it:

```sh
ecoz hooks content on
```

or switch on **Pass message text to hooks** in the app's Settings. Names, numbers and app names are
always passed.

## Scripts

Put executable files in a folder named after the event, with `.d` on the end:

```
~/.config/ecoz/hooks/
├── phone-arrive.d/
│   └── lamp-on
├── phone-leave.d/
│   └── mute
└── call-ended.d/
    └── log-missed-calls
```

`ecoz hooks` lists what ecoz finds, and the app's Settings has a button to open the folder.

How they run:

- In name order, one after another, so start names with `10-`, `20-` to choose the order.
- The details are **environment variables only**. Nothing is put on a command line and no shell is
  involved, so a caller called `$(rm -rf ~)` is just a name.
- Each script gets 30 seconds. After that it is stopped, together with anything it started. For
  longer jobs, start a systemd unit instead (see below), or `systemd-run --user` it.
- If an event fires again while its scripts are still running, they run once more afterwards with
  the newest details. A burst of notifications never piles up a stack of scripts.
- Files must be yours and not writable by anyone else; ecoz skips them otherwise. Names starting
  with `.` or ending in `~` are skipped too.
- They run as you, with the ecoz service's environment, so `notify-send`, `wpctl` and
  `systemctl --user` work. The service runs with `NoNewPrivileges`, so `sudo` doesn't.
- Their output goes to the service log: `journalctl --user -u ecoz`.

### Examples

Mute the speakers when you leave, and unmute them when you're back:

```sh
mkdir -p ~/.config/ecoz/hooks/phone-leave.d ~/.config/ecoz/hooks/phone-arrive.d
cat > ~/.config/ecoz/hooks/phone-leave.d/mute <<'EOF'
#!/bin/sh
wpctl set-mute @DEFAULT_AUDIO_SINK@ 1
EOF
cat > ~/.config/ecoz/hooks/phone-arrive.d/unmute <<'EOF'
#!/bin/sh
wpctl set-mute @DEFAULT_AUDIO_SINK@ 0
EOF
chmod +x ~/.config/ecoz/hooks/*/mute ~/.config/ecoz/hooks/*/unmute
```

Keep a log of missed calls:

```sh
#!/bin/sh
# ~/.config/ecoz/hooks/call-ended.d/log-missed-calls
[ "$ECOZ_ANSWERED" = no ] || exit 0
printf '%s\t%s\t%s\n' "$(date -Iseconds)" "${ECOZ_NAME:-unknown}" "$ECOZ_NUMBER" >> ~/missed-calls.tsv
```

Switch on a desk lamp through Home Assistant when you sit down:

```sh
#!/bin/sh
# ~/.config/ecoz/hooks/phone-arrive.d/lamp-on
[ "$ECOZ_SOURCE" = bluetooth ] || exit 0   # only when the phone is really at the desk
curl -s -X POST -H "Authorization: Bearer $(cat ~/.config/ha-token)" \
  -d '{"entity_id": "light.desk"}' http://homeassistant.local:8123/api/services/light/turn_on
```

## The phone-near target

`install.sh` installs `ecoz-phone-near.target` as a systemd user unit. ecoz starts it when the
phone arrives and stops it when the phone leaves. Any user unit can hang off it. For your own unit,
put both lines in it:

```ini
[Unit]
PartOf=ecoz-phone-near.target

[Install]
WantedBy=ecoz-phone-near.target
```

`WantedBy=` starts the unit with the target (after `systemctl --user enable`), and `PartOf=` stops
it with the target. You need both.

For a unit you didn't write, such as Syncthing, which normally starts at login:

```sh
mkdir -p ~/.config/systemd/user/syncthing.service.d
printf '[Unit]\nPartOf=ecoz-phone-near.target\n' > ~/.config/systemd/user/syncthing.service.d/phone-near.conf
systemctl --user daemon-reload
systemctl --user disable syncthing.service                           # no longer started at login
systemctl --user add-wants ecoz-phone-near.target syncthing.service  # started while the phone is near
```

`systemctl --user status ecoz-phone-near.target` shows whether ecoz thinks the phone is near.

## D-Bus signals

ecoz emits one signal per event on the session bus, from the name `app.ecoz.Phone`, on the
object `/app/ecoz/Phone` and the interface `app.ecoz.Phone`. Each signal has one argument: a
dictionary of strings (`a{ss}`) with the same details the scripts get, in lower case and without the
`ECOZ_` prefix (`name`, `number`, `answered`, ...).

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
dbus-monitor --session "type='signal',interface='app.ecoz.Phone'"
```

Or from Python with PyGObject:

```python
from gi.repository import Gio, GLib

def changed(_bus, _sender, _path, _iface, signal, params):
    print(signal, params.unpack()[0])

bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.signal_subscribe(None, "app.ecoz.Phone", None, "/app/ecoz/Phone", None,
                     Gio.DBusSignalFlags.NONE, changed)
GLib.MainLoop().run()
```

## Privacy

Hooks see who called or texted you and which apps notified you. Only you can put scripts in your own
config folder, and nothing on the phone changes. The text of messages and notifications is passed on
only with `ecoz hooks content on`. Any program in your desktop session can listen to the D-Bus
signals, the same as for your desktop's own notifications.
