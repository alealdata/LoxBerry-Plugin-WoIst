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
woist.wifi.knock, woist.wifi.answered = lambda ips: None, lambda: {"02:00:00:00:00:01": "192.168.1.50", "02:00:00:00:00:02": "192.168.1.51", "02:00:00:00:00:03": "192.168.1.52", "00:11:22:33:44:55": "192.168.1.2"}
woist.wifi.network, woist.wifi.phones = lambda: ["192.168.1.1"], lambda ips: {"192.168.1.50", "192.168.1.51"}
woist.projekt.miniservers = lambda g: {"1": {"name": "Haus", "base": "http://192.0.2.9", "auth": "x"}}
woist.projekt.read = lambda m, old: {"datei": "sps_1_20261229120000.zip", "ein": [[7073, "Heizung"]], "aus": []}
today = woist.datetime.date.today().toordinal()
S.places = [{"id": 1, "lat": 48.2325, "lon": 16.41, "days": [today - 1, today - 3, today - 8, today - 9], "skip": False}]
now = int(time.time())
save = S.op_save_presence


def with_demo(q):
    out = save(q)
    if not S.journal:
        S.journal = list(DEMO)
        S.save_journal()
    return out


S.op_save_presence = with_demo
DEMO = [{"ts": now - 90000, "who": "anna", "zone": 1, "name": "Zuhause", "come": False}, {"ts": now - 88000, "who": "anna", "zone": 2, "name": "Arbeit", "come": True}, {"ts": now - 61000, "who": "anna", "zone": 2, "name": "Arbeit", "come": False},
                  {"ts": now - 59500, "who": "anna", "zone": 1, "name": "Zuhause", "come": True}, {"ts": now - 7000, "who": "bert", "zone": 1, "name": "Zuhause", "come": True}, {"ts": now - 2000, "who": "bert", "zone": 1, "name": "Zuhause", "come": False}]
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
            tab = q.get("tab", "map")
            with open(os.path.join(WEB, "..", "..", "templates", "de", "help.html"), encoding="utf-8") as f:
                body = f.read() if tab == "help" else ""
            return self.send("<!doctype html><html lang=de><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Wo ist?</title><link rel=stylesheet href=ui.css><nav>%s</nav><div id=wo-app class=ds-page><div id=wo-root>%s</div></div><div id=wo-toast></div>"
                             "<script>const TAB=%s;const MINISERVERS={'1':'Haus'};</script>%s<script src=ui.js></script>" % (" ".join("<a href='index.php?tab=%s'>%s</a>" % (t, t) for t in ("map", "devices", "presence", "zones", "loxone", "settings")), body, json.dumps(tab), "<link rel=stylesheet href=leaflet.css><script src=leaflet.js></script>" if tab == "map" else ""), "text/html")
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
