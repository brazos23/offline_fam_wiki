#!/bin/bash -e
# install-into-image.sh - runs INSIDE the Raspberry Pi OS image while it is being
# built (pi-gen). It puts the deck in place and arranges for the real setup to run
# on the first start, because that needs the running system and the internet
# (NetworkManager, the hotspot, and the collections to download).
SRC=/opt/cyberdeck

install -m 755 "$SRC/deck/launcher/deck-ctl" /usr/local/sbin/deck-ctl
install -m 755 "$SRC/deck/firstboot/cyberdeck-setup" /usr/local/sbin/cyberdeck-setup
install -d /opt/deck
install -m 644 "$SRC/deck/launcher/deck-launcher.py" "$SRC/deck/launcher/launcher.html" "$SRC/deck/launcher/collections.html" "$SRC/deck/get_zims.py" /opt/deck/
install -m 755 "$SRC/deck/launcher/deck-home" /usr/local/bin/deck-home
install -d -m 755 /opt/deck/ui
cp -r "$SRC/deck/ui/." /opt/deck/ui/

# First start: set up from the internet (see deck/firstboot/cyberdeck-setup).
install -m 644 "$SRC/deck/firstboot/cyberdeck-firstboot.service" /etc/systemd/system/
systemctl enable cyberdeck-firstboot.service
install -d -m 755 /var/lib/cyberdeck
touch /var/lib/cyberdeck/firstboot-pending

# Open the home screen at login, for whichever user Raspberry Pi Imager creates.
# It shows the setup progress until setup has finished.
cat > /etc/xdg/autostart/deck-home.desktop <<EOF
[Desktop Entry]
Type=Application
Name=Deck Home
Exec=/usr/local/bin/deck-home
X-GNOME-Autostart-enabled=true
EOF

# The deck's look from the very first start.
install -D -m 644 "$SRC/deck/theme/wallpaper.png" /usr/share/deck/wallpaper.png
for d in /etc/chromium/policies/managed /etc/chromium-browser/policies/managed; do
  install -D -m 644 "$SRC/deck/theme/chromium-policy.json" "$d/deck-theme.json"
done
for f in /etc/xdg/pcmanfm/*/desktop-items-*.conf; do
  [ -e "$f" ] || continue
  sed -i -e 's|^wallpaper=.*|wallpaper=/usr/share/deck/wallpaper.png|' \
         -e 's|^wallpaper_mode=.*|wallpaper_mode=crop|' \
         -e 's|^desktop_bg=.*|desktop_bg=#f3ead7|' \
         -e 's|^desktop_fg=.*|desktop_fg=#1d1d1b|' \
         -e 's|^desktop_shadow=.*|desktop_shadow=#f3ead7|' "$f"
done

# Raspberry Pi Touch Display 2: switch on its driver, in landscape with the
# ribbon cable on the left (rotation=90, confirmed on the deck). Harmless on a
# Pi with no touchscreen (TV only, or a Pi Zero 2 W). For the older 7" display,
# or the other way up, see the README.
CFG=/boot/firmware/config.txt
if [ -f "$CFG" ] && ! grep -q "vc4-kms-dsi-ili9881-7inch" "$CFG"; then
  printf '\n[all]\n# Touch Display 2, landscape (ribbon on the left)\ndtoverlay=vc4-kms-dsi-ili9881-7inch,rotation=90\n' >> "$CFG"
fi

# The desktop's screen layout for the Touch Display 2: landscape (transform 270,
# as set on the deck in Screen Configuration). Copied into each new user's home.
# The second profile keeps the rotation when a TV is plugged in too.
install -d /etc/skel/.config/kanshi
cat > /etc/skel/.config/kanshi/config <<'KANSHI'
profile {
	output DSI-1 enable transform 270
}

profile {
	output DSI-1 enable transform 270
	output HDMI-A-1 enable
}
KANSHI

# Library folder ready for the downloads.
install -d -m 755 /srv/library/zims
