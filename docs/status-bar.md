# The phone in your status bar

`ecoz status` shows the phone's state in Waybar, Polybar, i3blocks or your shell prompt: its
battery, texts waiting, a call ringing, and whether it's near the laptop. Bars update the moment
something changes, without polling: `ecoz status --follow` keeps one connection open to the ecoz
service, and the service writes a new line only when the summary actually differs.

It shows counts and sender names only, never the text of a message.

## The commands

| Command | Prints |
|---|---|
| `ecoz status` | A short description, for reading in a terminal |
| `ecoz status --json` | One JSON line, then exits |
| `ecoz status --follow` | A JSON line now and another each time something changes; runs until the bar closes it |
| `ecoz status --short` | `•` while a text is waiting, otherwise nothing: for a shell prompt |

If the ecoz service isn't running, `--follow` prints `{"running": false, ...}` once and tries
again every five seconds until it is back.

## What a line looks like

```json
{"text":"64% · 2 texts","tooltip":"Connected\nNear the laptop\nBattery 64%\nTexts from Mum","class":["connected","near","texts"],"alt":"connected","percentage":64,"running":true,"paired":true,"connected":true,"near":true,"battery":64,"charging":false,"texts":2,"texts_from":["Mum"],"notifications":5,"call":null}
```

- `text`, `tooltip`, `class`, `alt` and `percentage` are what Waybar's custom modules read.
- `text` is the battery and texts waiting; during a call it's `Ringing: Name` or `On a call: Name`;
  `offline` while the phone isn't connected; empty before you pair (Waybar then hides the module).
- `class` can hold `connected`, `offline`, `near`, `away`, `texts`, `ringing`, `call`, `charging`,
  `low` (15% or less) and `down` (service not running), for styling.
- `near` is `true` or `false` once the phone has arrived or left (see [Hooks](hooks.md#events)), and
  `null` before that.
- `battery` and `percentage` are left out while the phone isn't connected, because an old level
  would mislead.

## Waybar

In `~/.config/waybar/config.jsonc`, add `"custom/phone"` to one of the module lists and define it:

```jsonc
"custom/phone": {
    "exec": "ecoz status --follow",
    "return-type": "json",
    "format": "  {}",
    "tooltip": true,
    "on-click": "ecoz app texts",
    "on-click-right": "ecoz ring"
}
```

No `interval` and no `restart-interval`: Waybar reads each new line as it arrives. Style it in
`style.css`:

```css
#custom-phone.offline,
#custom-phone.down { opacity: 0.5; }
#custom-phone.ringing { color: #e66100; }
#custom-phone.low { color: #c01c28; }
```

## Polybar

Polybar's `tail = true` script modules print whatever line comes last, so pick out the `text` field
with `jq`:

```ini
[module/phone]
type = custom/script
exec = ecoz status --follow | jq --unbuffered -r .text
tail = true
click-left = ecoz app texts
```

## Shell prompt

```sh
# bash: a dot before the prompt while a text is waiting
PS1='$(ecoz status --short)'"$PS1"
```

`--short` makes one quick local request each time the prompt is drawn; use `--follow` for anything
that stays on screen.
