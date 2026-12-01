#!/usr/bin/env bash
# setup-deck.sh - turn a Raspberry Pi into the offline library.
#
# Run on the Pi (Raspberry Pi OS, Bookworm or newer), from this folder:
#
#   Pi 3 with a screen/TV (boots straight into the library):
#       sudo ./setup-deck.sh --kiosk
#   Add its own Wi-Fi so phones can use it too:
#       sudo ./setup-deck.sh --kiosk --hotspot "Family Library" "pick-a-password"
#   Pi Zero W pocket library (no screen, phones connect over Wi-Fi):
#       sudo ./setup-deck.sh --hotspot "Pocket Library" "pick-a-password"
#
# Other options:
#   --zim-dir DIR   where the .zim files live (default /srv/library/zims;
#                   use a USB drive path such as /mnt/library/zims if you like)
#   --port N        web port (default 80)
#
# After setup, just copy .zim files into the zims folder. The library picks
# them up by itself within a few seconds - no restart needed.
set -euo pipefail

ZIM_DIR=/srv/library/zims
PORT=80
KIOSK=0
HOTSPOT_SSID=""
HOTSPOT_PASS=""
HERE="$(cd "$(dirname "$0")" && pwd)"

while [ $# -gt 0 ]; do
  case "$1" in
    --kiosk) KIOSK=1 ;;
    --hotspot) HOTSPOT_SSID="${2:?ssid}"; HOTSPOT_PASS="${3:?password}"; shift 2 ;;
    --zim-dir) ZIM_DIR="${2:?dir}"; shift ;;
    --port) PORT="${2:?port}"; shift ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
  shift
done

[ "$(id -u)" = 0 ] || { echo "Please run with sudo."; exit 1; }
if [ -n "$HOTSPOT_PASS" ] && [ "${#HOTSPOT_PASS}" -lt 8 ]; then
  echo "The Wi-Fi password must be at least 8 characters."; exit 1
fi

DESK_USER="${SUDO_USER:-$(getent passwd 1000 | cut -d: -f1)}"
LIB=/srv/library
mkdir -p "$LIB/home" "$ZIM_DIR"
chown "$DESK_USER": "$ZIM_DIR" || true

echo "==> Installing Kiwix"
apt-get update -qq
apt-get install -y -qq kiwix-tools avahi-daemon >/dev/null

echo "==> Home page"
install -m 644 "$HERE/home/index.html" "$LIB/home/index.html"

echo "==> Library refresh script"
cat > /usr/local/bin/library-refresh <<EOF
#!/usr/bin/env bash
# Rebuilds the list of collections from every .zim in $ZIM_DIR.
# kiwix-serve notices the new list and reloads by itself.
set -u
NEW=\$(mktemp $LIB/.library-new.XXXXXX)
rm -f "\$NEW"
found=0
for z in "$ZIM_DIR"/*.zim; do
  [ -e "\$z" ] || continue
  if kiwix-manage "\$NEW" add "\$z" >/dev/null 2>&1; then
    found=1
  else
    echo "library-refresh: skipping unreadable file \$z (still copying?)" >&2
  fi
done
if [ \$found = 0 ]; then
  printf '<?xml version="1.0" encoding="UTF-8" ?>\n<library version="20110515"></library>\n' > "\$NEW"
fi
chmod 644 "\$NEW"
mv -f "\$NEW" $LIB/library.xml
EOF
chmod 755 /usr/local/bin/library-refresh
/usr/local/bin/library-refresh

THREADS=$(nproc)
echo "==> Library web server (port $PORT)"
cat > /etc/systemd/system/kiwix-library.service <<EOF
[Unit]
Description=Offline library (kiwix-serve)
After=network.target local-fs.target
RequiresMountsFor=$ZIM_DIR

[Service]
ExecStartPre=/usr/local/bin/library-refresh
ExecStart=/usr/bin/kiwix-serve --library $LIB/library.xml --monitorLibrary --customIndex $LIB/home/index.html --port $PORT --threads $THREADS
Restart=always
RestartSec=3
Nice=-5

[Install]
WantedBy=multi-user.target
EOF

# Re-scan automatically whenever a .zim is added or removed.
cat > /etc/systemd/system/library-refresh.service <<EOF
[Unit]
Description=Rescan offline library ZIM folder

[Service]
Type=oneshot
ExecStartPre=/bin/sleep 5
# Restarting re-reads every ZIM (a rebuilt ZIM gets a new ID, so a plain reload isn't enough).
ExecStart=/bin/systemctl restart kiwix-library.service
EOF
cat > /etc/systemd/system/library-refresh.path <<EOF
[Unit]
Description=Watch the offline library ZIM folder

[Path]
PathChanged=$ZIM_DIR

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now kiwix-library.service library-refresh.path >/dev/null
systemctl restart kiwix-library.service

URL="http://localhost"; [ "$PORT" = 80 ] || URL="http://localhost:$PORT"

if [ "$KIOSK" = 1 ]; then
  echo "==> Start the library full-screen when the desktop starts"
  BROWSER=$(command -v chromium || command -v chromium-browser || true)
  if [ -z "$BROWSER" ]; then
    apt-get install -y -qq chromium >/dev/null 2>&1 || apt-get install -y -qq chromium-browser >/dev/null
    BROWSER=$(command -v chromium || command -v chromium-browser)
  fi
  HOME_DIR=$(getent passwd "$DESK_USER" | cut -d: -f6)
  mkdir -p "$HOME_DIR/.config/autostart"
  # --start-fullscreen (not --kiosk) so F11 still gets you out of full screen.
  cat > "$HOME_DIR/.config/autostart/offline-library.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Offline Library
Exec=sh -c 'for i in \$(seq 30); do curl -s -o /dev/null $URL && break; sleep 1; done; exec $BROWSER --start-fullscreen --noerrdialogs --disable-session-crashed-bubble --no-first-run --check-for-update-interval=31536000 $URL'
X-GNOME-Autostart-enabled=true
EOF
  # A desktop icon too, in case the window gets closed.
  mkdir -p "$HOME_DIR/Desktop"
  sed 's/^Name=.*/Name=Offline Library/' "$HOME_DIR/.config/autostart/offline-library.desktop" \
    > "$HOME_DIR/Desktop/offline-library.desktop"
  chmod +x "$HOME_DIR/Desktop/offline-library.desktop"
  chown -R "$DESK_USER": "$HOME_DIR/.config/autostart" "$HOME_DIR/Desktop"
  # Log in to the desktop automatically.
  if command -v raspi-config >/dev/null; then raspi-config nonint do_boot_behaviour B4 || true; fi
fi

if [ -n "$HOTSPOT_SSID" ]; then
  echo "==> Wi-Fi hotspot \"$HOTSPOT_SSID\""
  if ! command -v nmcli >/dev/null; then
    echo "NetworkManager not found (needs Raspberry Pi OS Bookworm or newer). Skipping hotspot."
  else
    command -v raspi-config >/dev/null && raspi-config nonint do_wifi_country US || true
    nmcli connection delete library-hotspot >/dev/null 2>&1 || true
    nmcli connection add type wifi ifname wlan0 con-name library-hotspot autoconnect yes \
      ssid "$HOTSPOT_SSID" 802-11-wireless.mode ap 802-11-wireless.band bg \
      ipv4.method shared ipv4.addresses 10.42.0.1/24 \
      wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$HOTSPOT_PASS" \
      connection.autoconnect-priority 100 >/dev/null
    echo "    The hotspot starts on the next reboot."
    echo "    NOTE: while it is on, the Pi's Wi-Fi is used for the hotspot, so it can't join"
    echo "    your home Wi-Fi at the same time. To turn it off:  sudo nmcli connection delete library-hotspot"
  fi
fi

HOST=$(hostname)
echo
echo "All set."
echo "  Put .zim files in:   $ZIM_DIR"
echo "  On this Pi:          $URL"
echo "  From other devices:  http://$HOST.local$( [ "$PORT" = 80 ] || echo ":$PORT")"
[ -n "$HOTSPOT_SSID" ] && echo "  On the hotspot:      join \"$HOTSPOT_SSID\", then open http://10.42.0.1"
[ "$KIOSK" = 1 ] && echo "  Reboot to start the library full-screen:  sudo reboot"
exit 0
