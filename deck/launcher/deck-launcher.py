#!/usr/bin/env python3
"""
deck-launcher.py - the deck's home screen.

Serves the home screen page on http://127.0.0.1:8088 (this computer only) and
does what its buttons ask: switch radios (through deck-ctl, which runs as root
via a narrow sudo rule), open apps, shut down. Started by deck-home when the
desktop session starts; runs as the desktop user.
"""

import json
import os
import shlex
import shutil
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8088
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
KIOSK_DIR = os.path.expanduser("~/.config/deck-kiosk")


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
        if path == "/api/ping":
            return self.send(200, {"ok": True})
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

        if path == "/api/power":
            action = body.get("action")
            if action not in ("poweroff", "reboot"):
                return self.send(400, {"ok": False, "error": "unknown action"})
            return self.send(200, ctl(action))

        return self.send(404, {"error": "not found"})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
