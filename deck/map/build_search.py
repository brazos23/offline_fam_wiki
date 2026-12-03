#!/usr/bin/env python3
"""
build_search.py - build the deck's offline US search index (addresses, towns,
places) from Overture Maps data, as one SQLite file.

Runs on GitHub (the "Build map search" workflow), not on the Pi: it reads tens
of GB of Overture data. Needs: pip install pyarrow fsspec aiohttp

    python3 build_search.py OUT.sqlite [--release 2026-11-18.0] [--bbox W,S,E,N] [--https]

Layout (kept small: each street is stored once, each address is just a number
and a point):
    street(id, name, city, state, zip)        + street_fts (normalized words)
    addr(street_id, num, x, y)                 x/y = lon/lat * 1e5 as integers
    place(id, name, kind, detail, x, y, rank)  + place_fts   (towns + places)
"""
import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
import urllib.request

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pafs

BUCKET = "overturemaps-us-west-2"
HTTPS = f"https://{BUCKET}.s3.us-west-2.amazonaws.com"

# Lower 48 and Alaska (the map covers these plus Canada; search is US only).
US_BOXES = [(-125.0, 24.3, -66.8, 49.6), (-179.3, 51.0, -129.9, 71.6)]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from searchnorm import normalize, STATE_ABBR  # noqa: E402


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def latest_release():
    xml = urllib.request.urlopen(f"{HTTPS}/?list-type=2&prefix=release/&delimiter=/").read().decode()
    rel = sorted(re.findall(r"<Prefix>release/([^<]+)/</Prefix>", xml))
    return rel[-1]


def list_files(release, theme, typ):
    keys, token = [], None
    while True:
        url = f"{HTTPS}/?list-type=2&prefix=release/{release}/theme={theme}/type={typ}/"
        if token:
            url += "&continuation-token=" + urllib.parse.quote(token)
        xml = urllib.request.urlopen(url).read().decode()
        keys += re.findall(r"<Key>([^<]+\.parquet)</Key>", xml)
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", xml)
        if not m:
            return keys
        token = m.group(1)


def dataset(release, theme, typ, use_https):
    keys = list_files(release, theme, typ)
    if use_https:
        import fsspec
        from pyarrow.fs import PyFileSystem, FSSpecHandler
        fs = PyFileSystem(FSSpecHandler(fsspec.filesystem("https", client_kwargs={"trust_env": True})))
        paths = [f"{HTTPS}/{k}" for k in keys]
    else:
        fs = pafs.S3FileSystem(anonymous=True, region="us-west-2")
        paths = [f"{BUCKET}/{k}" for k in keys]
    return ds.dataset(paths, format="parquet", filesystem=fs)


def bbox_filter(boxes):
    f = None
    for w, s, e, n in boxes:
        part = ((ds.field("bbox", "xmin") >= w) & (ds.field("bbox", "xmax") <= e) &
                (ds.field("bbox", "ymin") >= s) & (ds.field("bbox", "ymax") <= n))
        f = part if f is None else (f | part)
    return f


def center(batch):
    b = batch.column("bbox")
    x = pc.divide(pc.add(pc.struct_field(b, "xmin"), pc.struct_field(b, "xmax")), 2.0)
    y = pc.divide(pc.add(pc.struct_field(b, "ymin"), pc.struct_field(b, "ymax")), 2.0)
    return x.to_pylist(), y.to_pylist()


def title(s):
    """Tidy names that arrive in capitals ("ROCK POINT Road" -> "Rock Point Road")."""
    if not s:
        return s
    letters = [c for c in s if c.isalpha()]
    caps = sum(c.isupper() for c in letters)
    return s.title() if letters and caps > len(letters) / 2 else s


def setup_db(path):
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    db.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-1000000;
        PRAGMA page_size=8192; PRAGMA temp_store=FILE;
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE street(id INTEGER PRIMARY KEY, name TEXT, city TEXT, state TEXT, zip TEXT);
        CREATE TABLE addr(street_id INTEGER, num TEXT, x INTEGER, y INTEGER);
        CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, detail TEXT, x INTEGER, y INTEGER, rank INTEGER);
    """)
    return db


def build_addresses(db, release, boxes, https):
    log("addresses: scanning Overture")
    d = dataset(release, "addresses", "address", https)
    flt = bbox_filter(boxes) & (ds.field("country") == "US")
    cols = ["street", "number", "postcode", "postal_city", "address_levels", "bbox"]
    streets, rows, n = {}, [], 0
    for batch in d.to_batches(columns=cols, filter=flt, batch_size=200_000):
        xs, ys = center(batch)
        st = batch.column("street").to_pylist()
        nums = batch.column("number").to_pylist()
        zips = batch.column("postcode").to_pylist()
        pcity = batch.column("postal_city").to_pylist()
        levels = batch.column("address_levels").to_pylist()
        for i in range(len(st)):
            street, num = st[i], nums[i]
            if not street or not num:
                continue
            lv = levels[i] or []
            state = (lv[0]["value"] if lv else "") or ""
            city = pcity[i] or (lv[1]["value"] if len(lv) > 1 else "") or ""
            zipc = (zips[i] or "")[:5]
            key = (normalize(street), city.lower(), state.upper(), zipc)
            sid = streets.get(key)
            if sid is None:
                sid = len(streets) + 1
                streets[key] = sid
                db.execute("INSERT INTO street VALUES (?,?,?,?,?)", (sid, title(street), title(city), state.upper(), zipc))
            rows.append((sid, num.strip(), round(xs[i] * 1e5), round(ys[i] * 1e5)))
        if len(rows) >= 500_000:
            db.executemany("INSERT INTO addr VALUES (?,?,?,?)", rows)
            n += len(rows); rows = []
            log(f"  {n:,} addresses, {len(streets):,} streets")
    db.executemany("INSERT INTO addr VALUES (?,?,?,?)", rows)
    n += len(rows)
    log(f"addresses: {n:,} on {len(streets):,} streets; indexing")
    db.execute("CREATE INDEX addr_street ON addr(street_id, num)")
    db.execute("CREATE VIRTUAL TABLE street_fts USING fts5(words, content='', "
                "tokenize='unicode61 remove_diacritics 2', prefix='2 3', detail=none)")
    for key, sid in streets.items():
        name, city, state, zipc = key
        db.execute("INSERT INTO street_fts(rowid, words) VALUES (?,?)",
                   (sid, " ".join(filter(None, [name, normalize(city), state.lower(), zipc]))))
    db.commit()
    return n


TOWN_TYPES = {"locality": 3, "localadmin": 2, "borough": 2, "county": 1, "neighborhood": 1}


def build_towns(db, release, boxes, https):
    log("towns: scanning Overture divisions")
    d = dataset(release, "divisions", "division", https)
    flt = bbox_filter(boxes) & (ds.field("country") == "US") & ds.field("subtype").isin(list(TOWN_TYPES))
    n = 0
    for batch in d.to_batches(columns=["names", "subtype", "region", "population", "bbox"], filter=flt):
        xs, ys = center(batch)
        names = batch.column("names").to_pylist()
        sub = batch.column("subtype").to_pylist()
        reg = batch.column("region").to_pylist()
        pop = batch.column("population").to_pylist()
        for i in range(len(sub)):
            name = (names[i] or {}).get("primary")
            if not name:
                continue
            state = (reg[i] or "").replace("US-", "")
            kind = {"county": "County", "neighborhood": "Neighborhood"}.get(sub[i], "Town")
            detail = f"{kind} · {STATE_ABBR.get(state, state)}"
            rank = TOWN_TYPES[sub[i]] * 10 + (int(math.log10(pop[i])) if pop[i] else 0)
            db.execute("INSERT INTO place(name,kind,detail,x,y,rank) VALUES (?,?,?,?,?,?)",
                       (name, "town", detail, round(xs[i] * 1e5), round(ys[i] * 1e5), rank))
            n += 1
    log(f"towns: {n:,}")
    return n


def build_places(db, release, boxes, https):
    log("places: scanning Overture")
    d = dataset(release, "places", "place", https)
    flt = bbox_filter(boxes) & (ds.field("confidence") >= 0.6)
    n = 0
    cols = ["names", "basic_category", "addresses", "operating_status", "bbox"]
    for batch in d.to_batches(columns=cols, filter=flt, batch_size=200_000):
        xs, ys = center(batch)
        names = batch.column("names").to_pylist()
        cat = batch.column("basic_category").to_pylist()
        adds = batch.column("addresses").to_pylist()
        status = batch.column("operating_status").to_pylist()
        rows = []
        for i in range(len(names)):
            name = (names[i] or {}).get("primary")
            a = (adds[i] or [None])[0] or {}
            if not name or (a.get("country") or "US") != "US" or status[i] == "permanently_closed":
                continue
            kind = (cat[i] or "place").replace("_", " ")
            where = ", ".join(filter(None, [a.get("freeform"), title(a.get("locality") or ""),
                                            (a.get("region") or "").replace("US-", "")]))
            rows.append((name, kind, f"{kind.capitalize()}" + (f" · {where}" if where else ""),
                         round(xs[i] * 1e5), round(ys[i] * 1e5), 0))
        db.executemany("INSERT INTO place(name,kind,detail,x,y,rank) VALUES (?,?,?,?,?,?)", rows)
        n += len(rows)
        if n and n % 1_000_000 < len(rows):
            log(f"  {n:,} places")
    log(f"places: {n:,}")
    return n


def index_places(db):
    log("places: building search index")
    db.execute("CREATE VIRTUAL TABLE place_fts USING fts5(words, content='', "
               "tokenize='unicode61 remove_diacritics 2', prefix='2 3', detail=none)")
    cur = db.execute("SELECT id, name, detail FROM place")
    while True:
        rows = cur.fetchmany(200_000)
        if not rows:
            break
        db.executemany("INSERT INTO place_fts(rowid, words) VALUES (?,?)",
                       [(r[0], normalize(r[1] + " " + r[2])) for r in rows])
    db.commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--release", default=None, help="Overture release (default: newest)")
    ap.add_argument("--bbox", help="W,S,E,N - build a small test index for one area")
    ap.add_argument("--https", action="store_true", help="read over HTTPS (slower; works behind proxies)")
    args = ap.parse_args()

    release = args.release or latest_release()
    boxes = [tuple(map(float, args.bbox.split(",")))] if args.bbox else US_BOXES
    log("Overture release", release, "boxes", boxes)
    db = setup_db(args.out)
    na = build_addresses(db, release, boxes, args.https)
    nt = build_towns(db, release, boxes, args.https)
    np_ = build_places(db, release, boxes, args.https)
    index_places(db)
    meta = {"overture_release": release, "built": time.strftime("%Y-%m-%d"), "addresses": na,
            "towns": nt, "places": np_, "format": 1}
    db.executemany("INSERT INTO meta VALUES (?,?)", [(k, json.dumps(v)) for k, v in meta.items()])
    db.commit()
    log("optimizing")
    db.execute("INSERT INTO street_fts(street_fts) VALUES ('optimize')")
    db.execute("INSERT INTO place_fts(place_fts) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")
    db.close()
    log(f"done: {args.out} {os.path.getsize(args.out) / 1e9:.2f} GB", json.dumps(meta))


if __name__ == "__main__":
    import urllib.parse  # noqa: F401  (used in list_files)
    main()
