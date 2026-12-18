#!/bin/sh
# Install the ecoz laptop side for the current user. Nothing here needs root.
#
#   ./install.sh              install and start the service
#   ./install.sh --no-start   install the files only
#
# Supports both GNOME and KDE Plasma (Wayland and X11).
# Links the `ecoz` command,
# installs the systemd user service that points at THIS checkout,
# and configures the settings launcher and file manager integrations.
set -eu

REPO=$(cd "$(dirname "$0")" && pwd)
START=1
[ "${1:-}" = "--no-start" ] && START=0

BIN="$HOME/.local/bin"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}"
UNITS="$CONF/systemd/user"

say() { printf '  %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }

echo "Checking what ecoz needs..."
command -v python3 >/dev/null 2>&1 || { warn "python3 is required"; exit 1; }
python3 -c "import gi" 2>/dev/null || warn "missing python3-gi (PyGObject): the service and the app need it"
python3 -c "import cryptography" 2>/dev/null || warn "missing python3-cryptography: needed only for unlock with the phone"
command -v openssl >/dev/null 2>&1 || warn "missing openssl: needed to create the service's certificate"
command -v notify-send >/dev/null 2>&1 || warn "missing notify-send (libnotify-bin): used for confirmations"
command -v xdg-open >/dev/null 2>&1 || warn "missing xdg-open (xdg-utils): used to open links from the phone"
python3 -c "import gi; gi.require_version('Adw', '1'); from gi.repository import Adw; assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 5)" 2>/dev/null \
  || warn "the ecoz app needs libadwaita 1.5 or newer (gir1.2-adw-1); the background service works without it"
case ":$PATH:" in *":$BIN:"*) ;; *) warn "$BIN is not on your PATH, so the 'ecoz' command won't be found until it is" ;; esac

DESKTOP=$(python3 -c "import sys; sys.path.insert(0, '$REPO/daemon'); from desktop.detect import detect_desktop_name; print(detect_desktop_name())" 2>/dev/null || echo "generic")
SESSION=$(python3 -c "import sys; sys.path.insert(0, '$REPO/daemon'); from desktop.detect import detect_session_type; print(detect_session_type())" 2>/dev/null || echo "unknown")

say "desktop:   $DESKTOP ($SESSION)"

echo "Installing..."
mkdir -p "$BIN" "$UNITS" "$DATA/applications"

ln -sf "$REPO/bin/ecoz" "$BIN/ecoz"
say "command:   $BIN/ecoz"

sed "s#%h/probes/ecoz#$REPO#" "$REPO/daemon/ecoz.service" > "$UNITS/ecoz.service"
say "service:   $UNITS/ecoz.service"

cp "$REPO/daemon/ecoz-phone-near.target" "$UNITS/ecoz-phone-near.target"
say "target:    $UNITS/ecoz-phone-near.target  (started while the phone is near: docs/hooks.md)"

mkdir -p "$DATA/icons/hicolor/scalable/apps" "$DATA/icons/hicolor/symbolic/apps"
cp "$REPO/integrations/icons/ecoz.svg" "$DATA/icons/hicolor/scalable/apps/ecoz.svg"
cp "$REPO/integrations/icons/ecoz-symbolic.svg" "$DATA/icons/hicolor/symbolic/apps/ecoz-symbolic.svg"
command -v gtk4-update-icon-cache >/dev/null 2>&1 && [ -f "$DATA/icons/hicolor/index.theme" ] \
  && gtk4-update-icon-cache -q "$DATA/icons/hicolor" 2>/dev/null || true
say "icons:     $DATA/icons/hicolor  (ecoz the cat)"

sed "s#@HOME@#$HOME#" "$REPO/integrations/ecoz.desktop.in" > "$DATA/applications/ecoz.desktop"
say "launcher:  $DATA/applications/ecoz.desktop  (opens the ecoz app)"

# File manager integrations based on detected environment
if [ "$DESKTOP" = "KDE" ] || command -v dolphin >/dev/null 2>&1; then
  mkdir -p "$DATA/kio/servicemenus"
  # Full path: Dolphin runs this with the desktop session's PATH, which often lacks ~/.local/bin.
  # KIO ignores service menus in the user's folder unless they are executable.
  sed "s#@HOME@#$HOME#" "$REPO/integrations/dolphin/ecoz-send-to-phone.desktop.in" > "$DATA/kio/servicemenus/ecoz-send-to-phone.desktop"
  chmod 755 "$DATA/kio/servicemenus/ecoz-send-to-phone.desktop"
  say "Dolphin:   right-click a file > Send to Phone"
fi

if [ "$DESKTOP" = "GNOME" ] || command -v nautilus >/dev/null 2>&1 || [ -d "$DATA/nautilus" ]; then
  mkdir -p "$DATA/nautilus/scripts"
  ln -sf "$REPO/integrations/nautilus/Send to Phone" "$DATA/nautilus/scripts/Send to Phone"
  say "Files:     right-click a file > Scripts > Send to Phone"
fi

# Browser extension: register its native-messaging host with each installed browser (docs/browser.md).
# The host is started by the browser only while the extension sends something.
HOST="$REPO/integrations/browser/ecoz-browser-host"
EXTENSION_ID="biikekcckkfckhbcbdegjlplgfdhjbfn"   # fixed by the "key" in the extension's manifest.json
BROWSERS=""
host_manifest() {  # $1 = folder, $2 = "allowed_extensions" or "allowed_origins" line
  mkdir -p "$1"
  cat > "$1/app.ecoz.browser.json" <<JSON
{
  "name": "app.ecoz.browser",
  "description": "ecoz browser extension helper",
  "path": "$HOST",
  "type": "stdio",
  $2
}
JSON
}
for dir in "$HOME/.mozilla" "$HOME/.librewolf"; do
  if [ -d "$dir" ]; then
    host_manifest "$dir/native-messaging-hosts" '"allowed_extensions": ["ecoz@ecoz.app"]'
    BROWSERS="$BROWSERS $(basename "$dir" | tr -d .)"
  fi
done
for name in google-chrome google-chrome-beta google-chrome-unstable chromium BraveSoftware/Brave-Browser microsoft-edge vivaldi; do
  if [ -d "$CONF/$name" ]; then
    host_manifest "$CONF/$name/NativeMessagingHosts" "\"allowed_origins\": [\"chrome-extension://$EXTENSION_ID/\"]"
    BROWSERS="$BROWSERS $(basename "$name")"
  fi
done
if [ -n "$BROWSERS" ]; then
  say "browsers: $BROWSERS  (load integrations/browser/extension: docs/browser.md)"
fi

if [ "$START" -eq 1 ]; then
  systemctl --user daemon-reload
  systemctl --user reenable ecoz  # reenable: drops links an older install made (default.target started it before the desktop)
  systemctl --user restart ecoz
  say "service:   ecoz.service started (and starts with every desktop login)"
fi

cat <<NEXT

Done. Next:
  1. Build and install the phone app:   cd android && ./gradlew assembleDebug
                                        adb install -r app/build/outputs/apk/debug/app-debug.apk
  2. Run  ecoz pair  and get the code onto the phone, then paste or scan it in the app.
  See the README for the full walkthrough.
NEXT
