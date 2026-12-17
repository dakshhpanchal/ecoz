# Login codes

When a one-time code reaches your phone (an SMS from your bank, a sign-in code from an app), the
laptop shows it in a notification with a **Copy code** button. No retyping from the phone.

## Set it up once

1. **On the phone:** in the Penger app, switch on **Login codes on the laptop**. Android asks whether
   Penger may read texts: allow it, so codes sent by SMS are found even when Android hides them in
   notifications (see below). Codes from other apps' notifications need notification access, which
   Penger already asks for when you switch on notification mirroring.
2. **On the laptop:** nothing to do. If you would rather have codes copied without a click, switch on
   **Settings → Copy login codes automatically**, or run `penger codes on`. It is off by default.

**Receive from laptop** must be on in the phone app: texts are only watched while Penger is connected.

## What happens to a code

- The phone looks for a code in each new text and notification. It needs a word like "code",
  "OTP", "verification" or "password" nearby (in several languages), takes 4 to 8 digits or a short
  mix of capitals and digits, and skips amounts, dates, times, phone numbers and card endings.
- Only the code and the app's name (or the sender of a text) go to the laptop, never the message.
- On the laptop the notification is marked transient, so it isn't kept in the notification history.
- **Copy code** puts the code on the clipboard marked as a password
  (`x-kde-passwordManagerHint: secret`), so Klipper and other clipboard managers don't keep it in
  their history. Penger's clipboard sync doesn't send it back to the phone either.
- After 60 seconds the clipboard is cleared, if it still holds the code.
- Codes are never written to disk or to the journal.

Keeping codes out of the history needs a Wayland session on KDE Plasma or a wlroots compositor (the
`ext-data-control` or `wlr-data-control` protocol). On X11 the code is copied normally and may show
up in Klipper's history until it's cleared. GNOME has no clipboard history of its own.

## Android 15 hides codes in notifications

From Android 15, notifications that contain a one-time code are shown to ordinary notification
listeners with the text replaced by "Sensitive notification content hidden". Penger then finds no
code in them and sends nothing. Codes that arrive by SMS still work, because Penger reads them from
the inbox (that's why it asks to read texts).

For codes that arrive only as app notifications (an authenticator app, a banking app), you can let
Penger see them with one command over USB debugging:

```bash
adb shell cmd appops set app.penger RECEIVE_SENSITIVE_NOTIFICATIONS allow
```

This lasts until Penger is uninstalled. To undo it, run the same command with `default` instead of
`allow`.
