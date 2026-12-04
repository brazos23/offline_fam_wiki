#!/usr/bin/env python3
"""
deck-launcher.py - the deck's home screen.

Serves the home screen page on http://127.0.0.1:8088 (this computer only) and
does what its buttons ask: switch radios (through deck-ctl, which runs as root
via a narrow sudo rule), open apps, shut down. Started by deck-home when the
desktop session starts; runs as the desktop user.
"""

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]   # get_zims.py (the catalog): next to this file on the deck, one up in the repo
PORT = 8088
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
KIOSK_DIR = os.path.expanduser("~/.config/deck-kiosk")
STATE_DIR = os.environ.get("DECK_STATE", "/var/lib/cyberdeck")
ZIM_DIR = os.environ.get("DECK_ZIMS", "/srv/library/zims")
LIBRARY_XML = os.environ.get("DECK_LIBRARY_XML", "/srv/library/library.xml")
ZIM_RE = re.compile(r"^(.+)_(\d{4}-\d{2})\.zim$")


def installed_collections():
    """Collections on the deck: file, catalog name, title (from Kiwix's list), size."""
    titles = {}
    try:
        import xml.etree.ElementTree as ET
        for b in ET.parse(LIBRARY_XML).getroot().iter("book"):
            titles[os.path.basename(b.get("path", ""))] = b.get("title") or ""
    except Exception:
        pass
    out = []
    try:
        files = sorted(os.listdir(ZIM_DIR))
    except OSError:
        files = []
    for f in files:
        if not f.endswith(".zim"):
            continue
        m = ZIM_RE.match(f)
        try:
            size = os.path.getsize(os.path.join(ZIM_DIR, f))
        except OSError:
            continue
        out.append({"file": f, "name": m.group(1) if m else f[:-4], "title": titles.get(f) or (m.group(1) if m else f),
                    "size": size, "date": m.group(2) if m else ""})
    return out


def ui_file(name):
    """deck/ui files: /opt/deck/ui on the deck, ../ui in the repo."""
    for d in (os.path.join(HERE, "ui"), os.path.join(os.path.dirname(HERE), "ui")):
        if os.path.exists(os.path.join(d, name)):
            return os.path.join(d, name)
    return None


OSK_CALL = ["busctl", "--user", "call", "sm.puri.OSK0", "/sm/puri/OSK0", "sm.puri.OSK0", "SetVisible", "b"]


def osk(show):
    """Show or hide the on-screen keyboard (squeekboard, part of Raspberry Pi OS)."""
    if not shutil.which("busctl"):
        return {"ok": False, "error": "busctl is missing"}
    arg = "true" if show else "false"
    r = subprocess.run(OSK_CALL + [arg], capture_output=True, text=True, timeout=5)
    if r.returncode == 0:
        return {"ok": True}
    if not show:
        return {"ok": True}
    if not shutil.which("squeekboard"):
        return {"ok": False, "error": "The on-screen keyboard (squeekboard) isn't installed."}
    spawn(["squeekboard"])                  # not running yet (no touch screen found at login)
    for _ in range(20):
        time.sleep(0.25)
        r = subprocess.run(OSK_CALL + [arg], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            return {"ok": True}
    return {"ok": False, "error": "The on-screen keyboard didn't start."}


def free_bytes():
    try:
        return shutil.disk_usage(ZIM_DIR).free
    except OSError:
        return 0


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def setup_info():
    """First-time setup / update progress, written by cyberdeck-setup."""
    return {
        "firstboot": os.path.exists(os.path.join(STATE_DIR, "firstboot-pending")),
        "status": read_json(os.path.join(STATE_DIR, "status.json")),
        "download": read_json(os.path.join(STATE_DIR, "download.json")),
    }


def read_conf():
    conf = {}
    try:
        with open("/etc/deck.conf") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    conf[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return conf


CONF = read_conf()
# DECK_CTL can point at a stand-in for testing on a PC.
DECK_CTL = shlex.split(os.environ.get("DECK_CTL", "sudo -n /usr/local/sbin/deck-ctl"))
BROWSER = CONF.get("BROWSER") or shutil.which("chromium") or shutil.which("chromium-browser") or "chromium"

APPS = {
    "chromium": [BROWSER, "--new-window", "--ozone-platform-hint=auto", "--enable-wayland-ime",
                 "--wayland-text-input-version=3"],
    "files": ["pcmanfm"],
    "terminal": ["lxterminal"],
}
TOGGLES = {"wifi", "hotspot", "relay", "bluetooth", "vpn"}
MODES = {"off", "wifi", "hotspot", "relay"}

try:  # Raspberry Pi OS: apt install python3-qrcode (setup does this)
    import qrcode
    import qrcode.image.svg
except ImportError:
    qrcode = None


def wifi_escape(text):
    """Escape a value for a WIFI: QR code: backslash, semicolon, comma, colon and quote."""
    return "".join("\\" + ch if ch in '\\;,:"' else ch for ch in text)


def qr_svg(text):
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
                      error_correction=qrcode.constants.ERROR_CORRECT_M)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode()
    svg = svg[svg.index("<svg"):]
    # Let the page size it; keep the modules crisp.
    svg = re.sub(r'\swidth="[^"]*"\sheight="[^"]*"', ' shape-rendering="crispEdges"', svg, count=1)
    return svg.encode()


def ctl(*args, timeout=90):
    try:
        r = subprocess.run(DECK_CTL + list(args), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "That took too long. Try again."}
    except OSError as e:
        return {"ok": False, "error": str(e)}
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {"ok": False, "error": (r.stderr or r.stdout or "deck-ctl failed").strip()[:300]}


def close_kiosk():
    """Close the full-screen home screen so the desktop (or an app) shows."""
    subprocess.run(["pkill", "-f", "--", "--user-data-dir=" + KIOSK_DIR])


def spawn(cmd):
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "deck"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self, post):
        # Only this computer's home screen may use it: right Host (stops DNS
        # rebinding), and for actions a custom header + same Origin (stops other
        # web pages, which can't send custom headers without permission).
        if self.headers.get("Host") not in HOSTS:
            return False
        if post:
            origin = self.headers.get("Origin")
            if self.headers.get("X-Deck") != "1":
                return False
            if origin and origin.split("://", 1)[-1] not in HOSTS:
                return False
        return True

    def do_GET(self):
        if not self.allowed(False):
            return self.send(403, {"error": "forbidden"})
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(HERE, "launcher.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/collections":
            with open(os.path.join(HERE, "collections.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/deckbar.js":
            f = ui_file("deckbar.js")
            if f:
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), "application/javascript")
        if path == "/api/collections":
            return self.send(200, {
                "installed": installed_collections(), "free": free_bytes(),
                "job": {"status": read_json(os.path.join(STATE_DIR, "collections.json")),
                        "download": read_json(os.path.join(STATE_DIR, "collections-dl.json"))}})
        if path == "/api/catalog":
            from urllib.parse import parse_qs
            qs = parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            arg = lambda k, d="": (qs.get(k) or [d])[0][:80]
            try:
                import get_zims
                entries, total = get_zims.catalog_page(q=arg("q"), tag=arg("tag"), category=arg("category"),
                                                       lang=arg("lang", "eng"), start=int(arg("start", "0") or 0),
                                                       count=40)
            except Exception as e:
                return self.send(200, {"ok": False, "error": "Couldn't reach Kiwix's catalog. Is the deck online? (" +
                                       str(e)[:80] + ")"})
            have = {c["name"] for c in installed_collections()}
            for e in entries:
                e["installed"] = e["name"] in have
                e.pop("url", None)
            return self.send(200, {"ok": True, "total": total, "entries": entries})
        if path == "/api/setup":
            return self.send(200, setup_info())
        if path == "/api/ping":
            return self.send(200, {"ok": True})
        if path == "/api/qr":
            # Phones join the hotspot by scanning these. Made here, from the real
            # hotspot name and password, so nothing has to be printed or typed.
            if qrcode is None:
                return self.send(404, {"error": "python3-qrcode is not installed"})
            what = self.path.split("what=", 1)[-1].split("&", 1)[0] if "what=" in self.path else ""
            st = ctl("status", timeout=30)
            hs = st.get("hotspot") if isinstance(st, dict) else None
            if not hs or not hs.get("configured"):
                return self.send(404, {"error": "no hotspot"})
            if what == "wifi":
                text = "WIFI:T:WPA;S:%s;P:%s;;" % (wifi_escape(hs.get("ssid") or ""), wifi_escape(hs.get("password") or ""))
            elif what == "wiki":
                # The IP address, not wiki.lan: some Android phones ignore the hotspot's names.
                text = "http://%s/" % (hs.get("address") or "10.42.0.1")
            else:
                return self.send(400, {"error": "what=wifi or what=wiki"})
            return self.send(200, qr_svg(text), "image/svg+xml")
        if path == "/api/status":
            st = ctl("status", timeout=30)
            if isinstance(st, dict) and "wifi" in st:
                st["apps"] = {k: bool(shutil.which(v[0])) for k, v in APPS.items()}
            return self.send(200, st)
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.allowed(True):
            return self.send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 4096)) or b"{}")
        except ValueError:
            return self.send(400, {"ok": False, "error": "bad request"})
        path = self.path.split("?", 1)[0]

        if path == "/api/set":
            item, on = body.get("item"), body.get("on")
            if item == "mode":
                value = body.get("value")
                if value not in MODES:
                    return self.send(400, {"ok": False, "error": "unknown mode"})
                return self.send(200, ctl("mode", value))
            if item not in TOGGLES or not isinstance(on, bool):
                return self.send(400, {"ok": False, "error": "unknown setting"})
            return self.send(200, ctl(item, "on" if on else "off"))

        if path == "/api/open":
            app = body.get("app")
            if app == "desktop":
                self.send(200, {"ok": True})
                time.sleep(0.3)
                close_kiosk()
                return
            if app in APPS:
                if not shutil.which(APPS[app][0]):
                    return self.send(200, {"ok": False, "error": "That app isn't installed."})
                spawn(APPS[app])
                self.send(200, {"ok": True})
                time.sleep(1.5)
                close_kiosk()
                return
            return self.send(400, {"ok": False, "error": "unknown app"})

        if path == "/api/collections/get":
            names = body.get("names")
            if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
                return self.send(400, {"ok": False, "error": "Choose at least one collection."})
            return self.send(200, ctl("collections-get", *names[:60], timeout=30))
        if path == "/api/collections/remove":
            f = body.get("file")
            if not isinstance(f, str):
                return self.send(400, {"ok": False, "error": "bad request"})
            return self.send(200, ctl("collections-remove", f, timeout=30))

        if path == "/api/osk":
            return self.send(200, osk(bool(body.get("show"))))

        if path == "/api/update":
            return self.send(200, ctl("update", timeout=30))

        if path == "/api/power":
            action = body.get("action")
            if action not in ("poweroff", "reboot"):
                return self.send(400, {"ok": False, "error": "unknown action"})
            return self.send(200, ctl(action))

        return self.send(404, {"error": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
