#!/usr/bin/env bash
# setup-deck.sh - turn a Raspberry Pi into the offline library.
#
# Run on the Pi (Raspberry Pi OS, Bookworm or newer), from this folder:
#
#   Pi 3 cyberdeck (boots into a full-screen home screen; Wi-Fi, hotspot and
#   Bluetooth all start OFF and are switched on from the home screen):
#       sudo ./setup-deck.sh --kiosk --hotspot "Family Library" "pick-a-password"
#   Pi Zero W pocket library (no screen; hotspot always on for phones):
#       sudo ./setup-deck.sh --hotspot "Pocket Library" "pick-a-password"
#
# Other options:
#   --zim-dir DIR        where the .zim files live (default /srv/library/zims;
#                        use a USB drive path such as /mnt/library/zims if you like)
#   --port N             web port (default 80)
#   --keep-bluetooth     don't switch Bluetooth off at startup (use this if your
#                        keyboard or mouse is Bluetooth)
#   --wifi-country CC    two-letter country code for Wi-Fi rules (default US)
#
# After setup, just copy .zim files into the zims folder. The library picks
# them up by itself within a few seconds - no restart needed.
set -euo pipefail

ZIM_DIR=/srv/library/zims
PORT=80
KIOSK=0
HOTSPOT_SSID=""
HOTSPOT_PASS=""
KEEP_BT=no
COUNTRY=US
HERE="$(cd "$(dirname "$0")" && pwd)"

while [ $# -gt 0 ]; do
  case "$1" in
    --kiosk) KIOSK=1 ;;
    --hotspot) HOTSPOT_SSID="${2:?ssid}"; HOTSPOT_PASS="${3:?password}"; shift 2 ;;
    --zim-dir) ZIM_DIR="${2:?dir}"; shift ;;
    --port) PORT="${2:?port}"; shift ;;
    --keep-bluetooth) KEEP_BT=yes ;;
    --wifi-country) COUNTRY="${2:?country}"; shift ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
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
apt-get install -y -qq kiwix-tools avahi-daemon nginx >/dev/null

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
echo "==> Library server (Kiwix, behind nginx on port $PORT)"
cat > /etc/systemd/system/kiwix-library.service <<EOF
[Unit]
Description=Offline library (kiwix-serve)
After=network.target local-fs.target
RequiresMountsFor=$ZIM_DIR

[Service]
ExecStartPre=/usr/local/bin/library-refresh
ExecStart=/usr/bin/kiwix-serve --library $LIB/library.xml --monitorLibrary --customIndex $LIB/home/index.html --address 127.0.0.1 --port 8080 --threads $THREADS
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

# Offline map: the map page (with its fonts and icons) and the US search service.
# The map data itself (about 20-25 GB) is downloaded by map/get_maps.py into
# /srv/library/maps during first-time setup or with the Update button.
echo "==> Offline map (page and search service)"
install -d -m 755 /opt/deck/map /srv/library/maps
cp -r "$HERE/map/." /opt/deck/map/
find /opt/deck/map -name __pycache__ -prune -exec rm -rf {} +
chmod -R a+rX /opt/deck/map
# Touch helpers for the deck's own screen: the Back/Home bar and the PDF reader.
install -d -m 755 /opt/deck/ui
cp -r "$HERE/ui/." /opt/deck/ui/
chmod -R a+rX /opt/deck/ui
cat > /etc/systemd/system/deck-map-search.service <<UNIT
[Unit]
Description=Offline map search (US addresses, towns, places)
After=network.target

[Service]
ExecStart=/usr/bin/python3 -I /opt/deck/map/search_server.py
User=nobody
Restart=always
RestartSec=3
Nice=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable deck-map-search.service >/dev/null 2>&1 || true
systemctl restart deck-map-search.service

# nginx answers on the public port and passes requests to Kiwix. It fixes PDFs
# that some collections embed in their pages (Chrome blocks them otherwise) and
# shares setup/update progress so the library page can show it on any device.
echo "==> Web front (nginx, port $PORT)"
install -d -m 755 /var/lib/cyberdeck
install -m 644 "$HERE/web/deck-csp-map.conf" /etc/nginx/conf.d/deck-csp-map.conf
sed "s|@PORT@|$PORT|g" "$HERE/web/deck-site.conf" > /etc/nginx/sites-available/deck
ln -sf /etc/nginx/sites-available/deck /etc/nginx/sites-enabled/deck
rm -f /etc/nginx/sites-enabled/default
if nginx -t >/dev/null 2>&1; then
  systemctl enable nginx >/dev/null 2>&1 || true
  systemctl restart nginx
else
  echo "    WARNING: nginx configuration problem:"; nginx -t
fi

URL="http://localhost"; [ "$PORT" = 80 ] || URL="http://localhost:$PORT"

HOME_DIR=$(getent passwd "$DESK_USER" | cut -d: -f6)
BROWSER=""
MODE=pocket
[ "$KIOSK" = 1 ] && MODE=deck

# ---------------------------------------------------------------- radios --
echo "==> Radio controls (Wi-Fi, hotspot, Bluetooth)"
install -m 755 -o root -g root "$HERE/launcher/deck-ctl" /usr/local/sbin/deck-ctl
if command -v raspi-config >/dev/null; then raspi-config nonint do_wifi_country "$COUNTRY" || true; fi

HOTSPOT_NOTE=""
if command -v nmcli >/dev/null; then
  # Old name used by earlier versions of this script.
  nmcli connection delete library-hotspot >/dev/null 2>&1 || true
  if [ "$MODE" = deck ] && [ -z "$HOTSPOT_SSID" ] && ! nmcli connection show deck-hotspot >/dev/null 2>&1; then
    HOTSPOT_SSID="Family Library"
    HOTSPOT_PASS=$(tr -dc 'a-km-z2-9' < /dev/urandom | head -c 10 || true)
    HOTSPOT_NOTE="(made up for you; the home screen shows it when the hotspot is on)"
  fi
  if [ -n "$HOTSPOT_SSID" ]; then
    echo "==> Phone hotspot \"$HOTSPOT_SSID\""
    AUTO=no; [ "$MODE" = pocket ] && AUTO=yes
    nmcli connection delete deck-hotspot >/dev/null 2>&1 || true
    nmcli connection add type wifi ifname wlan0 con-name deck-hotspot autoconnect "$AUTO" \
      ssid "$HOTSPOT_SSID" 802-11-wireless.mode ap 802-11-wireless.band bg \
      ipv4.method shared ipv4.addresses 10.42.0.1/24 \
      wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$HOTSPOT_PASS" \
      connection.autoconnect-priority 100 >/dev/null
  fi
  # Phones on the hotspot can type http://wiki.lan (the hotspot's own DNS answers it).
  # The QR codes use the IP address, since some Android phones skip the hotspot's DNS.
  mkdir -p /etc/NetworkManager/dnsmasq-shared.d
  echo "address=/wiki.lan/10.42.0.1" > /etc/NetworkManager/dnsmasq-shared.d/deck-wiki.conf
else
  echo "    NetworkManager not found (needs Raspberry Pi OS Bookworm or newer): no hotspot or Wi-Fi controls."
fi

if [ "$KIOSK" = 1 ]; then
  BROWSER=$(command -v chromium || command -v chromium-browser || true)
  if [ -z "$BROWSER" ]; then
    apt-get install -y -qq chromium >/dev/null 2>&1 || apt-get install -y -qq chromium-browser >/dev/null
    BROWSER=$(command -v chromium || command -v chromium-browser)
  fi
fi

cat > /etc/deck.conf <<CONF
# Settings for the deck's radio controls and home screen (written by setup-deck.sh).
MODE=$MODE
HOTSPOT_CON=deck-hotspot
KEEP_BLUETOOTH=$KEEP_BT
BROWSER=$BROWSER
CONF

# At every startup: deck = Wi-Fi, hotspot and Bluetooth off; pocket = Bluetooth off.
cat > /etc/systemd/system/deck-boot.service <<UNIT
[Unit]
Description=Switch radios off at startup to save battery
After=NetworkManager.service bluetooth.service
Wants=NetworkManager.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/deck-ctl boot

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable deck-boot.service >/dev/null

# ----------------------------------------------------------- home screen --
if [ "$KIOSK" = 1 ]; then
  echo "==> Deck home screen"
  # Makes the QR codes phones scan to join the hotspot (optional: text is shown without it).
  apt-get install -y -qq python3-qrcode >/dev/null || echo "    (couldn't install python3-qrcode: no QR codes, text only)"
  mkdir -p /opt/deck
  install -m 644 "$HERE/launcher/deck-launcher.py" "$HERE/launcher/launcher.html" "$HERE/launcher/collections.html" "$HERE/get_zims.py" /opt/deck/
  install -m 755 "$HERE/launcher/deck-home" /usr/local/bin/deck-home
  # On-screen keyboard for the touch screen (squeekboard): starts by itself when a
  # touch screen is found at login; text boxes on the deck's pages bring it up.
  apt-get install -y -qq squeekboard >/dev/null 2>&1 || echo "    (couldn't install squeekboard: no on-screen keyboard)"
  if command -v raspi-config >/dev/null && command -v squeekboard >/dev/null; then
    raspi-config nonint do_squeekboard S2 >/dev/null 2>&1 || true
  fi
  # Every Chromium window: real touch (native Wayland) and the on-screen keyboard.
  if [ -d /etc/chromium.d ] || command -v chromium >/dev/null; then
    install -d /etc/chromium.d
    cat > /etc/chromium.d/deck-touch <<'FLAGS'
# Added by the deck's setup: touch screens get real touch (not mouse emulation)
# and the on-screen keyboard (squeekboard) in text boxes.
export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --ozone-platform-hint=auto --enable-wayland-ime --wayland-text-input-version=3"
FLAGS
  fi
  # The home screen's Update button (newest deck software + collections).
  install -m 755 "$HERE/firstboot/cyberdeck-setup" /usr/local/sbin/cyberdeck-setup
  install -d -m 755 /var/lib/cyberdeck

  # The home screen may run deck-ctl (and only deck-ctl) as root without a password.
  SUDOERS=$(mktemp)
  echo "$DESK_USER ALL=(root) NOPASSWD: /usr/local/sbin/deck-ctl" > "$SUDOERS"
  if visudo -cf "$SUDOERS" >/dev/null; then
    install -m 440 -o root -g root "$SUDOERS" /etc/sudoers.d/deck-ctl
  else
    echo "    WARNING: couldn't add the sudo rule; the connection switches won't work."
  fi
  rm -f "$SUDOERS"

  # Earlier versions opened the library itself at login.
  rm -f "$HOME_DIR/.config/autostart/offline-library.desktop" "$HOME_DIR/Desktop/offline-library.desktop"
  mkdir -p "$HOME_DIR/.config/autostart" "$HOME_DIR/Desktop"
  cat > "$HOME_DIR/.config/autostart/deck-home.desktop" <<ENTRY
[Desktop Entry]
Type=Application
Name=Deck Home
Exec=/usr/local/bin/deck-home
X-GNOME-Autostart-enabled=true
ENTRY
  # Desktop icons to get back to the home screen, or open the library in a window.
  cat > "$HOME_DIR/Desktop/deck-home.desktop" <<ENTRY
[Desktop Entry]
Type=Application
Name=Deck Home
Comment=Back to the deck's home screen
Icon=go-home
Exec=/usr/local/bin/deck-home
ENTRY
  cat > "$HOME_DIR/Desktop/family-wiki.desktop" <<ENTRY
[Desktop Entry]
Type=Application
Name=Offline Family Wiki
Icon=accessories-dictionary
Exec=$BROWSER --new-window $URL
ENTRY
  chmod +x "$HOME_DIR/Desktop/deck-home.desktop" "$HOME_DIR/Desktop/family-wiki.desktop"
  chown -R "$DESK_USER": "$HOME_DIR/.config/autostart" "$HOME_DIR/Desktop"
  # ---- Look: desktop wallpaper and Chromium colours match the home screen ----
  echo "==> Desktop wallpaper and browser colours"
  install -D -m 644 "$HERE/theme/wallpaper.png" /usr/share/deck/wallpaper.png
  # Chromium reads policies from either folder depending on the package name.
  for d in /etc/chromium/policies/managed /etc/chromium-browser/policies/managed; do
    install -D -m 644 "$HERE/theme/chromium-policy.json" "$d/deck-theme.json"
  done
  # The Pi desktop (pcmanfm) keeps one settings file per screen; set every one we
  # can find, plus the usual names for HDMI and the 7" display.
  set_desktop_key() {  # file key value
    if grep -q "^$2=" "$1"; then sed -i "s|^$2=.*|$2=$3|" "$1"; else echo "$2=$3" >> "$1"; fi
  }
  for prof in LXDE-pi LXDE; do
    dir="$HOME_DIR/.config/pcmanfm/$prof"
    mkdir -p "$dir"
    for f in "$dir"/desktop-items-*.conf "$dir/desktop-items-0.conf" "$dir/desktop-items-HDMI-A-1.conf" \
             "$dir/desktop-items-HDMI-A-2.conf" "$dir/desktop-items-DSI-1.conf"; do
      [ -e "$f" ] || printf '[*]\n' > "$f"
      set_desktop_key "$f" wallpaper_mode crop
      set_desktop_key "$f" wallpaper /usr/share/deck/wallpaper.png
      set_desktop_key "$f" desktop_bg '#f3ead7'
      set_desktop_key "$f" desktop_fg '#1d1d1b'
      set_desktop_key "$f" desktop_shadow '#f3ead7'
    done
  done
  chown -R "$DESK_USER": "$HOME_DIR/.config/pcmanfm"

  # Log in to the desktop automatically (the home screen opens on top of it).
  if command -v raspi-config >/dev/null; then raspi-config nonint do_boot_behaviour B4 || true; fi
fi

HOST=$(hostname)
echo
echo "All set."
echo "  Put .zim files in:   $ZIM_DIR"
echo "  On this Pi:          $URL"
echo "  From other devices:  http://$HOST.local$( [ "$PORT" = 80 ] || echo ":$PORT")"
if [ -n "$HOTSPOT_SSID" ]; then
  echo "  Phone hotspot:       \"$HOTSPOT_SSID\", password: $HOTSPOT_PASS $HOTSPOT_NOTE"
  echo "                       phones open http://wiki.lan (or http://10.42.0.1)"
fi
if [ "$KIOSK" = 1 ]; then
  echo
  echo "  After a reboot the deck opens its home screen, with Wi-Fi, the hotspot and"
  echo "  Bluetooth OFF. Switch them on from the home screen when you need them."
  echo "  NOTE: if you're connected over Wi-Fi/SSH right now, you'll lose that connection"
  echo "  after rebooting until Wi-Fi is switched on at the deck (Ethernet keeps working)."
  echo "  Reboot now:  sudo reboot"
elif [ -n "$HOTSPOT_SSID" ]; then
  echo "  The hotspot starts on the next reboot (it uses the Wi-Fi, so the Pi leaves"
  echo "  your home Wi-Fi). Reboot now:  sudo reboot"
fi
exit 0
