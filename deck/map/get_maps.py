#!/usr/bin/env python3
"""
get_maps.py - download the deck's offline street map and US search index.

    python3 get_maps.py get    [--dir /srv/library/maps] [--progress FILE]
    python3 get_maps.py update [--dir ...] [--force]

  * Street map (lower 48, Alaska, Canada): cut from Protomaps' newest worldwide
    OpenStreetMap build with the `pmtiles` tool, which downloads only the parts
    inside north-america.geojson (about 20-25 GB). Saved as north-america.pmtiles.
  * US search (addresses, towns, places): the newest "map-search-..." release of
    this project on GitHub, built by .github/workflows/build-map-search.yml
    (several parts, checked and joined). Saved as us-search.sqlite.

"update" only replaces something when a newer version exists AND the one on the
deck is over 6 months old (streets change slowly; the map is big), or --force.
Runs as root (installs the pmtiles tool). Standard library only.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("DECK_REPO", "brazos23/offline_fam_wiki")
GH_API = os.environ.get("DECK_GH_API", "https://api.github.com")   # override for testing
BUILDS = os.environ.get("DECK_MAP_BUILDS", "https://build.protomaps.com")
BUILDS_LIST = os.environ.get("DECK_MAP_BUILDS_LIST", "https://build-metadata.protomaps.dev/builds.json")
REGION = os.path.join(HERE, "north-america.geojson")
MAP_FILE = "north-america.pmtiles"
SEARCH_FILE = "us-search.sqlite"
MAX_AGE_DAYS = 180
# Street level 14 shows every street and keeps both the download (~20-25 GB) and
# the memory needed to plan it small enough for a Pi 3 / Zero 2 W (1 GB or less).
MAX_ZOOM = 14
UA = {"User-Agent": "offline-family-wiki-deck"}
PROGRESS = None


def report(**info):
    if not PROGRESS:
        return
    try:
        with open(PROGRESS + ".tmp", "w") as f:
            json.dump(info, f)
        os.replace(PROGRESS + ".tmp", PROGRESS)
        os.chmod(PROGRESS, 0o644)
    except OSError:
        pass


def get(url, timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)


def get_json(url):
    with get(url) as r:
        return json.load(r)


def free_gb(folder):
    return shutil.disk_usage(folder).free / 1e9


def installed(folder):
    try:
        with open(os.path.join(folder, "installed.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_installed(folder, info):
    with open(os.path.join(folder, "installed.json"), "w") as f:
        json.dump(info, f, indent=2)


def old_enough(stamp):
    try:
        d = datetime.date.fromisoformat(stamp)
    except (TypeError, ValueError):
        return True
    return (datetime.date.today() - d).days >= MAX_AGE_DAYS


# ------------------------------------------------------------------ map ----
def pmtiles_tool():
    """The `pmtiles` command (from github.com/protomaps/go-pmtiles); installed if missing."""
    found = shutil.which("pmtiles")
    if found:
        return found
    arch = {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x86_64", "amd64": "x86_64"}.get(platform.machine())
    if not arch:
        raise RuntimeError(f"no pmtiles tool for this processor ({platform.machine()})")
    rel = get_json("https://api.github.com/repos/protomaps/go-pmtiles/releases/latest")
    asset = next((a for a in rel["assets"] if re.search(rf"Linux_{arch}\.tar\.gz$", a["name"])), None)
    if not asset:
        raise RuntimeError("couldn't find the pmtiles tool download")
    print("installing", asset["name"])
    with get(asset["browser_download_url"], timeout=300) as r:
        data = r.read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        member = next(m for m in t.getmembers() if os.path.basename(m.name) == "pmtiles" and m.isfile())
        src = t.extractfile(member).read()
    dest = "/usr/local/bin/pmtiles"
    with open(dest, "wb") as f:
        f.write(src)
    os.chmod(dest, 0o755)
    return dest


def newest_build():
    """Name of the newest worldwide Protomaps build, e.g. 20261201.pmtiles."""
    try:
        builds = get_json(BUILDS_LIST)
        keys = sorted(b["key"] for b in builds if str(b.get("key", "")).endswith(".pmtiles"))
        if keys:
            return keys[-1]
    except Exception as e:  # fall back to trying recent dates
        print("(build list unavailable:", e, ")")
    day = datetime.date.today()
    for _ in range(45):
        name = day.strftime("%Y%m%d") + ".pmtiles"
        try:
            req = urllib.request.Request(f"{BUILDS}/{name}", headers=UA, method="HEAD")
            if urllib.request.urlopen(req, timeout=20).status == 200:
                return name
        except Exception:
            pass
        day -= datetime.timedelta(days=1)
    raise RuntimeError("couldn't find a recent Protomaps map build")


def mem_total_gb():
    try:
        with open("/proc/meminfo") as f:
            return int(f.readline().split()[1]) / 1e6
    except (OSError, ValueError, IndexError):
        return 0


class TempSwap:
    """A temporary 2 GB swap file while the map is planned, on Pis with little memory."""
    def __init__(self, folder):
        self.path = os.path.join(folder, ".map-swap")
        self.on = False

    def __enter__(self):
        if mem_total_gb() >= 2 or free_gb(os.path.dirname(self.path)) < 60:
            return self
        try:
            with open("/proc/swaps") as f:
                active = any(line.split()[0] == self.path for line in f.readlines()[1:] if line.strip())
        except OSError:
            active = False
        if active:   # left on by an earlier run that was cut off: just use it
            self.on = True
            print("(reusing the temporary swap file from an earlier run)")
            return self
        try:
            if os.path.exists(self.path):
                os.remove(self.path)
            subprocess.run(["fallocate", "-l", "2G", self.path], check=True)
            os.chmod(self.path, 0o600)
            subprocess.run(["mkswap", self.path], check=True, capture_output=True)
            subprocess.run(["swapon", self.path], check=True)
            self.on = True
            print("(using a temporary 2 GB swap file while the map is planned)")
        except (OSError, subprocess.CalledProcessError) as e:
            print("(couldn't add temporary swap:", e, ")")
        return self

    def __exit__(self, *exc):
        if self.on:
            subprocess.run(["swapoff", self.path])
        try:
            os.remove(self.path)
        except OSError:
            pass


def fetch_map(folder, force=False, only_if_old=False):
    info = installed(folder)
    dest = os.path.join(folder, MAP_FILE)
    have = os.path.exists(dest)
    if have and only_if_old and not force and not old_enough(info.get("map_date")):
        print("= map is recent enough:", info.get("map_build"))
        return False
    report(state="checking", name="street map")
    build = newest_build()
    if have and info.get("map_build") == build and not force:
        print("= map is the newest build:", build)
        return False
    if free_gb(folder) < 50:
        raise RuntimeError(f"the map needs about 45 GB free; only {free_gb(folder):.0f} GB is free")
    tool = pmtiles_tool()
    part = dest + ".part"
    print(f"> street map from {build} (lower 48, Alaska, Canada) - this takes hours")
    logpath = os.path.join(folder, ".map-extract.log")
    with TempSwap(folder), open(logpath, "wb") as logf:
        proc = subprocess.Popen([tool, "extract", f"{BUILDS}/{build}", part, f"--region={REGION}",
                                 f"--maxzoom={MAX_ZOOM}", "--download-threads=2"],
                                stdout=logf, stderr=subprocess.STDOUT)
        start = time.time()
        while proc.poll() is None:
            time.sleep(5)
            done = os.path.getsize(part) if os.path.exists(part) else 0
            report(state="downloading", file="Street map (USA + Canada)", done=done, total=0,
                   speed=round(done / max(time.time() - start, 1) / 1e6, 2))
    with open(logpath, errors="replace") as f:
        print(f.read()[-3000:])
    if proc.returncode != 0:
        why = "it ran out of memory" if proc.returncode in (-9, 137) else f"exit code {proc.returncode}"
        raise RuntimeError(f"map download stopped ({why}); it starts over at the next Update")
    os.replace(part, dest)
    os.chmod(dest, 0o644)
    info.update(map_build=build, map_date=datetime.date.today().isoformat())
    save_installed(folder, info)
    print(f"= map ready: {os.path.getsize(dest) / 1e9:.1f} GB")
    return True


# --------------------------------------------------------------- search ----
def newest_search_release():
    rels = get_json(f"{GH_API}/repos/{REPO}/releases?per_page=50")
    rels = [r for r in rels if r["tag_name"].startswith("map-search-") and not r.get("draft")]
    if not rels:
        return None
    return max(rels, key=lambda r: r["published_at"])


def download_part(url, dest, label, offset, total):
    have = os.path.getsize(dest) if os.path.exists(dest) else 0
    req = urllib.request.Request(url, headers=dict(UA, **({"Range": f"bytes={have}-"} if have else {})))
    with urllib.request.urlopen(req, timeout=120) as r:
        if have and r.status != 206:
            have = 0
        start, done, last = time.time(), have, 0
        with open(dest, "ab" if have else "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if time.time() - last > 2:
                    last = time.time()
                    report(state="downloading", file=label, done=offset + done, total=total,
                           speed=round((done - have) / max(last - start, 1) / 1e6, 2))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_search(folder, force=False, only_if_old=False):
    info = installed(folder)
    dest = os.path.join(folder, SEARCH_FILE)
    have = os.path.exists(dest)
    if have and only_if_old and not force and not old_enough(info.get("search_date")):
        print("= search is recent enough:", info.get("search_tag"))
        return False
    report(state="checking", name="map search")
    rel = newest_search_release()
    if not rel:
        print("! no map search release yet (build it with the 'Build map search' workflow)")
        return False
    if have and info.get("search_tag") == rel["tag_name"] and not force:
        print("= search is the newest:", rel["tag_name"])
        return False
    assets = {a["name"]: a["browser_download_url"] for a in rel["assets"]}
    man = get_json(assets["us-search-manifest.json"])
    total = man["size"]
    if free_gb(folder) < total * 2.1 / 1e9:
        raise RuntimeError(f"map search needs about {total * 2 / 1e9:.0f} GB free while downloading")
    print(f"> map search {rel['tag_name']} ({total / 1e9:.1f} GB, {len(man['parts'])} parts)")
    work = os.path.join(folder, ".search-download")
    os.makedirs(work, exist_ok=True)
    offset = 0
    for p in man["parts"]:
        path = os.path.join(work, p["name"])
        if not (os.path.exists(path) and os.path.getsize(path) == p["size"] and sha256(path) == p["sha256"]):
            download_part(assets[p["name"]], path, "Map search (USA)", offset, total)
            if sha256(path) != p["sha256"]:
                os.remove(path)
                raise RuntimeError(f"{p['name']} was damaged in download; it will be fetched again")
        offset += p["size"]
    report(state="checking", name="joining map search")
    joined = dest + ".part"
    with open(joined, "wb") as out:
        for p in man["parts"]:
            with open(os.path.join(work, p["name"]), "rb") as f:
                shutil.copyfileobj(f, out, 1 << 22)
            os.remove(os.path.join(work, p["name"]))
    if sha256(joined) != man["sha256"]:
        os.remove(joined)
        raise RuntimeError("map search file check failed; it will be downloaded again")
    os.replace(joined, dest)
    os.chmod(dest, 0o644)
    shutil.rmtree(work, ignore_errors=True)
    info.update(search_tag=rel["tag_name"], search_date=datetime.date.today().isoformat())
    save_installed(folder, info)
    print(f"= map search ready: {total / 1e9:.1f} GB")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["get", "update"])
    ap.add_argument("--dir", default="/srv/library/maps")
    ap.add_argument("--progress")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    global PROGRESS
    PROGRESS = args.progress
    os.makedirs(args.dir, exist_ok=True)
    os.chmod(args.dir, 0o755)
    failed = []
    only_if_old = args.cmd == "update"
    # Search first: it's smaller and useful sooner.
    for name, fn in (("map search", fetch_search), ("street map", fetch_map)):
        try:
            fn(args.dir, force=args.force, only_if_old=only_if_old)
        except Exception as e:
            print(f"! {name}: {e}")
            failed.append(name)
    report(state="done", failed=failed)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
