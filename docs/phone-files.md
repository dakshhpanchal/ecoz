# Browsing the phone's files

Open a folder of your phone in the laptop's file manager, as **Phone** in the sidebar of Files
(Nautilus) or Dolphin, and drag files out of it like any other folder.

## Set up

1. **On the phone**, in the Penger app, switch on **Browse this phone from the laptop** and choose
   the folder to share with Android's folder picker: `Download`, `DCIM`, `Documents`, or the whole
   internal storage if you like. The laptop sees that folder and what's inside it, nothing else.
2. **On the laptop**, switch on **Browse my phone's files** in Settings under **Phone files**, or:

   ```sh
   penger phone-files on
   ```

3. Open it: **Open** in Settings, or

   ```sh
   penger phone-files open
   ```

   The folder opens in your file manager and a **Phone** bookmark appears in its sidebar. It stays
   there while you browse.

`penger phone-files close` ends it. It also ends by itself after 15 minutes without use, and when
the phone disconnects; the bookmark goes with it.

**Changing files** (copying onto the phone, new folders, renaming, deleting) is off by default. It
needs **Let the laptop change files** in the phone app *and* on the laptop
(`penger phone-files write on`).

## How it works

The phone never listens on the network, so nothing new is reachable on it, whichever Wi-Fi you're
on. While you browse, the Penger service runs a small WebDAV server on the laptop, on
`127.0.0.1:8766` only. Files and Dolphin talk to that (`dav://127.0.0.1:8766/` through GVfs, or
`webdav://127.0.0.1:8766/` through KIO). Each request is passed to the phone as an event on the
connection it already keeps open, and the phone answers over the same TLS link, pinned to the
laptop's certificate and carrying the pairing token, exactly like everything else Penger sends.

- **Who can open it:** only programs running as you. The service looks up who owns each
  connection to the local server and refuses anyone else on the laptop, so there's no password to
  type or leak.
- **When the phone serves:** only between the laptop's "start" and "stop". It forgets the session
  when the connection drops or after 20 minutes without a request, and it answers nothing when
  the switch in its app is off.
- **Nothing is copied ahead of time.** Folder listings and files travel only when the file manager
  asks for them; a video you scrub through is read piece by piece.

## Limits

- One folder, the one you picked. Android's folder picker doesn't offer the top of a few special
  places (the `Android/data` folder, for one).
- Speed depends on your Wi-Fi; every folder you open is a round trip to the phone, so folders with
  thousands of files take a moment to list.
- Moving a file into another folder isn't possible (Android's folder access only renames in place);
  copy it and delete the original instead. Copying within the phone goes through the laptop.
- File managers may show times without seconds, and no thumbnails until a file is read.
- KDE: Dolphin opens `webdav://` with KIO, which needs no mounting; GNOME and others use
  `gio mount`.
- Port 8766 must be free (or set `PENGER_DAV_PORT` for the service).
