# Laptop commands from the phone

Lock the laptop from the sofa, mute it when a video starts playing in the next room, or start your
backup on your way out. The phone app's **Laptop commands** card and the **Laptop commands** Quick
Settings tile list what the laptop offers; tap one and the laptop runs it.

Three are built in:

| Command | What it does |
|---|---|
| **Lock** | Locks the screen |
| **Suspend** | Suspends the laptop |
| **Mute** | Mutes or unmutes the speakers (`wpctl`, or `pactl` without PipeWire) |

## Adding your own

Write them in `~/.config/penger/commands.toml`: a name, and the program to run with its arguments
as a list.

```toml
"Start backup" = ["systemctl", "--user", "start", "backup.service"]
"Pause music" = ["playerctl", "pause"]
"Lights off" = ["/home/me/bin/lights", "off"]

# hide a built-in one
Suspend = false
```

If you'd rather write JSON, `~/.config/penger/commands.json` works the same way (the TOML file wins
if both exist):

```json
{"Start backup": ["systemctl", "--user", "start", "backup.service"]}
```

The file is read each time the phone asks for the list, so there's nothing to restart. Tap
**Refresh** on the card to see changes. `penger commands` prints what the phone will see.

Things to know:

- The command runs as a list of arguments, **without a shell**: `|`, `>`, `&&`, `~` and `$VAR` mean
  nothing. To use them, put the line in a small script and list the script.
- It runs as you, in the background; the phone doesn't wait for it to finish. Tapping a command
  again while it is still running does nothing.
- A notification on the laptop says when the phone ran one of your commands.

## Security

The phone never sends a command. It gets a list of names and IDs from the laptop and sends back an
ID; the laptop looks that ID up in your own list and runs what you wrote there. An ID is made from
the name and the arguments, so after you edit a command, an old ID runs nothing.

The tile asks you to unlock the phone first, so a locked phone can't be used to suspend your laptop.

Commands from the phone are on by default, because the phone can only pick from your list and the
built-in three are harmless. To switch them off:

```sh
penger commands off
```

or turn off **Let my phone run these commands** in the app's Settings.
