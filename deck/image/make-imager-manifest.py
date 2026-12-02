#!/usr/bin/env python3
"""
make-imager-manifest.py - describe a built deck image for Raspberry Pi Imager.

Raspberry Pi Imager only offers its settings screen (username, password, Wi-Fi,
SSH...) for images listed in a manifest that says which setup method the image
uses. A plain image picked with "Use custom" gets no settings. The build
workflow runs this after each build and attaches the manifest to the release.

    python3 make-imager-manifest.py IMAGE.img.xz DOWNLOAD_URL ICON_URL > deck.rpi-imager-manifest
"""
import datetime
import hashlib
import json
import lzma
import os
import sys


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__.strip())
    image, url, icon = sys.argv[1:]

    dl_hash = hashlib.sha256()
    with open(image, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            dl_hash.update(chunk)

    ex_hash, ex_size = hashlib.sha256(), 0
    with lzma.open(image, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            ex_hash.update(chunk)
            ex_size += len(chunk)

    entry = {
        "name": "Offline Family Wiki deck",
        "description": "Raspberry Pi OS (64-bit) with the offline library, home screen and radio "
                       "controls. Sets itself up from the internet on first start.",
        "url": url,
        "icon": icon,
        "website": "https://github.com/brazos23/offline_fam_wiki",
        "release_date": datetime.date.today().isoformat(),
        "extract_size": ex_size,
        "extract_sha256": ex_hash.hexdigest(),
        "image_download_size": os.path.getsize(image),
        "image_download_sha256": dl_hash.hexdigest(),
        # 64-bit Pi 3 covers the Pi 3B, 3B+ and Zero 2 W.
        "devices": ["pi5-64bit", "pi4-64bit", "pi3-64bit"],
        # The same customisation method as current Raspberry Pi OS (Trixie).
        "init_format": "cloudinit-rpi",
        # user_required: Imager insists on a username and password, so a deck
        # can't end up with no way to log in.
        "capabilities": ["user_required", "passwordless_sudo", "i2c", "spi"],
    }
    json.dump({"os_list": [entry]}, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
