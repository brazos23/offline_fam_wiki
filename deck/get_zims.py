#!/usr/bin/env python3
"""
get_zims.py - find and download Kiwix ZIM files (Wikipedia, survival guides...)
from the official Kiwix catalog, always picking the newest version.

Run it on any computer with Python 3 (a PC with a fast connection is best;
the Pi 3 works too, just slower). No extra packages needed.

    python3 get_zims.py list                     # the recommended set, with sizes
    python3 get_zims.py search survival          # search the whole Kiwix catalog
    python3 get_zims.py get zimgit-post-disaster_en mdwiki_en_all_maxi -o /media/usb/zims
    python3 get_zims.py get starter -o ./zims    # everything marked "starter" below

Downloads resume where they stopped if interrupted - just run the same command again.
"""

import argparse
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

CATALOG = os.environ.get("KIWIX_CATALOG", "https://library.kiwix.org")
ATOM = "{http://www.w3.org/2005/Atom}"

# name, short description, in starter set?
RECOMMENDED = [
    ("zimgit-post-disaster_en",       "Survival: post-disaster guides (water, shelter, first aid, food)", True),
    ("mdwiki_en_all_maxi",            "Medical encyclopedia (WikiMed) with pictures",                      True),
    ("wikipedia_en_simple_all_maxi",  "Simple English Wikipedia - easy reading, great for kids",           True),
    ("wikipedia_en_all_nopic",        "Full English Wikipedia, no pictures (best fit for a Pi)",           True),
    ("wikivoyage_en_all_maxi",        "Wikivoyage travel guides and maps",                                  False),
    ("wiktionary_en_all_nopic",       "Dictionary",                                                         False),
    ("ifixit_en_all",                 "iFixit repair guides",                                               False),
    ("appropedia_en_all_maxi",        "Appropedia: sustainability, water, energy, DIY",                     False),
    ("diy.stackexchange.com_en_all",  "Home improvement Q&A",                                               False),
    ("gardening.stackexchange.com_en_all", "Gardening and landscaping Q&A",                                 False),
    ("outdoors.stackexchange.com_en_all",  "The Great Outdoors Q&A (camping, hiking, survival)",            False),
    ("cooking.stackexchange.com_en_all",   "Cooking Q&A (food storage, preserving)",                        False),
    ("ham.stackexchange.com_en_all",       "Amateur radio Q&A",                                             False),
    ("wikipedia_en_all_maxi",         "Full English Wikipedia WITH pictures (needs a 256 GB+ drive)",      False),
]


def fetch_entries(**params):
    url = CATALOG + "/catalog/v2/entries?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as r:
        root = ET.fromstring(r.read())
    out = []
    for e in root.iter(ATOM + "entry"):
        item = {"name": (e.findtext(ATOM + "name") or "").strip(),
                "title": (e.findtext(ATOM + "title") or "").strip(),
                "summary": (e.findtext(ATOM + "summary") or "").strip(),
                "updated": (e.findtext(ATOM + "updated") or "")[:10],
                "url": None, "size": 0}
        for l in e.iter(ATOM + "link"):
            if "acquisition" in (l.get("rel") or "") and l.get("href"):
                href = urllib.parse.urljoin(CATALOG + "/", l.get("href"))
                item["url"] = href[:-6] if href.endswith(".meta4") else href
                item["size"] = int(l.get("length") or 0)
        out.append(item)
    return out


def newest(name):
    entries = [e for e in fetch_entries(name=name, count=-1) if e["name"] == name and e["url"]]
    return max(entries, key=lambda e: e["updated"]) if entries else None


def gb(n):
    return f"{n / 1e9:6.1f} GB" if n else "   ?    "


def cmd_list(_):
    total = 0
    print("Recommended collections (* = starter set):\n")
    for name, desc, starter in RECOMMENDED:
        try:
            e = newest(name)
        except Exception as ex:
            sys.exit(f"Can't reach the Kiwix catalog ({ex}). Are you online?")
        if not e:
            print(f"  {'':9} {'':3}{name}\n            (not in the catalog right now - try: search {name.split('_')[0]})")
            continue
        if starter:
            total += e["size"]
        print(f"  {gb(e['size'])} {'*' if starter else ' '}  {name}   [{e['updated']}]\n            {desc}")
    print(f"\nStarter set total: about {total / 1e9:.0f} GB")


def cmd_search(args):
    q = " ".join(args.words)
    entries = [e for e in fetch_entries(q=q, lang="eng", count=60) if e["url"]]
    if not entries:
        print("Nothing found.")
    for e in entries:
        print(f"  {gb(e['size'])}  {e['name']}\n            {e['title']} - {e['summary'][:90]}")


def download(url, dest):
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:
            have = 0  # server ignored the resume request; start over
        total = have + int(r.headers.get("Content-Length") or 0)
        mode = "ab" if have else "wb"
        start, done, last = time.time(), have, 0
        with open(part, mode) as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if time.time() - last > 1:
                    last = time.time()
                    speed = (done - have) / max(last - start, 1e-6) / 1e6
                    pct = f"{done / total * 100:5.1f}%" if total else ""
                    print(f"\r    {done / 1e9:7.2f} / {total / 1e9:.2f} GB {pct}  {speed:5.1f} MB/s ",
                          end="", flush=True)
    os.replace(part, dest)
    print()


def cmd_get(args):
    names = []
    for n in args.names:
        if n == "starter":
            names += [r[0] for r in RECOMMENDED if r[2]]
        else:
            names.append(n)
    os.makedirs(args.output, exist_ok=True)
    for name in names:
        e = newest(name)
        if not e:
            print(f"! {name}: not found in the catalog (check the spelling with: search ...)")
            continue
        fname = urllib.parse.unquote(e["url"].rsplit("/", 1)[-1])
        dest = os.path.join(args.output, fname)
        if os.path.exists(dest):
            print(f"= {fname} already downloaded")
            continue
        old = [f for f in os.listdir(args.output) if f.startswith(name + "_") and f.endswith(".zim")]
        print(f"> {fname} ({gb(e['size']).strip()})")
        try:
            download(e["url"], dest)
        except KeyboardInterrupt:
            sys.exit("\nPaused. Run the same command again to continue.")
        for f in old:
            print(f"  (older version still in the folder: {f} - delete it once the new one works)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    s = sub.add_parser("search"); s.add_argument("words", nargs="+"); s.set_defaults(fn=cmd_search)
    g = sub.add_parser("get"); g.add_argument("names", nargs="+")
    g.add_argument("-o", "--output", default="zims"); g.set_defaults(fn=cmd_get)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
