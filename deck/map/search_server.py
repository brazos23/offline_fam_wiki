#!/usr/bin/env python3
"""
search_server.py - the offline map's search box: US addresses, towns and places.

Reads the search index made by build_search.py (us-search.sqlite) and answers
    GET /search?q=1420 oak st pine hollow      -> JSON list of results
    GET /status                                -> {"search": true/false, ...}
on 127.0.0.1:8092; nginx passes /map/api/ here, so phones on the hotspot can
search too. Read-only, standard library only.
"""
import json
import math
import os
import re
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from searchnorm import normalize  # noqa: E402

DB_PATH = os.environ.get("DECK_SEARCH_DB", "/srv/library/maps/us-search.sqlite")
PORT = int(os.environ.get("DECK_SEARCH_PORT", "8092"))
_local = threading.local()
STREET_TYPES = {"st", "ave", "rd", "dr", "ln", "blvd", "ct", "pl", "hwy", "pkwy", "cir", "ter", "trl",
                "way", "sq", "expy", "fwy", "tpke", "rte", "pike", "row", "aly", "loop"}


def db():
    """One read-only connection per thread; reopened if the file was replaced by an update."""
    try:
        st = os.stat(DB_PATH)
    except OSError:
        return None
    key = (st.st_ino, st.st_mtime)
    if getattr(_local, "key", None) != key:
        _local.conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
        _local.conn.execute("PRAGMA mmap_size=268435456")
        _local.key = key
    return _local.conn


def fts_query(words):
    """All words must match; the last one may be the start of a word (typing)."""
    toks = [w for w in words if w]
    if not toks:
        return None
    parts = [f'"{t}"' for t in toks[:-1]] + [f'"{toks[-1]}"*' if len(toks[-1]) >= 2 else f'"{toks[-1]}"']
    return " AND ".join(parts)


def num_value(n):
    m = re.match(r"\d+", n or "")
    return int(m.group()) if m else None


def search_addresses(conn, number, words, limit):
    q = fts_query(words)
    if not q:
        return []
    streets = conn.execute(
        "SELECT s.id, s.name, s.city, s.state, s.zip FROM street_fts f JOIN street s ON s.id = f.rowid "
        "WHERE street_fts MATCH ? ORDER BY rank LIMIT 40", (q,)).fetchall()
    out, near = [], []
    want = num_value(number)
    for sid, name, city, state, zipc in streets:
        place = ", ".join(filter(None, [city, (state + " " + zipc).strip()]))
        row = conn.execute("SELECT num, x, y FROM addr WHERE street_id=? AND num=? LIMIT 1", (sid, number)).fetchone()
        if row:
            out.append({"name": f"{row[0]} {name}", "detail": f"{place} · address", "kind": "address",
                        "lon": row[1] / 1e5, "lat": row[2] / 1e5})
        elif want is not None and len(near) < limit:
            # No exact match: offer the closest house number on that street.
            cand = conn.execute("SELECT num, x, y FROM addr WHERE street_id=?", (sid,)).fetchall()
            best = min(((abs((num_value(c[0]) or 10**9) - want), c) for c in cand), default=None)
            if best and best[0] < 10**8:
                c = best[1]
                near.append({"name": f"{c[0]} {name}", "detail": f"{place} · closest to {number}",
                             "kind": "address", "lon": c[1] / 1e5, "lat": c[2] / 1e5})
        if len(out) >= limit:
            break
    return (out + near)[:limit]


def search_streets(conn, words, limit):
    q = fts_query(words)
    if not q:
        return []
    rows = conn.execute(
        "SELECT s.id, s.name, s.city, s.state, s.zip FROM street_fts f JOIN street s ON s.id = f.rowid "
        "WHERE street_fts MATCH ? ORDER BY rank LIMIT ?", (q, limit)).fetchall()
    out, seen = [], set()
    for sid, name, city, state, zipc in rows:
        if (name.lower(), city, state) in seen:        # same street, another ZIP code
            continue
        seen.add((name.lower(), city, state))
        mid = conn.execute("SELECT x, y FROM addr WHERE street_id=? LIMIT 1 OFFSET "
                           "(SELECT count(*)/2 FROM addr WHERE street_id=?)", (sid, sid)).fetchone()
        if mid:
            out.append({"name": name, "detail": ", ".join(filter(None, [city, state])) + " · street",
                        "kind": "street", "lon": mid[0] / 1e5, "lat": mid[1] / 1e5})
    return out


def search_places(conn, words, limit):
    q = fts_query(words)
    if not q:
        return []
    rows = conn.execute(
        "SELECT p.name, p.kind, p.detail, p.x, p.y, p.rank, f.rank FROM place_fts f JOIN place p ON p.id = f.rowid "
        "WHERE place_fts MATCH ? ORDER BY f.rank LIMIT 200", (q,)).fetchall()
    text = " ".join(words)
    wordset = set(words)
    scored = []
    for name, kind, detail, x, y, prank, bm in rows:
        n = normalize(name)
        score = -bm + prank * 0.8                      # towns carry a population-based rank
        if n == text:
            score += 25
        elif n.startswith(text):
            score += 10
        if kind == "town":
            score += 6
        if set(normalize(kind).split()) <= wordset:     # "hospital" finds hospitals first
            score += 8
        scored.append((score, {"name": name, "detail": detail, "kind": kind, "lon": x / 1e5, "lat": y / 1e5}))
    scored.sort(key=lambda s: -s[0])
    return [s[1] for s in scored[:limit]]


def search(q, limit=8):
    conn = db()
    if conn is None:
        return {"ok": False, "error": "Map search isn't downloaded yet.", "results": []}
    words = normalize(q).split()
    if not words:
        return {"ok": True, "results": []}
    results = []
    if re.match(r"^\d+[a-z]?$", words[0]) and len(words) > 1:
        results += search_addresses(conn, words[0], words[1:], limit)
    elif len(words) > 1 and set(words) & STREET_TYPES:
        results += search_streets(conn, words, 3)         # "lakeside ave": the street first
    if len(results) < limit:
        results += search_places(conn, words, limit - len(results))
    if len(results) < limit and not re.match(r"^\d", words[0]):
        results += search_streets(conn, words, min(3, limit - len(results)))
    seen, uniq = set(), []
    for r in results:
        k = (r["name"], round(r["lon"], 4), round(r["lat"], 4))
        if k not in seen:
            seen.add(k); uniq.append(r)
    return {"ok": True, "results": uniq[:limit]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/search":
            q = (parse_qs(u.query).get("q") or [""])[0][:120]
            try:
                return self.send(search(q))
            except sqlite3.Error as e:
                return self.send({"ok": False, "error": "Search failed: " + str(e)[:120], "results": []})
        if u.path == "/status":
            return self.send({"search": os.path.exists(DB_PATH)})
        return self.send({"error": "not found"}, 404)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
