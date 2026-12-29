"""Shows the web page with the real service and a simulated Apple: python tests/ui_server.py [port]   (password "richtig", code 123456)"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import fake
import woist

WEB = os.path.join(os.path.dirname(fake.HERE), "webfrontend", "htmlauth")
old = os.path.join(woist.BACKUP_DIR, "20261228-181500-0.2.0")
woist.write_json(os.path.join(old, "woist.json"), {"zones": [{"id": 1, "name": "Zuhause", "lat": 48.20849, "lon": 16.37208, "radius": 150}], "devices": [{"key": "handy", "name": "Handy", "src": "icloud", "ref": "A1", "match": [], "person": "Anna", "enabled": True}]})
S = fake.service()
S.cfg["mqtt"]["enabled"] = False
S.cloud.devices += [fake.raw("E5", "iPhone von Test", deviceDisplayName="iPhone SE", deviceStatus="201", location=None, batteryStatus="Unknown"),       # replaced by A1
                    fake.raw("F6", "Reisehandy", deviceStatus="201", location=None)]                                                                   # only switched off
woist.address.lookup = lambda lat, lon, acc, version: "Beispielgasse 1, 1190 Wien"
woist.TRACK_S, woist.SETTLE_S = 3, 1
poll, n = S.cloud.poll, [0]


def moving(locate):
    """Bert is on the way home"""
    n[0] += 1
    S.cloud.devices[3]["location"].update(latitude=48.2105 + max(0, 12 - n[0]) * 0.0012, longitude=16.376 + max(0, 12 - n[0]) * 0.0021, timeStamp=time.time() * 1000)
    return poll(locate)


S.cloud.poll = moving
woist.wifi.ANSWER_S, woist.wifi.EVERY_S = 0, 3
woist.wifi.knock, woist.wifi.answered = lambda ips: None, lambda: {"192.168.1.50": "02:00:00:00:00:01"}
for t in (S.cloud_loop, S.tag_loop, S.address_loop, S.wifi_loop):
    threading.Thread(target=t, daemon=True).start()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, b, kind):
        b = b.encode() if isinstance(b, str) else b
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/", "/index.php"):
            return self.send("<!doctype html><html lang=de><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Wo ist?</title><link rel=stylesheet href=ui.css><nav>%s</nav><div id=wo-app class=ds-page><div id=wo-root></div></div><div id=wo-toast></div>"
                             "<script>const TAB=%s;const MINISERVERS={'1':'Haus'};</script>%s<script src=ui.js></script>" % (" ".join("<a href='index.php?tab=%s'>%s</a>" % (t, t) for t in ("overview", "map", "presence", "devices", "zones", "loxone", "settings", "help")), json.dumps(q.get("tab", "overview")), "<link rel=stylesheet href=leaflet.css><script src=leaflet.js></script>" if q.get("tab") == "map" else ""), "text/html")
        if u.path == "/ajax.php":
            return self.send(S.handle(dict(q, base="http://192.0.2.1")).get("xml", ""), "application/xml")
        f = os.path.join(WEB, os.path.basename(u.path))
        if not os.path.isfile(f):
            return self.send_error(404)
        with open(f, "rb") as x:
            self.send(x.read(), {".css": "text/css", ".js": "application/javascript"}.get(os.path.splitext(f)[1], "text/html"))

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        r = {"ok": True, "log": "Beispiel"} if q["action"] == "log" else S.handle(q)
        self.send(json.dumps(r), "application/json")


print("http://127.0.0.1:%s" % (sys.argv[1:] or ["8791"])[0], flush=True)
ThreadingHTTPServer(("127.0.0.1", int((sys.argv[1:] or ["8791"])[0])), H).serve_forever()
