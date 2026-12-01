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
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8088
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
KIOSK_DIR = os.path.expanduser("~/.config/deck-kiosk")
STATE_DIR = os.environ.get("DECK_STATE", "/var/lib/cyberdeck")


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
    "chromium": [BROWSER, "--new-window"],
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
