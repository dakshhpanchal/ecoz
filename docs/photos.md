# Photos

The laptop app's **Photos** page shows your phone's newest photos and screenshots. Click one to get
the full photo, then copy it, save it to `~/Pictures/Phone`, or drag it into a folder or another app.

## Set it up once

1. **On the phone:** in the Penger app, switch on **Recent photos on the laptop**. Android asks
   which photos Penger may see. "Allow all" shows your newest photos; on Android 14 and newer,
   "Select photos" works too, and then the laptop sees only the ones you picked.
2. **Leave out folders** if you like: type folder names, separated by commas (for example
   `WhatsApp Images, Private`). Photos in those folders are never listed or sent.
3. **On the laptop:** nothing to do. Open the app's **Photos** page.

It is off by default. **Receive from laptop** must be on in the phone app.

## What moves, and when

- **Thumbnails** (small, about 256 pixels) of your last 30 photos are sent only while the Photos page
  is open. The laptop keeps them in memory and forgets them when the app closes.
- **A full photo** is sent only when you click it. It waits in a private cache folder
  (`~/.cache/penger/from-phone`, only the last six are kept) until you save it somewhere.
- **New photos:** while the feature is on, the phone hears from Android when a photo is added (no
  polling), so the open page refreshes by itself.
- **Screenshots:** a new screenshot on the phone shows a **Copy screenshot** notification on the
  laptop. One click puts it on the clipboard. Turn that off in **Settings → Photos** or with
  `penger screenshots off`.

`penger photos` lists the same photos in a terminal.

## Take a photo or scan a page from the laptop

Press **Take Photo** or **Scan Document** on the Photos page, or run `penger photo` or
`penger scan`. Your phone shows a notification; tap it and the phone's own camera app opens. Take
the picture and accept it: a moment later it is on the laptop's clipboard and saved in
`~/Pictures/Phone` (as "Photo …" or "Scan …"). This works whether or not **Recent photos** is on,
and the phone needs no camera permission for it: its camera app takes the picture.

A **scan** is straightened on the laptop: Penger finds the page's four edges and corrects the
perspective, so a page photographed at an angle comes out as a flat rectangle. That needs OpenCV
for Python, which most distributions package:

```bash
sudo apt install python3-opencv     # Debian / Ubuntu
sudo dnf install python3-opencv     # Fedora
sudo pacman -S python-opencv        # Arch
python3 -c "import cv2"             # no output means it's there
```

Without it, or when the page's edges aren't clear (a white page on a white desk), the scan is kept
exactly as taken and the notification says so. The work runs in a separate short-lived process, so
the background service never loads OpenCV itself.

The laptop's request expires after 15 minutes, and the phone can only send a picture the laptop
asked for.
