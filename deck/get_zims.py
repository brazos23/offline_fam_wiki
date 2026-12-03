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
    python3 get_zims.py get prepper -o ./zims    # the prepper group (PREPPER below), by title
    python3 get_zims.py get "title:Ready.gov" -o ./zims   # any collection by its exact title
    python3 get_zims.py update -o /srv/library/zims   # newer versions of what you have

Downloads resume where they stopped if interrupted - just run the same command again.
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

CATALOG = os.environ.get("KIWIX_CATALOG", "https://library.kiwix.org")
# Some download mirrors refuse Python's default identification ("Python-urllib").
UA = {"User-Agent": "offline-family-wiki-deck/1.0 (+https://github.com/brazos23/offline_fam_wiki)"}
ATOM = "{http://www.w3.org/2005/Atom}"

# name, short description, in starter set?
RECOMMENDED = [
    ("zimgit-post-disaster_en",       "Survival: post-disaster guides (water, shelter, first aid, food)", True),
    ("zimgit-medicine_en",            "Medical Library: field and emergency medicine books",               True),
    ("irp.fas.org_en_military-medicine", "Military Medicine: doctrinal and instructional manuals",         True),
    ("mdwiki_en_all_maxi",            "Medical encyclopedia (WikiMed) with pictures, if listed",           True),
    ("wikipedia_en-simple_all_maxi",  "Simple English Wikipedia - easy reading, great for kids",           True),
    ("wikipedia_en_all_nopic",        "Full English Wikipedia, no pictures (best fit for a Pi)",           True),
    ("medcoe.army.mil_en_borden",     "Borden Institute: textbooks of military medicine (6 GB)",            False),
    ("libretexts.org_en_med",         "Medicine LibreTexts: medicine courses and textbooks",                False),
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


# The "prepper" group: collections picked by their title as Kiwix lists it
# (the catalog name is looked up, so renamed collections are still found).
PREPPER = [
    "USDA Guide to Home Canning", "The Guide to Online Anonymity", "A Library of Knots",
    "S2 Underground", "Ready.gov", "iFixit in English", "Medical Library", "Food for Preppers",
    "Incognito Cat", "Restarters", "Water Treatment Library", "The OpSec Bible",
    "Urban Prepper", "Rabbit waves",
]

# Other names Kiwix has used for some recommended collections; tried in order
# when the main name isn't in the catalog.
ALTERNATES = {
    "wikipedia_en-simple_all_maxi": ["wikipedia_en-simple_all_nopic", "wikipedia_en_simple_all_maxi",
                                     "wikipedia_simple_all_maxi"],
    "mdwiki_en_all_maxi": ["mdwiki_en_all_nopic", "wikipedia_en_medicine_maxi", "wikipedia_en_medicine_nopic"],
}


def parse_entries(root):
    out = []
    for e in root.iter(ATOM + "entry"):
        flavour = (e.findtext(ATOM + "flavour") or "").strip()
        base = (e.findtext(ATOM + "name") or "").strip()
        item = {"name": base + ("_" + flavour if flavour else ""),   # e.g. wikipedia_en_all + nopic
                "title": (e.findtext(ATOM + "title") or "").strip(),
                "summary": (e.findtext(ATOM + "summary") or "").strip(),
                "updated": (e.findtext(ATOM + "updated") or "")[:10],
                "lang": (e.findtext(ATOM + "language") or "").strip(),
                "category": (e.findtext(ATOM + "category") or "").strip(),
                "tags": [t for t in (e.findtext(ATOM + "tags") or "").split(";") if t and not t.startswith("_")],
                "flavour": flavour, "icon": None, "url": None, "size": 0}
        for l in e.iter(ATOM + "link"):
            rel, href = l.get("rel") or "", l.get("href")
            if not href:
                continue
            if "acquisition" in rel:
                href = urllib.parse.urljoin(CATALOG + "/", href)
                item["url"] = href[:-6] if href.endswith(".meta4") else href
                item["size"] = int(l.get("length") or 0)
            elif "thumbnail" in rel:
                item["icon"] = urllib.parse.urljoin(CATALOG + "/", href)
        out.append(item)
    return out


def fetch_entries(**params):
    url = CATALOG + "/catalog/v2/entries?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        root = ET.fromstring(r.read())
    return parse_entries(root)


def catalog_page(q="", tag="", category="", lang="eng", start=0, count=40):
    """One page of Kiwix's catalog for the deck's Collections screen: (entries, total)."""
    params = {"count": count, "start": start}
    for k, v in (("q", q), ("tag", tag), ("category", category), ("lang", lang)):
        if v:
            params[k] = v
    url = CATALOG + "/catalog/v2/entries?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        root = ET.fromstring(r.read())
    total = root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
    entries = [e for e in parse_entries(root) if e["url"]]
    return entries, int(total) if total and total.isdigit() else len(entries)


def newest(name):
    """Newest catalog entry for a collection like "wikipedia_en_all_nopic".

    Kiwix's catalog lists most collections as a base name plus a variant
    ("flavour"): name "wikipedia_en_all", flavour "nopic". Some have no variant.
    """
    candidates = [name]
    if "_" in name:
        candidates.append(name.rsplit("_", 1)[0])       # base name, variant in "flavour"
    for query in candidates:
        entries = [e for e in fetch_entries(name=query, count=-1) if e["name"] == name and e["url"]]
        if entries:
            return max(entries, key=lambda e: e["updated"])
    # Last resort: a text search, keeping only an exact name match.
    words = name.replace("_", " ").replace("-", " ")
    entries = [e for e in fetch_entries(q=words, count=200) if e["name"] == name and e["url"]]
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


PROGRESS = None  # path of a JSON file the deck's home screen reads, if given


def report(**info):
    if not PROGRESS:
        return
    tmp = PROGRESS + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(info, f)
        os.replace(tmp, PROGRESS)
    except OSError:
        pass


def mirrors(url):
    """Download addresses for a file: the main one, then the mirrors in its .meta4 list."""
    urls = [url]
    try:
        with urllib.request.urlopen(urllib.request.Request(url + ".meta4", headers=UA), timeout=30) as r:
            xml = r.read().decode(errors="replace")
        for m in re.findall(r"<url[^>]*>([^<]+)</url>", xml):
            m = m.strip()
            if m.startswith("http") and m not in urls:
                urls.append(m)
    except Exception:
        pass
    return urls


def download_any(url, dest, label=None):
    """Download from the first address that works; resumes where a previous try stopped."""
    last = None
    for u in mirrors(url):
        try:
            return download(u, dest, label)
        except urllib.error.HTTPError as e:
            last = e
            print(f"\n  ({urllib.parse.urlparse(u).netloc} said {e.code}; trying another mirror)")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            print(f"\n  ({urllib.parse.urlparse(u).netloc}: {e}; trying another mirror)")
    raise last or RuntimeError("no download address worked")


def download(url, dest, label=None):
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = urllib.request.Request(url, headers=dict(UA, **({"Range": f"bytes={have}-"} if have else {})))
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
                    report(state="downloading", file=label or os.path.basename(dest), done=done, total=total,
                           speed=round(speed, 2))
    os.replace(part, dest)
    print()


NAME_RE = re.compile(r"^(.+)_(\d{4}-\d{2})\.zim$")


def installed(folder):
    """{collection name: [file names]} for the ZIMs already in a folder."""
    out = {}
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        m = NAME_RE.match(f)
        if m:
            out.setdefault(m.group(1), []).append(f)
    return out


def fetch(names, folder, replace_old=False):
    """Download the newest version of each collection. Returns (got, skipped, failed)."""
    os.makedirs(folder, exist_ok=True)
    got, skipped, failed = [], [], []
    for i, name in enumerate(names, 1):
        report(state="checking", name=name, index=i, count=len(names))
        try:
            if name.startswith("title:"):
                title = name[6:]
                e = by_title(title)
                if e:
                    print(f"  ({title} is {e['name']})")
                    name = e["name"]
                else:
                    name = title
            else:
                e = newest(name)
            for alt in ALTERNATES.get(name, []):
                if e:
                    break
                e = newest(alt)
                if e:
                    print(f"  ({name} is listed as {alt} in the catalog)")
                    name = alt
        except Exception as ex:
            print(f"! {name}: catalog unreachable ({ex})")
            failed.append(name)
            continue
        if not e:
            print(f"! {name}: not found in the catalog (check the spelling with: search ...)")
            skipped.append(name)
            continue
        fname = urllib.parse.unquote(e["url"].rsplit("/", 1)[-1])
        dest = os.path.join(folder, fname)
        old = [f for f in installed(folder).get(name, []) if f != fname]
        if os.path.exists(dest):
            print(f"= {fname} is the newest version")
        else:
            part = dest + ".part"
            need = e["size"] - (os.path.getsize(part) if os.path.exists(part) else 0)
            free = shutil.disk_usage(folder).free
            if e["size"] and need + 1e9 > free:
                print(f"! {fname} needs {need / 1e9:.1f} GB but only {free / 1e9:.1f} GB is free - skipped")
                skipped.append(name)
                continue
            print(f"> {fname} ({gb(e['size']).strip()})")
            report(state="downloading", file=fname, done=0, total=e["size"], index=i, count=len(names))
            try:
                download_any(e["url"], dest, label=fname)
            except KeyboardInterrupt:
                sys.exit("\nPaused. Run the same command again to continue.")
            except Exception as ex:
                print(f"\n! {fname}: download stopped ({ex}). Run again to continue where it left off.")
                failed.append(name)
                continue
            got.append(fname)
        for f in old:
            if replace_old:
                os.remove(os.path.join(folder, f))
                print(f"  removed older version {f}")
            else:
                print(f"  (older version still in the folder: {f} - delete it once the new one works)")
    report(state="done", got=got, skipped=skipped, failed=failed)
    return got, skipped, failed


def expand(names):
    out = []
    for n in names:
        if n == "starter":
            out += [r[0] for r in RECOMMENDED if r[2]]
        elif n == "prepper":
            out += ["title:" + t for t in PREPPER]
        else:
            out.append(n)
    # Small things first; full Wikipedia (hours) last.
    seen, uniq = set(), []
    for n in out:
        if n not in seen:
            seen.add(n); uniq.append(n)
    return sorted(uniq, key=lambda n: n.startswith("wikipedia_en_all"))


def by_title(title):
    """Catalog entry whose title matches (English preferred), newest version."""
    entries = [e for e in fetch_entries(q=title, count=100) if e["url"]]
    want = title.strip().lower()
    for test in (lambda t: t == want, lambda t: t.startswith(want), lambda t: want in t):
        hits = [e for e in entries if test(e["title"].lower())]
        if hits:
            eng = [e for e in hits if "eng" in e["lang"].split(",")] or hits
            best_name = max(eng, key=lambda e: e["updated"])["name"]
            same = [e for e in hits if e["name"] == best_name]
            return max(same, key=lambda e: e["updated"])
    return None


def cmd_get(args):
    _, _, failed = fetch(expand(args.names), args.output, replace_old=args.replace_old)
    sys.exit(1 if failed else 0)


def cmd_update(args):
    """Get newer versions of the collections already in the folder (and remove the old ones)."""
    names = [n for n in installed(args.output) if not n.startswith("family_library")]
    if not names:
        print("No downloaded collections in", args.output)
        report(state="done", got=[], skipped=[], failed=[])
        return
    _, _, failed = fetch(names, args.output, replace_old=True)
    sys.exit(1 if failed else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    s = sub.add_parser("search"); s.add_argument("words", nargs="+"); s.set_defaults(fn=cmd_search)
    ap.add_argument("--progress", help="write download progress as JSON to this file")
    g = sub.add_parser("get"); g.add_argument("names", nargs="+")
    g.add_argument("-o", "--output", default="zims")
    g.add_argument("--replace-old", action="store_true", help="delete older versions after downloading")
    g.set_defaults(fn=cmd_get)
    u = sub.add_parser("update", help="get newer versions of the collections already downloaded")
    u.add_argument("-o", "--output", default="zims"); u.set_defaults(fn=cmd_update)
    args = ap.parse_args()
    global PROGRESS
    PROGRESS = args.progress
    args.fn(args)


if __name__ == "__main__":
    main()
