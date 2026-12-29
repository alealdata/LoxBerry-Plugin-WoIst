#!/usr/bin/env python3
"""Wo ist? - positions of the own Apple devices and tags for Loxone.

Service (runs in the environment data/plugins/woist/venv):  woist.py daemon
Creates that environment (system python):                   woist.py setup

The web pages talk to the service over a unix socket (one JSON line there, one back), so a password never lies in a file on its way.
Only the service writes settings.
"""
import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from xml.sax.saxutils import quoteattr

BINDIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BINDIR)
import address  # noqa: E402
import backup  # noqa: E402
import geo  # noqa: E402
import presence  # noqa: E402
import tags as tagmod  # noqa: E402
import udp  # noqa: E402
from cloud import Cloud, NeedCode, NeedLogin, Temporary  # noqa: E402

VERSION = "0.3.1"
FOLDER = os.path.basename(BINDIR)
LBHOME = os.environ.get("LBHOMEDIR") or os.path.abspath(os.path.join(BINDIR, "..", "..", ".."))
CFG_FILE = os.path.join(LBHOME, "config", "plugins", FOLDER, "woist.json")
DATADIR = os.path.join(LBHOME, "data", "plugins", FOLDER)
LOGDIR = os.path.join(LBHOME, "log", "plugins", FOLDER)
RAMDIR = os.path.join("/dev/shm", FOLDER) if os.path.isdir("/dev/shm") else LOGDIR
GENERAL_JSON = os.path.join(LBHOME, "config", "system", "general.json")
LOG_FILE, HEARTBEAT, SOCKET = os.path.join(LOGDIR, "woist.log"), os.path.join(RAMDIR, "heartbeat"), os.path.join(RAMDIR, "woist.sock")
STATE_FILE, ACCOUNT_FILE = os.path.join(DATADIR, "state.json"), os.path.join(DATADIR, "account.json")
SESSION_DIR, TAG_DIR = os.path.join(DATADIR, "session"), os.path.join(DATADIR, "tags")
BACKUP_DIR, BEFORE_FILE = DATADIR + ".backup", os.path.join(DATADIR, "before_restore.json")
VENV = os.path.join(DATADIR, "venv")
VENV_PY = os.path.join(VENV, "bin", "python")

FULL_S = 300                 # everything is sent again this often
SETTLE_S = 20                # the devices need a moment to answer a request for their position
REFRESH_PAUSE_S, SOUND_PAUSE_S = 60, 10
MAX_BACKOFF = 6
FIELDS = ("home", "zone", "distance", "battery", "charging", "accuracy", "age", "online", "zone_name", "name", "lat", "lon")
LABELS = {"home": "zu Hause", "zone": "Zone-Nr. (0 = unterwegs, -1 = unbekannt)", "distance": "Entfernung in km", "battery": "Akku in %", "charging": "lädt",
          "accuracy": "Genauigkeit in m", "age": "Alter der Position in min", "online": "erreichbar", "lat": "Breitengrad", "lon": "Längengrad"}
DEFAULTS = {
    "interval": 10, "locate": True, "family": False, "coords": False, "address": False, "tag_interval": 30, "trigger_key": "",
    "mqtt": {"enabled": True, "prefix": "woist"},
    "udp": {"enabled": False, "ms": "1", "port": 7073},
    "zones": [], "devices": [], "presence": [],
}


class Bad(Exception):
    """wrong input; the text is shown to the user"""


# ------------------------------------------------------------------ files

def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """always 0600: everything here is about persons or accounts"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_config():
    raw = read_json(CFG_FILE, {})
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, v in DEFAULTS.items():
        c = raw.get(k)
        out[k] = dict(v, **{a: b for a, b in c.items() if a in v and type(b) is type(v[a])}) if isinstance(v, dict) and isinstance(c, dict) else (c if type(c) is type(v) else json.loads(json.dumps(v)))
    return out


def log(level, text):
    os.makedirs(LOGDIR, exist_ok=True)
    try:
        if os.path.getsize(LOG_FILE) > 1024 * 1024:
            os.replace(LOG_FILE, LOG_FILE + ".1")
    except OSError:
        pass
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write("%s %-7s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), level, text))


def notify(text):
    """LoxBerry notification, in the background"""
    def run():
        lib = os.path.join(LBHOME, "libs", "bashlib", "notify.sh")
        if not os.path.exists(lib):
            return
        try:
            subprocess.run(["bash", "-c", '. "$0"; notify "$1" "$2" "$3" err', lib, FOLDER, "daemon", text], env=dict(os.environ, LBHOMEDIR=LBHOME), timeout=30, capture_output=True)
        except (OSError, subprocess.SubprocessError) as e:
            log("WARNING", "Benachrichtigung nicht möglich: %s" % e)
    threading.Thread(target=run, daemon=True).start()


# ------------------------------------------------------------------ MQTT

def mqtt_details():
    m = (read_json(GENERAL_JSON, {}) or {}).get("Mqtt") or {}
    try:
        port = int(m.get("Brokerport") or 1883)
    except (TypeError, ValueError):
        port = 1883
    return {"host": m.get("Brokerhost") or "localhost", "port": port, "user": m.get("Brokeruser") or None, "password": m.get("Brokerpass") or None}


class Mqtt:
    def __init__(self, prefix, on_command, on_connect):
        self.prefix, self.on_command, self.on_connect_cb = prefix, on_command, on_connect
        self.client, self.connected, self.error = None, False, ""

    def start(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self.error = "Python-Modul paho-mqtt fehlt"
            return
        d = mqtt_details()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="woist-%d" % os.getpid())
        if d["user"]:
            c.username_pw_set(d["user"], d["password"])
        c.will_set(self.prefix + "/service/online", "0", qos=1, retain=True)
        c.on_connect, c.on_disconnect, c.on_message = self._on_connect, self._on_disconnect, self._on_message
        c.reconnect_delay_set(2, 60)
        self.client = c
        try:
            c.connect_async(d["host"], d["port"], 30)
            c.loop_start()
        except (OSError, ValueError) as e:
            self.error = "MQTT %s:%s – %s" % (d["host"], d["port"], e)

    def _on_connect(self, c, userdata, flags, reason, props):
        if reason.is_failure:
            self.connected, self.error = False, "Broker lehnt ab (%s)" % reason
            log("ERROR", self.error)
            return
        self.connected, self.error = True, ""
        c.publish(self.prefix + "/service/online", "1", qos=1, retain=True)
        c.subscribe(self.prefix + "/+/cmd/+", qos=1)
        log("INFO", "MQTT verbunden")
        self.on_connect_cb()

    def _on_disconnect(self, c, userdata, flags, reason, props):
        if self.connected:
            log("WARNING", "MQTT getrennt (%s)" % reason)
        self.connected = False

    def _on_message(self, c, userdata, msg):
        part = msg.topic[len(self.prefix) + 1:].split("/")
        if len(part) != 3 or part[1] != "cmd" or msg.retain or msg.payload.strip() in (b"", b"0"):
            return                                           # a retained or "0" command is no command
        threading.Thread(target=self.on_command, args=(part[0], part[2]), daemon=True).start()

    def publish(self, topic, value, retain=True):
        if self.client and self.connected:
            self.client.publish(self.prefix + "/" + topic, str(value), qos=0, retain=retain)

    def stop(self):
        if self.client:
            try:
                self.client.publish(self.prefix + "/service/online", "0", qos=1, retain=True).wait_for_publish(2)
            except (RuntimeError, ValueError):
                pass
            self.client.disconnect()
            self.client.loop_stop()


# ------------------------------------------------------------------ service

RESERVED = ("service", "presence", "anyone")          # own topics


def slug(name, taken):
    s = name.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:24] or "geraet"
    out, n = s, 2
    while out in taken or out in RESERVED:
        out, n = "%s_%d" % (s, n), n + 1
    return out


def text_in(d, k, most=100):
    v = d.get(k)
    return re.sub(r"[\x00-\x1f<>\"]+", " ", str(v)).strip()[:most] if isinstance(v, (str, int, float)) else ""


def num_in(d, k, low, high, name):
    v = d.get(k)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise Bad("%s: Wert von %g bis %g erwartet" % (name, low, high))
    return v


class Service:
    def __init__(self, cloud=None, tags=None):
        self.cfg = load_config()
        if not self.cfg["trigger_key"]:
            self.cfg["trigger_key"] = os.urandom(12).hex()
            write_json(CFG_FILE, self.cfg)
        self.cloud, self.tags = cloud or Cloud(SESSION_DIR), tags or tagmod.Tags(TAG_DIR)
        st = read_json(STATE_FILE, {}) or {}
        self.state = st.get("devices") if isinstance(st.get("devices"), dict) else {}
        self.present = st["presence"] if isinstance(st.get("presence"), dict) else {}
        self.auth = st["auth"] if isinstance(st.get("auth"), dict) else {"state": "none", "text": ""}        # none, code, ok, login
        self.tag_auth = st["tag_auth"] if isinstance(st.get("tag_auth"), dict) else {"state": "none", "text": ""}
        for a in (self.auth, self.tag_auth):
            if a["state"] == "code":                         # the open request for a code did not survive the restart
                a.update(state="login", text="Bitte melde dich neu an")
        self.error, self.tag_error, self.found, self.polled, self.tag_polled = "", "", [], 0, 0
        self.account = read_json(ACCOUNT_FILE, {}) or {}
        self.lock, self.cloud_lock, self.tag_lock = threading.RLock(), threading.Lock(), threading.Lock()
        self.wake, self.tag_wake = threading.Event(), threading.Event()
        self.running, self.fails, self.tag_fails, self.asked, self.sounded = True, 0, 0, 0, {}
        self.mqtt, self.sent, self.full_ts, self.udp_error, self.counter = None, {}, 0, "", 0
        self.pending = None                                   # account of a sign-in that still waits for its code

    # -------------------------------------------------------------- state

    def save_state(self):
        with self.lock:
            write_json(STATE_FILE, {"auth": self.auth, "tag_auth": self.tag_auth, "devices": self.state, "presence": self.present})

    def set_auth(self, state, text="", tags=False, quiet=False):
        with self.lock:
            a = self.tag_auth if tags else self.auth
            was = a["state"]
            a.clear()
            a.update(state=state, text=text)
            self.save_state()
        if state in ("login", "code") and was == "ok" and not quiet:
            log("WARNING", "Anmeldung nötig%s: %s" % (" (Tags)" if tags else "", text))
            notify("Wo ist?: %s. Öffne das Plugin und melde dich an, bis dahin gibt es keine neuen Positionen." % text)

    def update(self, dev, loc=None, battery=None, charging=None, online=None):
        """new data of one device. Without a new position the old one stays, home never flips because of an error"""
        with self.lock:
            s = self.state.setdefault(dev["key"], {"zone": geo.UNKNOWN})
            for k, v in (("battery", battery), ("charging", charging), ("online", online)):
                if v is not None:
                    s[k] = v
            if loc and loc["ts"] >= (s.get("loc") or {}).get("ts", 0):
                s["loc"] = loc
                s["zone"] = geo.decide(s.get("zone", geo.UNKNOWN), loc, self.cfg["zones"])

    def values(self, dev):
        """what is sent for a device; only what is known"""
        s = self.state.get(dev["key"]) or {}
        out = {"name": dev["name"], "zone": s.get("zone", geo.UNKNOWN)}
        names = {z["id"]: z["name"] for z in self.cfg["zones"]}
        out["zone_name"] = names.get(out["zone"], "unterwegs" if out["zone"] == geo.AWAY else "unbekannt")
        if out["zone"] != geo.UNKNOWN and self.cfg["zones"]:
            out["home"] = int(out["zone"] == self.cfg["zones"][0]["id"])
        for k in ("battery", "charging", "online"):
            if s.get(k) is not None:
                out[k] = int(s[k])
        loc = s.get("loc")
        if loc:
            out["accuracy"], out["age"] = int(loc["acc"]), max(0, int((time.time() - loc["ts"]) / 60))
            if self.cfg["zones"]:
                z = self.cfg["zones"][0]
                out["distance"] = round(geo.distance(loc["lat"], loc["lon"], z["lat"], z["lon"]) / 1000, 2)
            if self.cfg["coords"]:
                out["lat"], out["lon"] = round(loc["lat"], 6), round(loc["lon"], 6)
        return out

    def presences(self):
        """answer of every link. As long as the devices leave it open, the last answer stays"""
        with self.lock:
            home = {d["key"]: self.values(d).get("home") for d in self.cfg["devices"] if d["enabled"]}
            was, self.present = self.present, {}
            for r in self.cfg["presence"] if self.cfg["zones"] else ():
                v = presence.decide(r["mode"], r["count"], [home[k] for k in r["devices"] if k in home])
                v = was.get(r["key"]) if v is None else v
                if v is not None:
                    self.present[r["key"]] = v
            if self.present != was:
                self.save_state()
            out = dict(self.present)
            if 1 in out.values():
                out["anyone"] = 1
            elif out and len(out) == len(self.cfg["presence"]):
                out["anyone"] = 0
            return out

    def publish(self, full=False):
        with self.lock:
            full = full or time.time() - self.full_ts >= FULL_S
            if full:
                self.full_ts = time.time()
            out = {}
            for d in self.cfg["devices"]:
                if d["enabled"]:
                    out.update(("%s/%s" % (d["key"], k), v) for k, v in self.values(d).items())
            out.update(("presence/" + k, v) for k, v in self.presences().items())
            out["service/login"] = int(self.auth["state"] in ("login", "code") or self.tag_auth["state"] in ("login", "code"))
            out["service/error"] = int(bool(self.error or self.tag_error))
            new = {k: v for k, v in out.items() if full or self.sent.get(k) != v}
            self.sent = out
            c, m = self.cfg["udp"], self.mqtt
        if m:
            for k, v in new.items():
                m.publish(k, v)
        nums = [("%s=%s" % (k.replace("/", " "), v)).encode() for k, v in new.items() if isinstance(v, (int, float))]
        if c["enabled"] and nums:
            err = udp.send(udp.target_host(LBHOME, c["ms"]), c["port"], nums)[1]
            if err and err != self.udp_error:
                log("ERROR", err)
            self.udp_error = err

    def forget(self, key, fields=FIELDS):
        """removes retained values from the broker"""
        if self.mqtt:
            for f in fields:
                self.mqtt.publish("%s/%s" % (key, f), "")

    def start_mqtt(self):
        if self.mqtt:
            self.mqtt.stop()
        self.mqtt = Mqtt(self.cfg["mqtt"]["prefix"], self.command, lambda: self.publish(True)) if self.cfg["mqtt"]["enabled"] else None
        if self.mqtt:
            self.mqtt.start()

    # -------------------------------------------------------------- iCloud

    def match(self, found):
        """configured devices -> found ones. Should Apple give a device a new id, name, model and owner decide if they are unambiguous"""
        ids = {f["id"]: f for f in found}
        out, used = {}, {d["ref"] for d in self.cfg["devices"] if d["src"] == "icloud"}
        for d in self.cfg["devices"]:
            if d["src"] != "icloud":
                continue
            f = ids.get(d["ref"])
            if not f:
                same = [x for x in found if x["id"] not in used and [x["name"], x["model"], x["owner"]] == d.get("match")]
                if len(same) == 1:
                    f = same[0]
                    d["ref"] = f["id"]
                    write_json(CFG_FILE, self.cfg)
            if f:
                out[d["key"]] = f
        return out

    def poll(self, locate):
        """one query; the errors decide how it goes on"""
        with self.cloud_lock:
            if self.auth["state"] != "ok":
                return False
            try:
                found = self.cloud.poll(locate)
            except NeedCode as e:
                self.set_auth("code", str(e))
                return False
            except NeedLogin as e:
                self.set_auth("login", str(e))
                return False
            except Temporary as e:
                if str(e) != self.error:
                    log("WARNING", str(e))
                self.error, self.fails = str(e), self.fails + 1
                return False
        with self.lock:
            if self.error:
                log("INFO", "Apple antwortet wieder")
            self.error, self.fails, self.found, self.polled = "", 0, found, int(time.time())
            hit = self.match(found)
            for d in self.cfg["devices"]:
                f = hit.get(d["key"])
                if f and "person" not in d and f["person"]:   # taken over before there were persons
                    d["person"] = text_in(f, "person", 40)
                    self.save()
                if f and d["enabled"]:
                    self.update(d, f["loc"], f["battery"], f["charging"], f["status"] == "online")
            self.save_state()
        self.publish()
        return True

    def cloud_loop(self):
        if self.auth["state"] == "ok":
            with self.cloud_lock:
                try:
                    self.cloud.start(self.account.get("user", ""), self.account.get("password"), self.cfg["family"])
                except NeedCode as e:
                    self.set_auth("code", str(e))
                except NeedLogin as e:
                    self.set_auth("login", str(e))
                except Temporary as e:
                    self.error = str(e)
        while self.running:
            self.wake.clear()
            if self.auth["state"] == "ok":
                locate = self.cfg["locate"] or self.asked > 0
                self.asked = 0
                if self.poll(locate) and locate and not self.wake.wait(SETTLE_S) and self.running:
                    self.poll(False)
            self.wake.wait(self.cfg["interval"] * 60 * min(MAX_BACKOFF, 1 + self.fails))

    # -------------------------------------------------------------- addresses

    def address_of(self, s):
        """known address, as long as the device still lies there; None = not looked up yet"""
        a, loc = s.get("addr"), s.get("loc")
        return a["text"] if a and loc and geo.distance(a["lat"], a["lon"], loc["lat"], loc["lon"]) <= address.SAME_M else None

    def look_up(self):
        """addresses of the devices outside all zones, one request after the other"""
        with self.lock:
            todo = [(d["key"], dict(s["loc"])) for d in self.cfg["devices"] for s in [self.state.get(d["key"]) or {}]
                    if self.cfg["address"] and d["enabled"] and s.get("loc") and s.get("zone", geo.UNKNOWN) <= 0 and self.address_of(s) is None]
        for key, loc in todo:
            if not self.running or not self.cfg["address"]:
                return
            found = address.lookup(loc["lat"], loc["lon"], loc["acc"], VERSION)
            with self.lock:
                if key in self.state and self.cfg["address"]:
                    self.state[key]["addr"] = {"lat": loc["lat"], "lon": loc["lon"], "text": found}
                    self.save_state()
            time.sleep(address.PAUSE_S)

    def address_loop(self):
        while self.running:
            wait = 5
            try:
                self.look_up()
            except (OSError, ValueError) as e:
                log("WARNING", "Anschrift nicht abrufbar (%s), neuer Versuch in 10 min" % type(e).__name__)
                wait = 600
            time.sleep(wait)

    # -------------------------------------------------------------- tags

    def tag_file(self, ref):
        return os.path.join(TAG_DIR, "%s.json" % ref)

    def poll_tags(self):
        with self.tag_lock:
            for d in [x for x in self.cfg["devices"] if x["src"] == "tag" and x["enabled"]]:
                if self.tag_auth["state"] != "ok" or not self.running:
                    return
                data = read_json(self.tag_file(d["ref"]))
                if not data:
                    self.tag_error = "Schlüssel von %s fehlt" % d["name"]
                    continue
                try:
                    loc, battery, data = self.tags.fetch(data)
                except (NeedLogin, NeedCode) as e:
                    self.set_auth("login", str(e), tags=True)
                    return
                except Temporary as e:
                    if str(e) != self.tag_error:
                        log("WARNING", str(e))
                    self.tag_error, self.tag_fails = str(e), self.tag_fails + 1
                    return
                if os.path.exists(self.tag_file(d["ref"])):  # may have been deleted meanwhile
                    write_json(self.tag_file(d["ref"]), data)
                    self.update(d, loc, battery)
                self.tag_error, self.tag_fails, self.tag_polled = "", 0, int(time.time())
        self.save_state()
        self.publish()

    def tag_loop(self):
        while self.running:
            self.tag_wake.clear()
            if self.tag_auth["state"] == "ok":
                try:
                    self.poll_tags()
                except Exception as e:  # noqa: BLE001  # one bad tag must not stop the others for good
                    self.tag_error = "Fehler bei der Abfrage der Tags (%s)" % type(e).__name__
                    log("ERROR", self.tag_error)
            self.tag_wake.wait(self.cfg["tag_interval"] * 60 * min(MAX_BACKOFF, 1 + self.tag_fails))

    # -------------------------------------------------------------- commands from Loxone

    def command(self, key, what):
        try:
            self.do(key, what)
        except (Bad, NeedLogin, NeedCode, Temporary) as e:
            log("WARNING", "Befehl %s für %s: %s" % (what, key, e))

    def do(self, key, what):
        if what == "refresh":
            if time.time() - self.polled < REFRESH_PAUSE_S:
                return "Die Positionen sind gerade erst abgefragt worden"
            self.asked = 1
            self.wake.set()
            if time.time() - self.tag_polled >= 300:         # Apple gets no more than that for tags
                self.tag_wake.set()
            return "Positionen werden abgefragt"
        if what != "sound":
            raise Bad("Unbekannter Befehl")
        d = next((x for x in self.cfg["devices"] if x["key"] == key and x["enabled"]), None)
        if not d:
            raise Bad("Gerät unbekannt")
        if d["src"] != "icloud":
            raise Bad("Tags können über das Plugin keinen Ton abspielen")
        if self.auth["state"] != "ok":
            raise NeedLogin("Bitte melde dich an")
        with self.lock:
            if time.time() - self.sounded.get(key, 0) < SOUND_PAUSE_S:
                raise Bad("Der Ton wurde gerade erst angefordert")
            self.sounded[key] = time.time()
        with self.cloud_lock:
            self.cloud.sound(d["ref"])
        log("INFO", "Ton auf %s angefordert" % key)
        return "Ton angefordert"

    # -------------------------------------------------------------- requests of the web pages

    def handle(self, q):
        """one request -> answer; never raises"""
        try:
            fn = getattr(self, "op_" + str(q.get("action")), None)
            if not fn:
                raise Bad("Unbekannte Aktion")
            return dict({"ok": True}, **(fn(q) or {}))
        except (Bad, NeedLogin, NeedCode, Temporary) as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            log("ERROR", "%s: %s" % (q.get("action"), type(e).__name__))
            return {"ok": False, "error": "Interner Fehler (%s), siehe Protokoll" % type(e).__name__}

    def save(self):
        write_json(CFG_FILE, self.cfg)

    def op_get(self, q):
        with self.lock:
            rows = []
            for d in self.cfg["devices"]:
                s = self.state.get(d["key"]) or {}
                loc, near = s.get("loc"), []
                if loc and s.get("zone", geo.UNKNOWN) == geo.UNKNOWN:      # too coarse to say whether it is inside
                    near = sorted((m, z["name"]) for z in self.cfg["zones"] for m in [geo.distance(loc["lat"], loc["lon"], z["lat"], z["lon"])] if m - loc["acc"] <= z["radius"])
                rows.append({"near": near[0][1] if near else "", "address": (self.address_of(s) or "") if self.cfg["address"] else "", "key": d["key"], "name": d["name"], "src": d["src"], "person": d.get("person", ""), "enabled": d["enabled"], "match": d.get("match"), "values": self.values(d), "loc": s.get("loc"),
                             "sound": next((f["sound"] for f in self.found if f["id"] == d["ref"]), False)})
            known = {d["ref"] for d in self.cfg["devices"]}
            return {"now": int(time.time()), "version": VERSION, "config": {k: v for k, v in self.cfg.items() if k != "devices"}, "devices": rows,
                    "present": self.presences(), "found": [{k: f[k] for k in ("id", "name", "model", "owner", "person", "status")} | {"located": bool(f["loc"])} for f in self.found if f["id"] not in known],
                    "auth": dict(self.auth, user=self.account.get("user", ""), stored=bool(self.account.get("password"))), "error": self.error, "polled": self.polled,
                    "backups": backup.listed(BACKUP_DIR), "undo": bool(self.before()),
                    "tags": dict(self.tag_auth, installed=tagmod.installed(), error=self.tag_error, polled=self.tag_polled),
                    "mqtt": {"connected": bool(self.mqtt and self.mqtt.connected), "error": self.mqtt.error if self.mqtt else ""}, "udp_error": self.udp_error}

    @staticmethod
    def credentials(q):
        user, pw = text_in(q, "user", 120), q.get("password")
        if not re.fullmatch(r"\S+@\S+\.\S+|\+?[0-9 ]{6,20}", user) or not isinstance(pw, str) or not 1 <= len(pw) <= 200:
            raise Bad("Apple-Account (E-Mail oder Telefonnummer) und Passwort eingeben")
        return user, pw

    def signed_in(self):
        self.account, self.pending = self.pending or self.account, None
        write_json(ACCOUNT_FILE, self.account)
        self.error, self.fails = "", 0
        self.set_auth("ok")
        log("INFO", "Bei Apple angemeldet")
        self.wake.set()

    def op_login(self, q):
        user, pw = self.credentials(q)
        with self.cloud_lock:
            self.pending = {"user": user, "password": pw if q.get("remember") is True else ""}
            try:
                self.cloud.start(user, pw, self.cfg["family"], fresh=True)
            except NeedCode as e:
                self.set_auth("code", str(e), quiet=True)
                return {"state": "code", "text": str(e)}
            except (NeedLogin, Temporary) as e:              # the old session is gone in both cases
                self.set_auth("login", str(e), quiet=True)
                raise
            self.signed_in()
        return {"state": "ok"}

    def op_code(self, q):
        code = re.sub(r"\s", "", text_in(q, "code", 20))
        if not re.fullmatch(r"\d{6}", code):
            raise Bad("Der Code hat 6 Ziffern")
        with self.cloud_lock:
            if self.auth["state"] != "code":
                raise Bad("Es wird gerade kein Code erwartet")
            try:
                self.cloud.code(code)
            except NeedLogin as e:
                self.set_auth("login", str(e), quiet=True)
                raise
            self.signed_in()
        return {"state": "ok"}

    def op_new_code(self, q):
        with self.cloud_lock:
            self.cloud.new_code()
        return {}

    def op_logout(self, q):
        with self.cloud_lock:
            self.cloud.logout()
            self.account, self.pending, self.found, self.error = {}, None, [], ""
            try:
                os.remove(ACCOUNT_FILE)
            except OSError:
                pass
            self.set_auth("none", quiet=True)
        log("INFO", "Bei Apple abgemeldet")
        self.publish()
        return {}

    def op_poll(self, q):
        if self.auth["state"] != "ok" and self.tag_auth["state"] != "ok":
            raise NeedLogin("Bitte melde dich zuerst an")
        return {"text": self.do("", "refresh")}

    def op_sound(self, q):
        return {"text": self.do(text_in(q, "key"), "sound")}

    def op_trigger(self, q):
        """from the page without login (Loxone virtual output), protected by the key"""
        import hmac
        if not hmac.compare_digest(str(q.get("key") or "").encode(), self.cfg["trigger_key"].encode()):
            raise Bad("Schlüssel falsch")
        return {"text": self.do(text_in(q, "device"), text_in(q, "do"))}

    def op_add_device(self, q):
        with self.lock:
            f = next((x for x in self.found if x["id"] == q.get("id")), None)
            if not f or any(d["ref"] == f["id"] for d in self.cfg["devices"]):
                raise Bad("Gerät nicht gefunden oder schon übernommen")
            if len(self.cfg["devices"]) >= 40:
                raise Bad("Höchstens 40 Geräte")
            name = text_in(q, "name", 40) or text_in(f, "name", 40) or "Gerät"
            d = {"key": slug(name, {x["key"] for x in self.cfg["devices"]}), "name": name, "src": "icloud", "ref": f["id"], "match": [f["name"], f["model"], f["owner"]], "person": text_in(f, "person", 40), "enabled": True}
            self.cfg["devices"].append(d)
            self.save()
            self.update(d, f["loc"], f["battery"], f["charging"], f["status"] == "online")
            self.save_state()
        self.publish()
        return {"key": d["key"]}

    def op_save_device(self, q):
        with self.lock:
            d = next((x for x in self.cfg["devices"] if x["key"] == q.get("key")), None)
            name = text_in(q, "name", 40)
            if not d or not name:
                raise Bad("Name fehlt")
            d["name"], on = name, q.get("enabled") is True
            if "person" in q:
                d["person"] = text_in(q, "person", 40)
            if d["enabled"] and not on:                      # switched off: nothing about it stays behind
                self.forget(d["key"])
                self.state.pop(d["key"], None)
            d["enabled"] = on
            self.save()
            self.save_state()
        self.wake.set()
        self.publish()
        return {}

    def op_delete_device(self, q):
        with self.lock:
            d = next((x for x in self.cfg["devices"] if x["key"] == q.get("key")), None)
            if not d:
                raise Bad("Gerät nicht gefunden")
            new = json.loads(json.dumps(self.cfg))
            new["devices"] = [x for x in new["devices"] if x["key"] != d["key"]]
            self.apply(new)
            if d["src"] == "tag":
                try:
                    os.remove(self.tag_file(d["ref"]))
                except OSError:
                    pass
        self.publish()
        return {}

    def check_zones(self, rows):
        ids = set()
        if not isinstance(rows, list) or len(rows) > 12:
            raise Bad("Höchstens 12 Zonen")
        out = []
        for z in rows:
            z = z if isinstance(z, dict) else {}
            name = text_in(z, "name", 30)
            if not name:
                raise Bad("Jede Zone braucht einen Namen")
            zid = z.get("id") if type(z.get("id")) is int and 0 < z["id"] < 1000 and z["id"] not in ids else 0
            ids.add(zid)
            out.append({"id": zid, "name": name, "lat": num_in(z, "lat", -90, 90, "Breitengrad"), "lon": num_in(z, "lon", -180, 180, "Längengrad"), "radius": int(num_in(z, "radius", 50, 20000, "Radius"))})
        used = ids | {z["id"] for z in self.cfg["zones"]}
        for z in out:
            if not z["id"]:
                z["id"] = max(used | {0}) + 1                # a zone deleted right now does not pass its number on
                used.add(z["id"])
        return out

    def op_save_zones(self, q):
        with self.lock:
            self.apply(dict(self.cfg, zones=self.check_zones(q.get("zones"))))
        self.publish()
        return {}

    def check_presence(self, rows, devices):
        if not isinstance(rows, list) or len(rows) > 20:
            raise Bad("Höchstens 20 Verknüpfungen")
        out, known = [], [d["key"] for d in devices]
        for r in rows:
            r = r if isinstance(r, dict) else {}
            name, key, wanted = text_in(r, "name", 30), r.get("key"), r.get("devices")
            if not name:
                raise Bad("Jede Verknüpfung braucht einen Namen")
            if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,30}", key) or key in RESERVED or key in [x["key"] for x in out]:
                key = slug(name, {x["key"] for x in out} | {x.get("key") for x in rows if isinstance(x, dict) and isinstance(x.get("key"), str)})
            if r.get("mode") not in presence.MODES:
                raise Bad("Unbekannte Verknüpfung")
            out.append({"key": key, "name": name, "mode": r["mode"], "count": int(num_in(r, "count", 1, 40, "Anzahl")) if r["mode"] == "count" else 1,
                        "devices": [k for k in known if isinstance(wanted, list) and k in wanted]})
        return out

    def op_save_presence(self, q):
        with self.lock:
            rows = self.check_presence(q.get("presence"), self.cfg["devices"])
            if any(not r["devices"] for r in rows):
                raise Bad("Wähle für jede Verknüpfung mindestens ein Gerät")
            self.apply(dict(json.loads(json.dumps(self.cfg)), presence=rows))
        self.publish()
        return {}

    def check_settings(self, q, new):
        """puts the checked general settings of q into new"""
        new["interval"], new["tag_interval"] = int(num_in(q, "interval", 2, 240, "Abstand der Abfragen")), int(num_in(q, "tag_interval", 15, 720, "Abstand der Tag-Abfragen"))
        for k in ("locate", "family", "coords", "address"):
            new[k] = q.get(k) is True
        m, u = q.get("mqtt"), q.get("udp")
        m, u = m if isinstance(m, dict) else {}, u if isinstance(u, dict) else {}
        prefix = text_in(m, "prefix", 40).strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", prefix):
            raise Bad("MQTT-Thema: nur Buchstaben, Ziffern, _ - und /")
        new["mqtt"], new["udp"] = {"enabled": m.get("enabled") is True, "prefix": prefix}, {"enabled": u.get("enabled") is True, "ms": text_in(u, "ms", 60) or "1", "port": int(num_in(u, "port", 1024, 65535, "UDP-Port"))}

    def port_used(self, new):
        """text when another plugin already uses the UDP port"""
        hit = new["udp"]["enabled"] and new["udp"] != self.cfg["udp"] and udp.conflicts(udp.known_ports(LBHOME, FOLDER), new["udp"]["port"])
        return "UDP-Port %d benutzt schon: %s. Frei ist %d" % (new["udp"]["port"], hit[0]["source"], udp.suggest(udp.known_ports(LBHOME, FOLDER), 7073)) if hit else ""

    def apply(self, new):
        """makes checked settings valid. Values that are no longer sent disappear from the broker"""
        with self.lock:
            old, now = self.cfg, {d["key"]: d["ref"] for d in new["devices"] if d["enabled"]}
            mqtt_changed, family_changed = new["mqtt"] != old["mqtt"], new["family"] != old["family"]
            for d in old["devices"]:
                stays = now.get(d["key"]) == d["ref"]
                self.forget(d["key"], FIELDS if mqtt_changed or not stays else () if new["coords"] or not old["coords"] else ("lat", "lon"))
                if not stays:
                    self.state.pop(d["key"], None)
            for r in new["presence"]:
                r["devices"] = [k for k in r["devices"] if k in {d["key"] for d in new["devices"]}]
            gone = [r["key"] for r in old["presence"] if mqtt_changed or r["key"] not in {x["key"] for x in new["presence"]}]
            if old["presence"] and (mqtt_changed or not new["presence"]):
                gone.append("anyone")
            self.forget("presence", gone)
            rule = lambda c: {r["key"]: (r["mode"], r["count"], r["devices"]) for r in c["presence"]}  # noqa: E731
            self.present = {k: v for k, v in self.present.items() if rule(old).get(k) == rule(new).get(k)}      # another rule starts afresh
            self.cfg = new
            self.save()
            for s in self.state.values():
                if new["zones"] != old["zones"]:
                    s["zone"] = geo.decide(geo.UNKNOWN, s["loc"], new["zones"]) if s.get("loc") else geo.UNKNOWN
                if not new["address"]:                       # switched off: the looked up addresses go too
                    s.pop("addr", None)
            self.save_state()
        if mqtt_changed:
            self.start_mqtt()
        return family_changed

    def restart_cloud(self):
        """the family devices are chosen when the session starts"""
        if self.auth["state"] != "ok":
            return
        with self.cloud_lock:
            self.found = []
            try:
                self.cloud.start(self.account.get("user", ""), self.account.get("password"), self.cfg["family"])
            except NeedCode as e:
                self.set_auth("code", str(e))
            except NeedLogin as e:
                self.set_auth("login", str(e))
            except Temporary as e:
                self.error = str(e)

    def settled(self, family_changed):
        if family_changed:
            self.restart_cloud()
        self.wake.set()
        self.tag_wake.set()
        self.publish(True)

    def op_save_settings(self, q):
        with self.lock:
            new = json.loads(json.dumps(self.cfg))
            self.check_settings(q, new)
            if self.port_used(new):
                raise Bad(self.port_used(new))
            family_changed = self.apply(new)
        self.settled(family_changed)
        return {}

    # -------------------------------------------------------------- backups

    def tag_data(self):
        return {d["ref"]: read_json(self.tag_file(d["ref"])) for d in self.cfg["devices"] if d["src"] == "tag" and os.path.exists(self.tag_file(d["ref"]))}

    def before(self):
        """settings from before a backup was brought back, kept for a week"""
        try:
            old = time.time() - os.path.getmtime(BEFORE_FILE) > backup.UNDO_S
            if old:
                os.remove(BEFORE_FILE)
            return None if old else read_json(BEFORE_FILE)
        except OSError:
            return None

    def bring_back(self, cfg, tags):
        """foreign settings pass the same checks as those typed in; -> hints for the user. Nothing changes if anything is wrong"""
        hints = []
        with self.lock:
            new = json.loads(json.dumps(self.cfg))
            self.check_settings(dict({k: v for k, v in DEFAULTS.items() if k not in ("zones", "devices", "presence", "trigger_key")}, **cfg), new)
            text = self.port_used(new)
            if text:
                new["udp"]["enabled"] = False
                hints.append("UDP ist ausgeschaltet. " + text)
            new["zones"] = self.check_zones(cfg.get("zones", []))
            if isinstance(cfg.get("trigger_key"), str) and re.fullmatch(r"[0-9a-f]{24}", cfg["trigger_key"]):
                new["trigger_key"] = cfg["trigger_key"]
            rows, files = cfg.get("devices", []), {}
            if not isinstance(rows, list) or len(rows) > 40:
                raise Bad("Höchstens 40 Geräte")
            new["devices"], used = [], set()
            for d in rows:
                d = d if isinstance(d, dict) else {}
                key, name, src, ref = d.get("key"), text_in(d, "name", 40), d.get("src"), d.get("ref")
                if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,30}", key) or key in RESERVED or not name or src not in ("icloud", "tag") or not isinstance(ref, str) or not 0 < len(ref) <= 300 or {key, ref} & used:
                    raise Bad("Ein Gerät in der Sicherung ist ungültig")
                used |= {key, ref}
                if src == "tag":
                    if not backup.TAG_REF.fullmatch(ref):    # becomes the name of a file
                        raise Bad("Ein Tag in der Sicherung ist ungültig")
                    here = read_json(self.tag_file(ref))
                    data = tags.get(ref) or here
                    if not data:
                        hints.append("Für %s fehlt der Schlüssel. Trage den Tag unter „Geräte“ neu ein" % name)
                        continue
                    if data != here:
                        if not tagmod.installed():
                            hints.append("%s fehlt: Der Teil für Tags ist nicht installiert" % name)
                            continue
                        try:
                            tagmod.load(data).keys_at(0)
                        except Exception:  # noqa: BLE001  # whatever the library stumbles over
                            raise Bad("Der Schlüssel von %s ist beschädigt" % name) from None
                        files[ref] = data
                match = d.get("match")
                match = [str(x)[:200] for x in match] if isinstance(match, list) and len(match) in (0, 3) else []
                row = {"key": key, "name": name, "src": src, "ref": ref, "match": match, "enabled": d.get("enabled") is True}
                if "person" in d:
                    row["person"] = text_in(d, "person", 40)
                new["devices"].append(row)
            new["presence"] = self.check_presence(cfg.get("presence", []), new["devices"])
            write_json(BEFORE_FILE, {"config": self.cfg, "tags": self.tag_data()})
            gone = {d["ref"] for d in self.cfg["devices"] if d["src"] == "tag"} - {d["ref"] for d in new["devices"]}
            for ref, data in files.items():
                write_json(self.tag_file(ref), data)
            family_changed = self.apply(new)
            for ref in gone:
                try:
                    os.remove(self.tag_file(ref))
                except OSError:
                    pass
        self.settled(family_changed)
        return hints

    def op_backup(self, q):
        with self.lock:
            return {"backup": backup.make(self.cfg, self.tag_data(), VERSION, q.get("keys") is True)}

    def op_restore(self, q):
        try:
            cfg, tags = backup.opened(q.get("backup"))
        except ValueError as e:
            raise Bad(str(e)) from None
        hints = self.bring_back(cfg, tags)
        log("INFO", "Sicherung eingespielt")
        return {"hints": hints}

    def op_auto_restore(self, q):
        b = backup.read(BACKUP_DIR, q.get("name"))
        if not b:
            raise Bad("Backup nicht gefunden oder beschädigt, es wurde nichts verändert")
        hints = self.bring_back(*b)
        log("INFO", "Backup %s zurückgeholt" % q["name"])
        return {"hints": hints}

    def op_auto_clear(self, q):
        try:
            backup.clear(BACKUP_DIR)
        except OSError:
            raise Bad("Backup nicht löschbar") from None
        return {}

    def op_restore_undo(self, q):
        b = self.before()
        if not b:
            raise Bad("Frühere Einstellungen nicht gefunden")
        hints = self.bring_back(b["config"], b["tags"])
        os.remove(BEFORE_FILE)
        log("INFO", "Einspielen rückgängig gemacht")
        return {"hints": hints}

    def op_tag_import(self, q):
        import base64
        if not tagmod.installed():
            raise Bad("Der Teil für Tags ist nicht installiert (Einstellungen → Einrichtung)")
        try:
            raw = base64.b64decode(str(q.get("data") or ""), validate=True)
        except ValueError:
            raise Bad("Datei nicht lesbar") from None
        try:
            items = tagmod.parse(raw, text_in(q, "name", 40))
        except ValueError as e:
            raise Bad(str(e)) from None
        with self.lock:
            if len(self.cfg["devices"]) + len(items) > 40:
                raise Bad("Höchstens 40 Geräte")
            old = [read_json(self.tag_file(d["ref"]), {}) for d in self.cfg["devices"] if d["src"] == "tag"]
            same = lambda a, b: any(a.get(k) and a.get(k) == b.get(k) for k in ("master_key", "private_keys"))  # noqa: E731
            items = [i for i in items if not any(same(i[1], o) for o in old)]
            if not items:
                raise Bad("Dieser Tag ist schon eingetragen")
            for name, data in items:
                name = text_in({"n": name}, "n", 40) or "Tag"
                key, ref = slug(name, {x["key"] for x in self.cfg["devices"]}), "t" + os.urandom(6).hex()
                write_json(self.tag_file(ref), data)
                self.cfg["devices"].append({"key": key, "name": name, "src": "tag", "ref": ref, "match": [], "person": text_in(q, "person", 40), "enabled": True})
            self.save()
        self.tag_wake.set()
        return {"count": len(items)}

    def op_tag_login(self, q):
        if not tagmod.installed():
            raise Bad("Der Teil für Tags ist nicht installiert (Einstellungen → Einrichtung)")
        user, pw = self.credentials(q)
        with self.tag_lock:
            try:
                ways = self.tags.login(user, pw)
            except NeedLogin as e:
                self.set_auth("login", str(e), tags=True, quiet=True)
                raise
            self.set_auth("code" if ways else "ok", tags=True, quiet=True)
            if ways:
                self.tag_auth["ways"] = ways
        if not ways:
            self.tag_wake.set()
        return {}

    def op_tag_request(self, q):
        with self.tag_lock:
            self.tags.request(int(num_in(q, "way", 0, 20, "Weg")))
        return {}

    def op_tag_code(self, q):
        code = re.sub(r"\s", "", text_in(q, "code", 20))
        if not re.fullmatch(r"\d{6}", code):
            raise Bad("Der Code hat 6 Ziffern")
        with self.tag_lock:
            self.tags.code(int(num_in(q, "way", 0, 20, "Weg")), code)
            self.set_auth("ok", tags=True)
        self.tag_wake.set()
        return {}

    def op_tag_logout(self, q):
        with self.tag_lock:
            self.tags.logout()
            self.set_auth("none", tags=True, quiet=True)
        self.tag_error = ""
        return {}

    def op_template(self, q):
        return {"xml": template(self.cfg, q.get("kind"), text_in(q, "base"))}

    # -------------------------------------------------------------- run

    def serve(self):
        try:
            os.remove(SOCKET)
        except OSError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(SOCKET)
        os.chmod(SOCKET, 0o600)
        s.listen(16)

        def answer(c):
            with c:
                try:
                    c.settimeout(10)
                    with c.makefile("rb") as f:
                        q = json.loads(f.readline(2 * 1024 * 1024))
                    c.settimeout(30)
                    c.sendall(json.dumps(self.handle(q if isinstance(q, dict) else {}), ensure_ascii=False).encode() + b"\n")
                except (OSError, ValueError):
                    pass
        while self.running:
            try:
                c = s.accept()[0]
            except OSError:
                time.sleep(0.5)
                continue
            threading.Thread(target=answer, args=(c,), daemon=True).start()

    def run(self):
        os.makedirs(RAMDIR, mode=0o700, exist_ok=True)
        log("INFO", "Dienst gestartet (Version %s, %d Gerät(e), %d Zone(n))" % (VERSION, len(self.cfg["devices"]), len(self.cfg["zones"])))
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *a: setattr(self, "running", False))
        self.start_mqtt()
        for t in (self.serve, self.cloud_loop, self.tag_loop, self.address_loop):
            threading.Thread(target=t, daemon=True).start()
        n = 0
        while self.running:
            if n % 20 == 0:
                self.counter = (self.counter + 1) % 1000
                if self.mqtt:
                    self.mqtt.publish("service/counter", self.counter, retain=False)
                self.publish()                               # the age of the positions grows
                try:
                    with open(HEARTBEAT, "w") as f:
                        f.write(str(int(time.time())))
                except OSError as e:
                    log("ERROR", "Lebenszeichen nicht schreibbar: %s" % e)
            n += 1
            time.sleep(0.5)
        self.wake.set()
        self.tag_wake.set()
        self.save_state()
        if self.mqtt:
            self.mqtt.stop()
        log("INFO", "Dienst beendet")


# ------------------------------------------------------------------ Loxone templates

def template(cfg, kind, base=""):
    q = lambda s: quoteattr(str(s), {'"': "&quot;"})  # noqa: E731
    x, note = ['<?xml version="1.0" encoding="utf-8"?>'], q("LoxBerry Plugin Wo ist?")
    devices = [d for d in cfg["devices"] if d["enabled"]]
    if kind == "out":
        x.append('<VirtualOut Title="Wo ist?" Comment=%s Address=%s CmdInit="" CloseAfterSend="true" CmdSep="">' % (note, q(base)))
        rows = [("Positionen abfragen", "refresh", "")] + [("%s Ton abspielen" % d["name"], "sound", d["key"]) for d in devices if d["src"] == "icloud"]
        for title, do, key in rows:
            x.append('\t<VirtualOutCmd Title=%s Comment="" CmdOnMethod="GET" CmdOn=%s CmdOnHTTP="" CmdOnPost="" CmdOffMethod="GET" CmdOff="" CmdOffHTTP="" CmdOffPost="" Analog="false" Repeat="0" RepeatRate="0"/>'
                     % (q(title), q("/plugins/%s/trigger.php?key=%s&do=%s%s" % (FOLDER, cfg["trigger_key"], do, "&device=" + key if key else ""))))
        return "\r\n".join(x + ["</VirtualOut>", ""])
    port, mqtt = cfg["udp"]["port"], kind == "mqtt"
    if mqtt:
        port = ((read_json(os.path.join(LBHOME, "config", "system", "mqttgateway.json"), {}) or {}).get("Main") or {}).get("udpport") or 11883
    x.append('<VirtualInUdp Title=%s Comment=%s Address="" Port=%s>' % (q("Wo ist?" + (" MQTT" if mqtt else "")), note, q(port)))
    rows = [("%s %s" % (d["name"], t), d["key"], k) for d in devices for k, t in LABELS.items() if (cfg["coords"] or k not in ("lat", "lon")) and not (d["src"] == "tag" and k in ("charging", "online"))]
    if cfg["presence"]:
        rows = [("%s anwesend" % r["name"], "presence", r["key"]) for r in cfg["presence"]] + [("Jemand zu Hause", "presence", "anyone")] + rows
    for title, a, b in rows + [("Wo ist? Anmeldung nötig", "service", "login"), ("Wo ist? Fehler", "service", "error")]:
        check = "MQTT:\\i%s/%s/%s=\\i\\v" % (cfg["mqtt"]["prefix"], a, b) if mqtt else "%s %s=\\v" % (a, b)
        x.append('\t<VirtualInUdpCmd Title=%s Comment="" Address="" Check=%s Signed="true" Analog="true" SourceValLow="0" DestValLow="0" SourceValHigh="100" DestValHigh="100" DefVal="0" MinVal="-2147483648" MaxVal="2147483647"/>' % (q(title), q(check)))
    return "\r\n".join(x + ["</VirtualInUdp>", ""])


# ------------------------------------------------------------------ setup

def setup():
    if sys.version_info < (3, 10):
        print("<FAIL> Das Plugin braucht Python 3.10 oder neuer (LoxBerry mit Debian 12 oder 13), vorhanden ist %s" % sys.version.split()[0])
        return 2
    if sys.maxsize < 2 ** 32:
        print("<FAIL> Das Plugin braucht ein 64-Bit-System. Für 32 Bit gibt es die nötigen Bibliotheken nicht")
        return 2
    os.makedirs(DATADIR, exist_ok=True)
    env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONUTF8="1")
    if subprocess.run([VENV_PY, "-m", "pip", "--version"], capture_output=True).returncode if os.path.exists(VENV_PY) else True:
        print("<INFO> Umgebung anlegen …", flush=True)
        shutil.rmtree(VENV, ignore_errors=True)
        if subprocess.run([sys.executable, "-m", "venv", VENV], env=env).returncode:
            print("<FAIL> Umgebung nicht anlegbar (Paket python3-venv?)")
            return 1

    def load(what, req, test):
        print("<INFO> %s laden …" % what, flush=True)
        return not subprocess.run(["nice", "-n", "15", VENV_PY, "-m", "pip", "install", "-q", "--no-cache-dir", "--only-binary=:all:", "-r", os.path.join(BINDIR, req)], env=env).returncode \
            and not subprocess.run([VENV_PY, "-c", test], env=env).returncode
    if not load("Zugang zu iCloud", "requirements.txt", "import pyicloud, paho.mqtt.client"):
        print("<FAIL> Zugang zu iCloud nicht installierbar. Gibt es eine Internetverbindung?")
        return 1
    print("<OK> Apple-Geräte sind bereit")
    if load("Teil für Tags", "requirements-tags.txt", "import findmy, pyicloud"):
        print("<OK> Tags sind bereit")
    else:
        print("<WARNING> Der Teil für Tags fehlt. iPhone, Watch und Co. funktionieren trotzdem")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("daemon", "setup"))
    if ap.parse_args().action == "setup":
        return setup()
    os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"      # pyicloud must not look for passwords elsewhere
    os.makedirs(DATADIR, exist_ok=True)
    Service().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
