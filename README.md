# Offline Library Cyberdeck

A Raspberry Pi that holds Wikipedia, medical and survival references, and your own
PDF/EPUB manuals. It all works with no internet. Plug it into any TV, or join its
Wi-Fi from a phone. One search box searches everything.

```
 ┌──────────── Pi 3 (main deck) ────────────┐
 │  kiwix-serve  ←  .zim files              │──HDMI──► TV / monitor / built-in screen
 │   ├ Wikipedia, WikiMed, survival guides  │
 │   └ "Family Library" (your PDFs + EPUBs) │──Wi-Fi hotspot──► phones, tablets
 └──────────────────────────────────────────┘
 Pi Zero W (each one) = a pocket copy: same software, smaller set of files, Wi-Fi only
```

What's in this folder:

| File | What it does | Where you run it |
|---|---|---|
| `deck/setup-deck.sh` | Installs everything on a Pi and starts the library at boot | On each Pi |
| `deck/get_zims.py` | Finds and downloads the newest Wikipedia, survival guides and so on | Pi 3 or any computer |
| `deck/home/index.html` | The library's front page: a big search box and collection tiles | Installed by setup |
| `deck/launcher/` | The deck's home screen (big app tiles and Wi-Fi/hotspot/Bluetooth switches) and its radio controls | Installed by setup (`--kiosk`) |
| `library-builder/make_library_zim.py` | Turns your PDFs and EPUBs into one searchable "Family Library" | Pi 3 or any computer |

---

## Quickest way: the ready-made image

Instead of steps 2–5, you can burn a ready-made image that sets itself up.

1. **Point Raspberry Pi Imager at the deck** (once, on each computer). Use Imager 2.x,
   the newest from raspberrypi.com:
   - Open **App Options → Content Repository → Use custom URL**, paste
     `https://github.com/brazos23/offline_fam_wiki/releases/latest/download/offline-family-wiki.rpi-imager-manifest`
     and click **Apply & Restart**.
   - This makes **Offline Family Wiki deck** appear in Imager's OS list, with the
     full settings screen. Imager downloads the newest image itself.
   - Picking the image file with **Use custom** does *not* work: Imager then shows no
     settings, and the deck starts with no username, no password and no SSH.
2. **Burn it:**
   - **Device:** your Pi model. Choose Raspberry Pi 3 for the Pi 3B, 3B+ and Zero 2 W.
   - **Operating system:** **Offline Family Wiki deck**.
   - **Storage:** a microSD card (128 GB or more), or a USB stick or SSD for a Pi 3B+.
   - **Customisation** (Imager requires a username and password for this image):
     - username and password
     - **your Wi-Fi** name and password, plus the Wi-Fi country
     - time zone
     - **SSH**, if you want to log in from another computer
3. **Start the Pi** with the stick plugged in. The Pi 3B+ boots from USB with no card
   inserted. The home screen shows **Setting up your deck**, which:
   - waits for internet (Ethernet works too)
   - gets the newest deck software from GitHub
   - installs everything
   - downloads the starter collections

   Installing takes a few minutes. The downloads take hours, mostly Wikipedia. Tap
   **Use the deck while this finishes** to use the library meanwhile; collections
   appear as they finish. If the Pi is switched off during a download, it continues
   where it stopped at the next start.
4. **When it says Ready,** the deck switches Wi-Fi off to save battery, like every
   normal start. Then add your own PDFs and EPUBs (step 5).

**Keeping it current:** when the deck is online (Network → Wi-Fi, or Ethernet), tap
**Update** on the home screen. It gets the newest deck software and newer versions of
the collections you have, and removes the old ones once the new ones are in. A banner
shows progress, and you can keep using the deck.

**Making a new image:** the image is built on GitHub from this repository by the
workflow in `.github/workflows/build-image.yml`. It takes about 1–2 hours.
- On GitHub, open **Releases → Draft a new release**, type a new tag such as `v2`,
  and click **Publish release**. The image is attached to that release when the build
  finishes.
- Or open **Actions → Build deck image → Run workflow**, and the image is attached to
  that run for 7 days.

The image is 64-bit Raspberry Pi OS with desktop, and works on the Pi 3B, 3B+, Zero 2 W,
Pi 4 and Pi 5.

## 1. What you need

- **Pi 3:** a 256 GB microSD card (A2 rated, from a good brand). 128 GB works if you
  skip full Wikipedia.
- **Pi Zero W:** a 64–128 GB microSD card each.
- An HDMI cable (the Zero W needs a mini-HDMI adapter), plus a small wireless
  keyboard with a touchpad.
- **Power:** a USB power bank that can supply at least **2.4 A** for the Pi 3. Weak
  power banks cause random crashes and corrupted SD cards. The Zero W runs on almost
  any power bank.
- For the first setup, use an Ethernet cable on the Pi 3 if you can. Downloads are
  much faster than over Wi-Fi.

## 2. Install Raspberry Pi OS

Use **Raspberry Pi Imager** on your computer:

| | Pi 3 | Pi Zero W |
|---|---|---|
| OS | **Raspberry Pi OS (64-bit)**, with desktop | **Raspberry Pi OS Lite (32-bit)** |

In Imager, click **Edit Settings** before writing the card and set:

- hostname `library` (use `pocket1`, `pocket2`… for the Zeros)
- a username and password
- your home Wi-Fi
- **Services → enable SSH**

## 3. Copy this folder to the Pi and run the setup

Put the `cyberdeck` folder on a USB stick and copy it to the Pi. Or copy it from your
computer: `scp -r cyberdeck <your-username>@library.local:`. Then, on the Pi:

**Pi 3 (the cyberdeck: home screen on the TV or built-in screen):**
```bash
cd ~/cyberdeck/deck && sudo ./setup-deck.sh --kiosk --hotspot "Family Library" "choose-a-password"
```
If you leave out `--hotspot ...`, the hotspot is still created, called
**Family Library**, with a made-up password. The setup prints the password, and the
home screen shows it whenever the hotspot is on.

> **Important:** on the deck, Wi-Fi, the hotspot and Bluetooth all start **off** at
> every boot, to save battery. If you set up over Wi-Fi/SSH, that connection drops
> after the reboot until you switch Wi-Fi on from the home screen. **Ethernet always
> works**, so it's the easiest way to load files at home. If your keyboard or mouse
> is Bluetooth, add `--keep-bluetooth`.

**Pi Zero W (pocket library, no screen):**
```bash
cd ~/cyberdeck/deck && sudo ./setup-deck.sh --hotspot "Pocket Library 1" "choose-a-password"
```

The setup:
- installs Kiwix
- starts the library automatically at every boot
- rescans the library by itself whenever a `.zim` file is added or removed
- switches Bluetooth off at startup (both Pis)
- on the Pi 3 with `--kiosk`: opens the deck home screen full-screen at startup, and
  switches Wi-Fi and the hotspot off at startup
- on the Pi Zero W: runs the hotspot all the time, since it's the only way to reach it

Your collections go in **`/srv/library/zims`**.

## 4. Download Wikipedia and the survival collections

On the Pi 3 itself. Use Ethernet if you can, or switch Wi-Fi on from the home screen
first. (To type commands, open **Desktop** on the home screen, then the Terminal.)

```bash
cd ~/cyberdeck/deck
python3 get_zims.py list                          # recommended set with current sizes
python3 get_zims.py get starter -o /srv/library/zims
```

The **starter set** is:
- the post-disaster survival guides
- the Medical Library (field and emergency medicine books)
- Military Medicine manuals
- WikiMed (medical encyclopedia), if Kiwix currently lists it
- Simple English Wikipedia (easy reading for the kids)
- full English Wikipedia without pictures (the big one, roughly 50+ GB)

**Choose the rest on the deck: Collections.** Tap **Collections** at the top right of
the home screen (the deck needs internet):
- **On this deck** lists every collection with its size; **Remove** frees the space.
- **Add from Kiwix** browses Kiwix's whole catalog. Search for a word (canning, knots,
  first aid, radio) or tap a group: **Prepper**, Medicine, Wikipedia, Repair, Q&A, Books,
  Videos. Tick the ones you want; the bar at the bottom shows the total size against the
  free space. Tap **Download**. Progress shows at the top of the screen, and each
  collection appears in the library as soon as it finishes.

From a terminal, the prepper group can still be fetched in one go with
`sudo python3 /opt/cyberdeck/deck/get_zims.py get prepper -o /srv/library/zims`, and any
collection by its exact title, for example `get "title:Ready.gov"`.

Other options:
- Add more by name, for example
  `python3 get_zims.py get ifixit_en_all outdoors.stackexchange.com_en_all -o /srv/library/zims`.
- Find anything else with `python3 get_zims.py search gardening`.
- If a download stops, run the same command again and it continues where it left off.

Each finished file appears on the home page within a few seconds.

## 5. Turn your PDFs and EPUBs into the "Family Library"

1. Put your files in a folder. Sub-folders become shelves on the library page:
   ```
   my-books/
     Medical/        first-aid.pdf, field-surgery.epub
     Food & Water/   canning.pdf, water-purification.pdf
     Shelter/        ...
   ```
2. Build it. On the Pi 3 (the Zero W can't do this step; it's too limited):
   ```bash
   sudo apt install -y python3-venv poppler-utils
   python3 -m venv ~/zimenv && ~/zimenv/bin/pip install -r ~/cyberdeck/library-builder/requirements.txt
   ~/zimenv/bin/python ~/cyberdeck/library-builder/make_library_zim.py ~/my-books /srv/library/zims/family_library.zim
   ```
   It also works on Windows, Mac or Linux: install Python, run
   `pip install libzim pypdf`, run the same command, then copy the `.zim` file to the
   Pi. On a PC, poppler-utils is optional.
3. To add books later, put them in the folder and run the same command again. The
   new file replaces the old one.

What your family gets:
- Every PDF is split into short sections, using the PDF's own chapters when it has
  them. Each section's text is fully searchable, and a button opens the **original
  PDF at that page** so pictures and diagrams are there too.
- Every EPUB becomes chapters with its pictures.
- Scanned PDFs (pictures of pages, no text) still open, but search can't see inside
  them. The build lists those PDFs at the end. To fix one, run
  `ocrmypdf scanned.pdf fixed.pdf` (`sudo apt install ocrmypdf`) and rebuild.

Useful options:

| Option | Effect |
|---|---|
| `--title "Smith Family Library"` | Name shown on the home page |
| `--pages-per-section 4` | Shorter PDF sections |
| `--no-originals` | Leave the original PDFs out: much smaller, but no pictures |
| `--use-pdf-titles` | Use the title stored inside each PDF instead of the file name |

## 6. Everyday use (for the family)

**Turn it on:** plug in power. After about a minute the **home screen** appears:

| Tile | What it does |
|---|---|
| **Family Wiki** | The offline library: search everything, no internet needed |
| **Web browser** | Chromium, for when there *is* internet |
| **Files** | Open USB sticks and downloaded files |
| **Map** | Offline street map of the USA and Canada, with US address search (see 6b) |
| **Desktop** | The full Raspberry Pi desktop. The **Deck Home** icon there brings the home screen back |
| **Power** | Shut down or restart safely |

**Connections** (all start off to save battery):

The **Network** selector has four choices, and exactly one is always picked:

| Choice | What it does |
|---|---|
| **Off** | No Wi-Fi at all (saves the most battery) |
| **Wi-Fi** | Internet for the deck: joins a saved Wi-Fi network. To join a new one, use the Wi-Fi menu on the Desktop once |
| **Phone hotspot** | Phones connect to the deck and use the library |
| **Internet relay** | Phones connect to the deck **and** get internet through it. Needs the USB Wi-Fi adapter plugged in |

Beside it, **Bluetooth** (keyboards, speakers) and **VPN** are ordinary on/off switches.
VPN shows "Not set up" until you add one (see step 7).

**Using the library:**
- **Search:** type in the big box, for example `purify water`, `broken arm splint`
  or `snake bite`. Results come from every collection, with your own manuals mixed
  in with Wikipedia.
- **Go back:** the bar along the bottom of every library page on the deck's screen
  has **Back**, **Home** (the deck's home screen), text size **A−** / **A+** (bigger
  text makes links easier to hit with a finger; the size is remembered), and
  **Keyboard**. The 🏠 button at the top of a page returns to the library's front page.
- **PDFs** open in the deck's own reader: big **Back**, **Previous** / **Next**, a page
  slider, zoom and **Fit**, and pinch to zoom. Phones on the hotspot open PDFs as usual.
- **Typing without a keyboard:** tap any search box and the on-screen keyboard comes
  up. If it doesn't, tap **Keyboard** in the bottom bar. (It's Raspberry Pi's own
  keyboard, squeekboard; it also works in the Web browser.)
- **On a phone:** pick **Phone hotspot**. A QR code appears; it shows one code at a
  time so phones don't scan the wrong one:
  1. **1 · Join Wi-Fi:** scan it to join the deck's Wi-Fi without typing the password.
  2. **2 · Open wiki:** switch to the second code and scan it to open the library.

  To type the address instead, use **http://wiki.lan**, or **http://10.42.0.1** if
  that doesn't work (some Android phones skip the deck's names). On the 7" screen, tap
  **Show QR codes** to see the codes full size.

**Turn it off:** **Power → Shut down**, and wait for the green light to stop before
unplugging. Pulling the power while it's on can damage the SD card.

Print this section and keep it with the deck.

## 6b. Offline map

The **Map** tile (and an **Offline map** tile on the library page, for phones) opens a
street map of the **lower 48, Alaska and Canada** that works with no internet. Its
search box finds **US addresses, towns and places**, such as "1420 Oak St Pine Hollow",
"Burlington VT", "fire station" or "Clear Lake". Canada is map only.

- **Size:** about 20–25 GB for the map (street detail down to level 14, which shows every
  street and fits a Pi 3's memory), plus about 7–8 GB for US search.
- **Download:** during first-time setup, after the collections, or with **Update**.
  Update only re-downloads the map or search when the copy on the deck is over
  6 months old and a newer one exists.
- **Map data:** OpenStreetMap, via Protomaps' published builds. The deck downloads
  only the US and Canada part (`deck/map/get_maps.py`).
- **Search data:** Overture Maps (addresses, places, towns). GitHub builds it into one
  compact search file with the **Build map search** workflow, published as a
  `map-search-…` release.
  **Run that workflow once before decks can download search:** open
  **Actions → Build map search → Run workflow**. It takes about 1–3 hours. Re-run it
  about twice a year for newer addresses.
- **On the Pi:** drawing the map is slower on a Pi 3B or Zero 2 W than on a phone,
  especially when zooming quickly. Search is quick.
- **Directions:** the deck doesn't do routing. For offline turn-by-turn navigation,
  install **Organic Maps** (free) on phones and download your states and provinces
  while online.

## 7. Notes and fixes

- **Hotspot versus Wi-Fi:** the Pi's built-in Wi-Fi does one job at a time. When you
  switch on the hotspot, Wi-Fi turns off; the home screen tells you. With the **USB
  Wi-Fi adapter** plugged in, both work at once: the built-in radio runs the hotspot
  and the adapter joins the Wi-Fi network (that's **Internet relay**).
- **USB Wi-Fi adapter:** keep it in the deck's bag and plug it in only when you need
  the relay. It uses about 0.5–1 W while connected. To check it works on the Pi,
  plug it in and run `nmcli device`. A second Wi-Fi device (usually `wlan1`) should
  appear. If it doesn't, Raspberry Pi OS has no driver for that adapter. Adapters
  with MediaTek or Ralink chips usually work without extra setup. Many cheap Realtek
  ones don't.
- **Power use, roughly:** the Pi 3 idles around 1.5 W, the hotspot adds about
  0.2–0.4 W, the USB adapter 0.5–1 W, and a 7" screen 2–3 W. So the screen matters
  most, and leaving radios off still helps.
- **VPN:** the switch works with any VPN that NetworkManager knows about. For
  WireGuard, copy your `.conf` file to the Pi, then run
  `sudo nmcli connection import type wireguard file wg0.conf`. The VPN switch then
  shows it. It only connects when the deck has internet.
- **Look:** setup also gives the Pi desktop the home screen's cream-and-campfire
  wallpaper (`deck/theme/wallpaper.png`) and colors Chromium to match. Chromium's Home
  button and new tabs open the Family Wiki. The browser settings are in
  `deck/theme/chromium-policy.json`; change `BrowserThemeColor` to, for example,
  `#4c663b` for a green browser frame.
- **Change the hotspot name or password:** run setup again with
  `--hotspot "New name" "new-password"`.
- **Home screen doesn't appear:** open the Desktop and double-click **Deck Home**. If
  the switches say "Controls unavailable", run setup again.
- **Changed the home page** (`deck/home/index.html`)? Run setup again, or copy the
  file to `/srv/library/home/` and run `sudo systemctl restart kiwix-library`.
- **Checking a deck with no screen:** open **http://library.local** on any computer.
  While setup or an update is running, a box at the top of the library page shows
  the current step and download progress.
- **PDFs inside some collections** (for example the post-disaster guides) used to say
  "blocked by Chrome". The deck's web front (nginx, in front of Kiwix) now fixes that.
- **A collection doesn't show up:** run `sudo systemctl restart kiwix-library`, then
  `journalctl -u kiwix-library -n 30` to see why.
- **Wi-Fi country** is US unless you add `--wifi-country GB` (or your country's
  two-letter code) to the setup command.
- **What to put on a Pi Zero W:** keep it small. The survival guides, WikiMed and
  Simple English Wikipedia work well. Full Wikipedia fits on a 128 GB card, but
  searching it on the Zero's single slow core takes a long time. Copy the `.zim`
  files from the Pi 3 or your PC onto each Zero's `/srv/library/zims`.
- **Pictures in Wikipedia:** the "nopic" version keeps the deck to about 55 GB. The
  `wikipedia_en_all_maxi` version has every picture but needs a 256 GB+ drive.
  Download it later if you want.

## 8. Later: screen and battery

- **Screen:** the official 7" touchscreen connects by ribbon cable, so HDMI stays
  free for a TV. A 5" HDMI screen from Waveshare also works. The home screen and
  library are laid out to fit the 7" screen (800×480) as well as a TV.
- **Touch Display 2:** the ready-made image switches it on in landscape, with the
  ribbon cable on the left. If yours is mounted the other way up, open the card's
  **bootfs** drive on a computer and change `rotation=90` to `rotation=270` in
  `config.txt`. For the older 7" display, delete that `dtoverlay=vc4-kms-dsi-ili9881-7inch…`
  line; that display is detected automatically.
- **Battery:** a power bank is fine to start. A UPS HAT gives a cleaner build with a
  battery gauge and safe shutdown when the battery runs low.
- **Case:** a small hard case with a foam cut-out, or a 3D-printed shell.
