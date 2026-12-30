#!/usr/bin/env python3
"""Wo ist? - positions of the own Apple devices and tags for Loxone.

Service (runs in the environment data/plugins/woist/venv):  woist.py daemon
Creates that environment (system python):                   woist.py setup

The web pages talk to the service over a unix socket (one JSON line there, one back), so a password never lies in a file on its way.
Only the service writes settings.
"""
import argparse
import datetime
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
from urllib.parse import urlsplit
from xml.sax.saxutils import quoteattr

BINDIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BINDIR)
import address  # noqa: E402
import backup  # noqa: E402
import geo  # noqa: E402
import handover  # noqa: E402
import journal  # noqa: E402
import places  # noqa: E402
import presence  # noqa: E402
import projekt  # noqa: E402
import tags as tagmod  # noqa: E402
import udp  # noqa: E402
import wifi  # noqa: E402
from cloud import Cloud, NeedCode, NeedLogin, Temporary  # noqa: E402

VERSION = "0.6.4"
ZONES_MAX = 50                                                  # the same number is in ui.js
FOLDER = os.path.basename(BINDIR)
LBHOME = os.environ.get("LBHOMEDIR") or os.path.abspath(os.path.join(BINDIR, "..", "..", ".."))
CFG_FILE = os.path.join(LBHOME, "config", "plugins", FOLDER, "woist.json")
DATADIR = os.path.join(LBHOME, "data", "plugins", FOLDER)
LOGDIR = os.path.join(LBHOME, "log", "plugins", FOLDER)
RAMDIR = os.path.join("/dev/shm", FOLDER) if os.path.isdir("/dev/shm") else LOGDIR
GENERAL_JSON = os.path.join(LBHOME, "config", "system", "general.json")
HANDOVER = os.path.join(RAMDIR, "handover")
LOG_FILE, HEARTBEAT, SOCKET = os.path.join(LOGDIR, "woist.log"), os.path.join(RAMDIR, "heartbeat"), os.path.join(RAMDIR, "woist.sock")
STATE_FILE, ACCOUNT_FILE = os.path.join(DATADIR, "state.json"), os.path.join(DATADIR, "account.json")
SESSION_DIR, TAG_DIR = os.path.join(DATADIR, "session"), os.path.join(DATADIR, "tags")
PLACES_FILE = os.path.join(DATADIR, "places.json")
JOURNAL_FILE = os.path.join(DATADIR, "journal.json")
BACKUP_DIR, BEFORE_FILE = DATADIR + ".backup", os.path.join(DATADIR, "before_restore.json")
VENV = os.path.join(DATADIR, "venv")
VENV_PY = os.path.join(VENV, "bin", "python")

FULL_S = 300                 # everything is sent again this often
PULSE_S = 2                    # length of the impulse for arrived and left
COMING_S = 300               # pause while somebody is on the way home, so that the arrival time is of use
SETTLE_S = 20                # the devices need a moment to answer a request for their position
REFRESH_PAUSE_S, SOUND_PAUSE_S = 60, 10
MAX_BACKOFF = 6
TRACK_S, TRACK_MIN, TRACK_KEEP_S = 120, (30, 60, 120, 240), 86400        # following a device: pause, choices, how long its way is kept
OLD_S = 7 * 86400              # silent for so long: an old device, if there is a newer one
WIFI_POLL_S = 1200            # an iPhone that left the network causes a query at most this often
TRAIL_ACC_M = 500
FIELDS = ("home", "zone", "distance", "battery", "charging", "battery_low", "wifi", "accuracy", "age", "online", "zone_name", "name", "lat", "lon")
LABELS = {"home": "zu Hause", "zone": "Zone-Nr. (0 = unterwegs, -1 = unbekannt)", "distance": "Entfernung in km", "battery": "Akku in %", "charging": "lädt", "battery_low": "Akku-Warnung", "wifi": "im WLAN",
          "accuracy": "Genauigkeit in m", "age": "Alter der Position in min", "online": "erreichbar", "lat": "Breitengrad", "lon": "Längengrad"}
DEFAULTS = {
    "interval": 10, "locate": True, "family": False, "coords": False, "address": False, "places": True, "tag_interval": 30, "trigger_key": "", "silent_h": 3, "empty": 10, "journal": 30,
    "saver": {"enabled": True, "home": 30, "night": 60, "from": "23:00", "to": "06:00"},
    "battery": {"enabled": True, "below": 20, "from": "20:00", "to": "23:00"},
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
        c.subscribe([(self.prefix + "/+/cmd/+", 1), (self.prefix + "/presence/+/cmd/+", 1)])
        log("INFO", "MQTT verbunden")
        self.on_connect_cb()

    def _on_disconnect(self, c, userdata, flags, reason, props):
        if self.connected:
            log("WARNING", "MQTT getrennt (%s)" % reason)
        self.connected = False

    def _on_message(self, c, userdata, msg):
        part = msg.topic[len(self.prefix) + 1:].split("/")
        person = len(part) == 4 and part[0] == "presence"
        part = part[1:] if person else part
        if len(part) != 3 or part[1] != "cmd" or msg.retain or msg.payload.strip() in (b"", b"0"):
            return                                           # a retained or "0" command is no command
        threading.Thread(target=self.on_command, args=(part[0], part[2], person), daemon=True).start()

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


def model(dev):
    """iPhone, Apple, iPad ...: first word of the model"""
    return (str((dev.get("match") or ["", ""])[1]).split() or [""])[0]


def carried(dev):
    return dev["src"] == "icloud" and (model(dev) == "iPhone" or "Watch" in str((dev.get("match") or ["", ""])[1]))


def now_within(c):
    t = time.localtime()
    return presence.within(t.tm_hour * 60 + t.tm_min, c["from"], c["to"])


class Service:
    def __init__(self, cloud=None, tags=None):
        self.cfg = load_config()
        for d in self.cfg["devices"]:
            if isinstance(d.get("wifi"), dict):              # version 0.4.0 kept the IP address
                d["wifi"] = [d["wifi"]["mac"]] if d["wifi"].get("mac") else []
        if not self.cfg["trigger_key"]:
            self.cfg["trigger_key"] = os.urandom(12).hex()
            write_json(CFG_FILE, self.cfg)
        self.cloud, self.tags = cloud or Cloud(SESSION_DIR), tags or tagmod.Tags(TAG_DIR)
        if hasattr(self.tags, "forget_password"):
            self.tags.forget_password()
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
        if "password" in self.account:                        # up to version 0.5.1 it could be stored
            self.account = {"user": self.account.get("user", "")}
            write_json(ACCOUNT_FILE, self.account)
        self.lock, self.cloud_lock, self.tag_lock = threading.RLock(), threading.Lock(), threading.Lock()
        self.wake, self.tag_wake = threading.Event(), threading.Event()
        self.running, self.fails, self.tag_fails, self.asked, self.sounded = True, 0, 0, 0, {}
        self.mqtt, self.sent, self.full_ts, self.udp_error, self.counter = None, {}, 0, "", 0
        self.wifi_wake, self.wifi_polled, self.wifi_error, self.swept, self.find_lock = threading.Event(), 0, "", 0, threading.Lock()
        self.wifi_ip = st["wifi_ip"] if isinstance(st.get("wifi_ip"), dict) else {}         # where each hardware address was last
        self.places = [p for p in read_json(PLACES_FILE, []) or [] if isinstance(p, dict)]
        self.journal = [r for r in read_json(JOURNAL_FILE, []) or [] if isinstance(r, dict)]
        self.at, self.pulses = st["at"] if isinstance(st.get("at"), dict) else {}, set()        # zone of each person, impulses that are on
        self.house = st["house"] if isinstance(st.get("house"), dict) else {}                  # did the last one leave?
        self.projects, self.project_lock = {}, threading.Lock()
        self.pending = None                                   # account of a sign-in that still waits for its code
        self.secret, self.trying, self.keep = None, None, False      # password: only here in memory, to renew the session; that of a sign-in under way; hand it over

    # -------------------------------------------------------------- state

    def save_state(self):
        with self.lock:
            write_json(STATE_FILE, {"auth": self.auth, "tag_auth": self.tag_auth, "devices": self.state, "presence": self.present, "at": self.at, "house": self.house, "wifi_ip": self.wifi_ip})

    def set_auth(self, state, text="", tags=False, quiet=False):
        with self.lock:
            a = self.tag_auth if tags else self.auth
            was = a["state"]
            a.clear()
            a.update(state=state, text=text)
            if not tags and state in ("login", "none"):
                self.secret = self.trying = None             # refused or signed out: of no more use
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
                new = loc["ts"] > (s.get("loc") or {}).get("ts", 0)
                s["loc"] = loc
                if loc["ts"] > s.get("wifi_ts", 0):          # a position from before the arrival in the WLAN says nothing any more
                    s["zone"] = geo.decide(s.get("zone", geo.UNKNOWN), loc, self.cfg["zones"])
                if new:
                    self.keep_way(s, loc)
                    self.keep_place(dev, s, loc)

    def keep_way(self, s, loc):
        """distances of the last hour, to notice somebody coming home, and the way of a device that is being followed"""
        zones, t = self.cfg["zones"], s.get("track")
        if not zones or s["zone"] == zones[0]["id"] or self.in_wifi(s):
            self.arrive(s, loc["ts"])
        elif loc["acc"] <= TRAIL_ACC_M:
            span = max(2700, 150 * self.away_pause())
            s["trail"] = [x for x in s.get("trail", []) if loc["ts"] - x[0] <= span][-60:] + [[loc["ts"], round(geo.distance(loc["lat"], loc["lon"], zones[0]["lat"], zones[0]["lon"]))]]
        if t and loc["ts"] <= t["until"]:
            t["points"].append([loc["ts"], loc["lat"], loc["lon"], loc["acc"]])

    @staticmethod
    def arrive(s, ts):
        """at home: the way there is forgotten, only how long it took from which distance stays"""
        trail = s.pop("trail", None)
        if trail:
            trips = presence.learn(trail, ts, s.get("trips", []))
            if trips:
                s["trips"] = trips

    def keep_place(self, dev, s, loc):
        """stays outside the zones, to suggest places that are visited again and again"""
        if not self.cfg["places"] or not carried(dev) or loc["acc"] > places.ACC_M or not self.cfg["zones"]:
            return
        if self.in_wifi(s) or places.in_zone(loc, self.cfg["zones"]):
            s.pop("stay", None)
            return
        s["stay"] = places.stay(s.get("stay"), loc)
        t = time.localtime(loc["ts"])
        if places.add(self.places, s["stay"], datetime.date(t.tm_year, t.tm_mon, t.tm_mday).toordinal()):
            self.save_places()

    def save_places(self):
        self.places = places.tidy(self.places, datetime.date.today().toordinal())
        write_json(PLACES_FILE, self.places)

    def op_place_skip(self, q):
        with self.lock:
            p = next((x for x in self.places if x["id"] == q.get("id")), None)
            if not p:
                raise Bad("Ort nicht gefunden")
            p["skip"] = True
            self.save_places()
        return {}

    def away_pause(self):
        """minutes between two queries while somebody is out"""
        c = self.cfg["saver"]
        return max(self.cfg["interval"], c["night"]) if c["enabled"] and now_within(c) else self.cfg["interval"]

    @staticmethod
    def in_wifi(s):
        return time.time() - s.get("wifi_ts", 0) < wifi.HOLD_S

    def longest(self):
        """longest planned pause between two queries in minutes"""
        c = self.cfg
        return max([c["interval"]] + ([c["saver"]["home"], c["saver"]["night"]] if c["saver"]["enabled"] else []))

    def mark_silent(self, src):
        """devices that have not reported for hours no longer count for the presence. Only judged after a successful query,
        so a failure of Apple never turns anybody into away"""
        with self.lock:
            limit = 60 * max(self.cfg["silent_h"] * 60, 2 * (self.longest() if src == "icloud" else self.cfg["tag_interval"]) + 15)
            for d in self.cfg["devices"]:
                s = self.state.get(d["key"])
                if s is not None and d["src"] == src:
                    s["silent"] = bool(self.cfg["silent_h"]) and time.time() - max((s.get("loc") or {}).get("ts", 0), s.get("wifi_ts", 0)) > limit

    def values(self, dev):
        """what is sent for a device; only what is known"""
        s = self.state.get(dev["key"]) or {}
        out = {"name": dev["name"], "zone": s.get("zone", geo.UNKNOWN)}
        here = bool(dev.get("wifi")) and self.in_wifi(s)
        if dev.get("wifi"):
            out["wifi"] = int(here)
            if here and self.cfg["zones"]:                   # the WLAN is quicker than the position
                out["zone"] = self.cfg["zones"][0]["id"]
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
                out["distance"] = 0.0 if here or out.get("home") and s.get("wifi_ts", 0) >= loc["ts"] else round(geo.distance(loc["lat"], loc["lon"], z["lat"], z["lon"]) / 1000, 2)
            if self.cfg["coords"]:
                out["lat"], out["lon"] = round(loc["lat"], 6), round(loc["lon"], 6)
        b = self.cfg["battery"]
        if b["enabled"] and carried(dev) and "battery" in out:
            out["battery_low"] = int(out["battery"] < b["below"] and not out.get("charging") and out.get("home") == 1 and out.get("online") == 1 and not s.get("silent") and now_within(b))
        return out

    def presences(self):
        """answer of every link. As long as the devices leave it open, the last answer stays"""
        with self.lock:
            home = {d["key"]: self.values(d).get("home") for d in self.cfg["devices"] if d["enabled"] and not (self.state.get(d["key"]) or {}).get("silent")}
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

    def moves(self, there):
        """notices who came or went: an impulse for Loxone and an entry in the journal"""
        zones = [(z["id"], z["name"]) for z in self.cfg["zones"]]
        now = {d["key"]: self.values(d)["zone"] for d in self.cfg["devices"] if d["enabled"] and not (self.state.get(d["key"]) or {}).get("silent")}
        was, new = dict(self.at), []
        for r in self.cfg["presence"]:
            k = r["key"]
            if zones and k in there:
                z = journal.place(dict(r, at=[now[d] for d in r["devices"] if d in now]), there[k], zones, was.get(k))
                if z is not None:
                    self.at[k] = z
                    new += [(k, *m) for m in journal.moves(was.get(k), z, dict(zones))]
        if self.at != was:
            self.save_state()
        if not new:
            return
        on = {"presence/%s/zone%d/%s" % (k, z, "arrived" if come else "left") for k, z, _, come in new}
        self.pulse(on)
        if self.cfg["journal"]:
            self.journal += [{"ts": int(time.time()), "who": k, "zone": z, "name": name, "come": come} for k, z, name, come in new]
            self.save_journal()

    def first_and_last(self, there):
        """impulse when the last one has left the house for a while, and when the first one comes back"""
        was = self.house
        self.house, event = presence.house(was, there.get("anyone"), int(time.time()), self.cfg["empty"] * 60)
        if self.house != was:
            self.save_state()
        if event:
            log("INFO", "Erster kommt" if event == "first" else "Letzter ist gegangen")
            self.pulse({"presence/anyone/" + event})

    def pulse(self, on):
        self.pulses |= on
        t = threading.Timer(PULSE_S, self.pulse_off, (on,))
        t.daemon = True
        t.start()

    def pulse_off(self, on):
        with self.lock:
            self.pulses -= on
        self.publish()

    def save_journal(self):
        self.journal = journal.tidy(self.journal, time.time(), self.cfg["journal"], {r["key"] for r in self.cfg["presence"]})
        write_json(JOURNAL_FILE, self.journal)

    def op_journal(self, q):
        with self.lock:
            rows = journal.tidy(self.journal, time.time(), self.cfg["journal"], {r["key"] for r in self.cfg["presence"]})
            return {"days": self.cfg["journal"], "rows": rows[::-1]}

    def op_journal_clear(self, q):
        with self.lock:
            self.journal = []
            self.save_journal()
        return {}

    def etas(self):
        """minutes until the arrival at home: {link: 0 at home, NOT_COMING not on the way}, "anyone": the next one"""
        with self.lock:
            now, there, fresh, on = time.time(), self.presences(), max(1200, 90 * self.away_pause()), {d["key"] for d in self.cfg["devices"] if d["enabled"]}
            out = {}
            for r in self.cfg["presence"]:
                if r["key"] in there:
                    ways = [s for s in (self.state.get(k) or {} for k in r["devices"] if k in on) if s.get("trail") and not s.get("silent")]
                    # the device with the latest position knows best, a watch often lags behind
                    ways = sorted((-s["trail"][-1][0], m) for s in ways for m in [presence.eta(s["trail"], now, fresh, s.get("trips", []))] if m < presence.NOT_COMING)
                    out[r["key"]] = 0 if there[r["key"]] else ways[0][1] if ways else presence.NOT_COMING
            if "anyone" in there:
                out["anyone"] = min(out.values())
            return out

    def comings(self):
        """who is on the way home: {link: 1 or 0}"""
        return {k: int(0 < v < presence.NOT_COMING) for k, v in self.etas().items() if k != "anyone"}

    def all_home(self):
        with self.lock:
            if self.cfg["presence"]:
                there = self.presences()
                return all(there.get(r["key"]) == 1 for r in self.cfg["presence"])
            home = [self.values(d).get("home") for d in self.cfg["devices"] if d["enabled"] and carried(d) and not (self.state.get(d["key"]) or {}).get("silent")]
            return bool(home) and all(h == 1 for h in home)

    def pause(self):
        """seconds until the next query of the Apple devices"""
        with self.lock:
            base, c = self.cfg["interval"] * 60, self.cfg["saver"]
            if self.fails:
                return base * min(MAX_BACKOFF, 1 + self.fails)
            if self.followed():
                return TRACK_S
            soon = min([m for m in self.etas().values() if m] + [presence.NOT_COMING])
            if soon < presence.NOT_COMING:
                return min(base, TRACK_S if soon <= 10 else COMING_S)
            if c["enabled"] and now_within(c):
                return max(base, c["night"] * 60)
            return max(base, c["home"] * 60) if c["enabled"] and self.all_home() else base

    # -------------------------------------------------------------- following a device for a while

    def followed(self):
        return any(s.get("track") and s["track"]["until"] > time.time() for s in self.state.values())

    def drop_ways(self):
        """the way of a device is deleted a day after the end"""
        with self.lock:
            old = [s for s in self.state.values() if s.get("track") and s["track"]["until"] + TRACK_KEEP_S < time.time()]
            for s in old:
                del s["track"]
            if old:
                self.save_state()

    def op_track(self, q):
        with self.lock:
            d = next((x for x in self.cfg["devices"] if x["key"] == q.get("key") and x["enabled"] and x["src"] == "icloud"), None)
            if not d:
                raise Bad("Dieses Gerät lässt sich nicht verfolgen")
            s, now = self.state.setdefault(d["key"], {"zone": geo.UNKNOWN}), int(time.time())
            if q.get("minutes") == 0:
                if s.get("track"):
                    s["track"]["until"] = min(s["track"]["until"], now)
                text = "Tracking beendet"
            else:
                if type(q.get("minutes")) is not int or q["minutes"] not in TRACK_MIN:
                    raise Bad("Unbekannte Dauer")
                if self.auth["state"] != "ok":
                    raise NeedLogin("Bitte melde dich an")
                loc = s.get("loc")
                s["track"] = {"from": now, "until": now + q["minutes"] * 60, "points": [[loc["ts"], loc["lat"], loc["lon"], loc["acc"]]] if loc else []}
                text = "Tracking läuft"
            self.save_state()
        log("INFO", "%s: %s" % (d["key"], text))
        self.wake.set()
        return {"text": text}

    def op_track_clear(self, q):
        with self.lock:
            (self.state.get(text_in(q, "key")) or {}).pop("track", None)
            self.save_state()
        return {}

    def publish(self, full=False):
        with self.lock:
            full = full or time.time() - self.full_ts >= FULL_S
            if full:
                self.full_ts = time.time()
            out = {}
            for d in self.cfg["devices"]:
                if d["enabled"]:
                    out.update(("%s/%s" % (d["key"], k), v) for k, v in self.values(d).items())
            there = self.presences()
            self.moves(there)
            self.first_and_last(there)
            out.update(("presence/" + k, v) for k, v in there.items())
            out.update((t, int(t in self.pulses)) for r in self.cfg["presence"] for z in self.cfg["zones"] for w in ("arrived", "left") for t in ["presence/%s/zone%d/%s" % (r["key"], z["id"], w)])
            out.update(("presence/%s/coming" % k, v) for k, v in self.comings().items())
            out.update(("presence/%s/eta" % k, v) for k, v in self.etas().items())
            if self.cfg["presence"]:
                out.update((t, int(t in self.pulses)) for t in ("presence/anyone/first", "presence/anyone/last"))
            out["service/login"] = int(self.auth["state"] in ("login", "code") or self.tag_auth["state"] in ("login", "code"))
            out["service/error"] = int(bool(self.error or self.tag_error))
            new = {k: v for k, v in out.items() if full or self.sent.get(k) != v}
            self.sent = out
            c, m = self.cfg["udp"], self.mqtt
        if m:
            for k, v in new.items():
                m.publish(k, v, not re.search(r"/zone\d+/|^presence/anyone/(first|last)$", k))        # an impulse must not come again from the broker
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
            if not locate:                                   # otherwise the answers of the devices are still on their way
                self.mark_silent("icloud")
            self.save_state()
        self.publish()
        return True

    def cloud_loop(self):
        if self.auth["state"] == "ok":
            with self.cloud_lock:
                try:
                    self.cloud.start(self.account.get("user", ""), self.secret, self.cfg["family"])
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
            start = time.monotonic()                         # the pause may change meanwhile: somebody leaves, the night ends
            while self.running and time.monotonic() - start < self.pause() and not self.wake.wait(min(20, self.pause())):
                pass

    # -------------------------------------------------------------- WLAN

    def look_wifi(self):
        """devices with a known hardware address in the home network. One that has two of them counts once: any of them will do"""
        with self.lock:
            todo = {d["key"]: list(d["wifi"]) for d in self.cfg["devices"] if d["enabled"] and d.get("wifi")}
            missing = any(not self.in_wifi(self.state.get(k) or {}) for k in todo)
            ips = {self.wifi_ip[m] for ms in todo.values() for m in ms if m in self.wifi_ip}
        if not todo:
            return
        if missing and time.time() - self.swept >= wifi.SWEEP_S:                # the router may have given it another IP address
            self.swept = time.time()
            ips |= set(wifi.network())
        there, now, left = wifi.look(sorted(ips)), time.time(), False
        with self.lock:
            for d in self.cfg["devices"]:
                if not d["enabled"] or not d.get("wifi") or d["wifi"] != todo.get(d["key"]):
                    continue
                s, hit = self.state.setdefault(d["key"], {"zone": geo.UNKNOWN}), [m for m in d["wifi"] if m in there]
                self.wifi_ip.update((m, there[m]) for m in hit)
                if hit:
                    came = not self.in_wifi(s)
                    s["wifi_ts"], s["silent"], s["wifi_on"] = int(now), False, True
                    self.arrive(s, int(now))
                    s.pop("stay", None)
                    if self.cfg["zones"]:
                        s["zone"] = self.cfg["zones"][0]["id"]
                    if came:
                        self.save_state()
                elif s.get("wifi_on") and not self.in_wifi(s):
                    s["wifi_on"] = False
                    left = True
        if left and now - max(self.polled, self.wifi_polled) >= WIFI_POLL_S and not (self.cfg["saver"]["enabled"] and now_within(self.cfg["saver"])):
            self.wifi_polled, self.asked = now, 1            # gone, or only asleep? The position tells
            self.wake.set()
        self.publish()

    def op_wifi_find(self, q):
        """phones in the home network, to choose from. "from" is the address of the device that shows the page"""
        if not self.find_lock.acquire(blocking=False):
            raise Bad("Die Suche läuft schon")
        try:
            there = wifi.look(wifi.network())
            phones, viewer = wifi.phones(sorted(there.values())), text_in(q, "from", 45)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise Bad("Das Heimnetz lässt sich nicht durchsuchen") from None
        finally:
            self.find_lock.release()
        with self.lock:
            used = {m: d["name"] for d in self.cfg["devices"] for m in d.get("wifi") or ()}
            rows = [{"mac": m, "ip": ip, "phone": ip in phones, "viewer": ip == viewer, "used": used.get(m, "")} for m, ip in there.items() if ip in phones or ip == viewer or m in used or wifi.private(m)]
        return {"rows": sorted(rows, key=lambda r: (not r["viewer"], not r["phone"], tuple(int(x) for x in r["ip"].split("."))))}

    def wifi_loop(self):
        while self.running:
            self.wifi_wake.clear()
            try:
                self.look_wifi()
                self.wifi_error = ""
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                if not self.wifi_error:
                    log("WARNING", "WLAN nicht abfragbar (%s)" % type(e).__name__)
                self.wifi_error = "WLAN nicht abfragbar"
            self.wifi_wake.wait(wifi.EVERY_S - wifi.ANSWER_S)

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
        with self.lock:
            new = [p for p in places.suggested(self.places, self.cfg["zones"]) if "addr" not in p] if self.cfg["address"] else []
        for p in new:
            if not self.running or not self.cfg["address"]:
                return
            found = address.lookup(p["lat"], p["lon"], places.ACC_M, VERSION)
            with self.lock:
                p["addr"] = found
                self.save_places()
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
            self.mark_silent("tag")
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

    def command(self, key, what, person=False):
        try:
            self.do(key, what, person)
        except (Bad, NeedLogin, NeedCode, Temporary) as e:
            log("WARNING", "Befehl %s für %s: %s" % (what, key, e))

    def phone_of(self, key):
        """the iPhone a person uses now: of several the one that is reachable and reported last"""
        r = next((x for x in self.cfg["presence"] if x["key"] == key), None)
        if not r:
            raise Bad("Person unbekannt")
        phones = [d for d in self.cfg["devices"] if d["enabled"] and d["src"] == "icloud" and model(d) == "iPhone"]
        mine = [d for d in phones if d["key"] in r["devices"]] or [d for d in phones if d.get("person") == r["name"]]
        if not mine:
            raise Bad("Für %s ist kein iPhone ausgewählt" % r["name"])
        st = lambda d: self.state.get(d["key"]) or {}  # noqa: E731
        return max(mine, key=lambda d: (bool(st(d).get("online")), max((st(d).get("loc") or {}).get("ts", 0), st(d).get("wifi_ts", 0))))["key"]

    def do(self, key, what, person=False):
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
        if person:
            key = self.phone_of(key)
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

    def replaced(self):
        """ids of old devices that are still in the Apple account: unreachable and without a position for a week, while the same person
        uses another one of that kind. iPhone and Watch are carried one at a time, with everything else the name has to be the same too"""
        now, home = time.time(), {d["ref"] for d in self.cfg["devices"] if d.get("wifi") and self.in_wifi(self.state.get(d["key"]) or {})}
        kind = lambda f: "Watch" if "Watch" in f["model"] else (f["model"].split() or [""])[0]  # noqa: E731
        fresh = lambda f: f["loc"] and now - f["loc"]["ts"] < OLD_S  # noqa: E731
        used = [f for f in self.found if f["id"] in home or fresh(f)]
        return {f["id"] for f in self.found if f["status"] != "online" and not fresh(f) and f["id"] not in home and kind(f)
                and any(kind(x) == kind(f) and (x["owner"], x["person"]) == (f["owner"], f["person"]) and (kind(f) in ("iPhone", "Watch") or x["name"] == f["name"]) for x in used)}

    def op_get(self, q):
        with self.lock:
            rows, old = [], self.replaced()
            for d in self.cfg["devices"]:
                s = self.state.get(d["key"]) or {}
                loc, near = s.get("loc"), []
                if loc and s.get("zone", geo.UNKNOWN) == geo.UNKNOWN:      # too coarse to say whether it is inside
                    near = sorted((m, z["name"]) for z in self.cfg["zones"] for m in [geo.distance(loc["lat"], loc["lon"], z["lat"], z["lon"])] if m - loc["acc"] <= z["radius"])
                rows.append({"near": near[0][1] if near else "", "address": (self.address_of(s) or "") if self.cfg["address"] else "", "key": d["key"], "name": d["name"], "src": d["src"], "person": d.get("person", ""), "enabled": d["enabled"], "match": d.get("match"), "values": self.values(d), "loc": s.get("loc"),
                             "silent": bool(s.get("silent")), "old": d["ref"] in old, "track": s.get("track"), "wifi": {"macs": d["wifi"], "seen": s.get("wifi_ts", 0)} if d.get("wifi") else None,
                             "sound": next((f["sound"] for f in self.found if f["id"] == d["ref"]), False)})
            known = {d["ref"] for d in self.cfg["devices"]}
            return {"now": int(time.time()), "version": VERSION, "config": {k: v for k, v in self.cfg.items() if k != "devices"}, "devices": rows,
                    "present": self.presences(), "at": self.at, "coming": self.comings(), "eta": self.etas(), "pause": self.pause() // 60, "all_home": self.all_home(), "wifi_error": self.wifi_error,
                    "places": [{"id": p["id"], "lat": p["lat"], "lon": p["lon"], "days": len(p["days"]), "ago": datetime.date.today().toordinal() - max(p["days"]), "address": p.get("addr", "") if self.cfg["address"] else ""} for p in places.suggested(self.places, self.cfg["zones"])] if self.cfg["places"] else [], "found": [{k: f[k] for k in ("id", "name", "model", "owner", "person", "status")} | {"located": bool(f["loc"]), "old": f["id"] in old} for f in self.found if f["id"] not in known],
                    "auth": dict(self.auth, user=self.account.get("user", ""), renew=bool(self.secret)), "error": self.error, "polled": self.polled,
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
        self.secret, self.trying = self.trying or self.secret, None
        write_json(ACCOUNT_FILE, self.account)
        self.error, self.fails = "", 0
        self.set_auth("ok")
        log("INFO", "Bei Apple angemeldet")
        self.wake.set()

    def op_login(self, q):
        user, pw = self.credentials(q)
        with self.cloud_lock:
            self.pending, self.trying, self.secret = {"user": user}, pw, None          # the password only stays in memory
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
        return {"text": self.do(text_in(q, "person") or text_in(q, "key"), "sound", bool(q.get("person")))}

    def op_trigger(self, q):
        """from the page without login (Loxone virtual output), protected by the key"""
        import hmac
        if not hmac.compare_digest(str(q.get("key") or "").encode(), self.cfg["trigger_key"].encode()):
            raise Bad("Schlüssel falsch")
        return {"text": self.do(text_in(q, "person") or text_in(q, "device"), text_in(q, "do"), bool(q.get("person")))}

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
            on, w = q.get("enabled") is True, d.get("wifi")
            if "wifi" in q:
                w = self.check_wifi(text_in(q, "wifi"), d, self.cfg["devices"])
            d["name"] = name
            if w != d.get("wifi"):
                d.pop("wifi", None)
                if w:
                    d["wifi"] = w
                else:
                    self.forget(d["key"], ("wifi",))
                self.swept = 0
                for k in ("wifi_ts", "wifi_on"):
                    (self.state.get(d["key"]) or {}).pop(k, None)
                self.wifi_wake.set()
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

    @staticmethod
    def check_wifi(text, dev, devices):
        """-> list of hardware addresses"""
        try:
            out = wifi.macs(text)
        except ValueError:
            raise Bad("WLAN: MAC-Adresse erwartet, zum Beispiel 02:11:22:33:44:55. Mehrere trennst du mit Beistrich, höchstens %d" % wifi.MOST) from None
        if out and not carried(dev):
            raise Bad("Das WLAN zählt nur bei iPhone und Watch")
        for x in devices:
            if x["key"] != dev["key"] and set(x.get("wifi") or ()) & set(out):
                raise Bad("Diese MAC-Adresse gehört schon zu %s" % x["name"])
        return out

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
        if not isinstance(rows, list) or len(rows) > ZONES_MAX:
            raise Bad("Höchstens %d Zonen" % ZONES_MAX)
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
        for k in ("locate", "family", "coords", "address", "places"):
            new[k] = q.get(k) is True
        new["silent_h"] = int(num_in(dict({"silent_h": new["silent_h"]}, **q), "silent_h", 0, 48, "Verstummte Geräte"))
        new["empty"] = int(num_in(dict({"empty": new["empty"]}, **q), "empty", 0, 120, "Wartezeit, bis das Haus leer ist"))
        new["journal"] = int(num_in(dict({"journal": new["journal"]}, **q), "journal", 0, 365, "Protokoll"))
        for k, nums in (("saver", (("home", 2, 240, "Abstand, wenn alle zu Hause sind"), ("night", 2, 240, "Abstand nachts"))), ("battery", (("below", 5, 80, "Akku-Warnung"),))):
            if isinstance(q.get(k), dict):
                c = dict(DEFAULTS[k], **q[k])
                new[k] = {"enabled": c["enabled"] is True, **{n: int(num_in(c, n, low, high, name)) for n, low, high, name in nums}}
                for n in ("from", "to"):
                    if not isinstance(c[n], str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", c[n]):
                        raise Bad("Uhrzeit fehlt oder ist nicht lesbar")
                    new[k][n] = c[n]
        m, u = q.get("mqtt"), q.get("udp")
        m, u = m if isinstance(m, dict) else {}, u if isinstance(u, dict) else {}
        prefix = text_in(m, "prefix", 40).strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", prefix):
            raise Bad("MQTT-Thema: nur Buchstaben, Ziffern, _ - und /")
        new["mqtt"], new["udp"] = {"enabled": m.get("enabled") is True, "prefix": prefix}, {"enabled": u.get("enabled") is True, "ms": text_in(u, "ms", 60) or "1", "port": int(num_in(u, "port", 1024, 65535, "UDP-Port"))}

    def port_used(self, new):
        """text when another plugin already uses the UDP port"""
        if not new["udp"]["enabled"] or new["udp"] == self.cfg["udp"]:
            return ""
        known = self.known_ports()
        hit = udp.conflicts(known, new["udp"]["port"], udp.resolve(udp.target_host(LBHOME, new["udp"]["ms"])))
        return "UDP-Port %d benutzt schon: %s. Frei ist %d" % (new["udp"]["port"], hit[0]["source"], udp.suggest(known, 7073)) if hit else ""

    def known_ports(self):
        return udp.with_projects(udp.known_ports(LBHOME, FOLDER), {e["ip"]: e for e in list(self.projects.values()) if e.get("datei")})

    def read_projects(self, refresh):
        """UDP inputs of the Loxone projects. At most once a minute; after a refusal only on request or a day later"""
        with self.project_lock:
            for nr, m in projekt.miniservers(read_json(GENERAL_JSON, {})).items():
                e, now = self.projects.get(nr) or {}, time.time()
                if e.get("base") != m["base"]:
                    e = {"base": m["base"], "ip": udp.resolve(urlsplit(m["base"]).hostname or "")}
                if refresh or now - e.get("ts", 0) >= (86400 if e.get("denied") else 60):
                    try:
                        e = dict(projekt.read(m, e), base=e["base"], ip=e["ip"], error="", denied=False)
                    except projekt.Denied:
                        e = dict(e, denied=True, error="Der Miniserver-Benutzer des LoxBerry darf das Projekt nicht lesen (braucht Vollzugriff)")
                    except projekt.LoxoneError as x:
                        e = dict(e, error=str(x))
                    e["ts"] = now
                self.projects[nr] = dict(e, name=m["name"])

    def op_udp_check(self, q):
        """ports in use on this LoxBerry and in the Miniserver, and a free one"""
        self.read_projects(q.get("refresh") is True)
        port, known = int(num_in(q, "port", 1, 65535, "UDP-Port")), self.known_ports()
        ip = udp.resolve(udp.target_host(LBHOME, text_in(q, "ms", 60) or "1"))
        return {"port": port, "conflicts": udp.conflicts(known, port, ip), "input": any(udp.own_input(k) and k["port"] == port for k in known), "suggest": udp.suggest(known, 7073), "reachable": bool(ip),
                "projects": [{"name": e["name"], "file": e.get("datei") or "", "count": len(e.get("ein") or []), "error": e.get("error") or ""} for e in self.projects.values()], "known": sorted(known, key=lambda k: (k["port"], k["source"]))}

    def op_save_transfer(self, q):
        """MQTT and UDP alone, everything else stays"""
        return self.op_save_settings(dict(self.cfg, mqtt=q.get("mqtt"), udp=q.get("udp")))

    def apply(self, new):
        """makes checked settings valid. Values that are no longer sent disappear from the broker"""
        with self.lock:
            old, now = self.cfg, {d["key"]: d["ref"] for d in new["devices"] if d["enabled"]}
            mqtt_changed, family_changed = new["mqtt"] != old["mqtt"], new["family"] != old["family"]
            for d in old["devices"]:
                stays = now.get(d["key"]) == d["ref"]
                self.forget(d["key"], FIELDS if mqtt_changed or not stays else (() if new["coords"] or not old["coords"] else ("lat", "lon")) + (() if new["battery"]["enabled"] else ("battery_low",)))
                if not stays:
                    self.state.pop(d["key"], None)
            for r in new["presence"]:
                r["devices"] = [k for k in r["devices"] if k in {d["key"] for d in new["devices"]}]
            gone = [r["key"] for r in old["presence"] if mqtt_changed or r["key"] not in {x["key"] for x in new["presence"]}]
            if old["presence"] and (mqtt_changed or not new["presence"]):
                gone.append("anyone")
            self.forget("presence", gone + [k + "/coming" for k in gone if k != "anyone"] + [k + "/eta" for k in gone])
            rule = lambda c: {r["key"]: (r["mode"], r["count"], r["devices"]) for r in c["presence"]}  # noqa: E731
            self.present = {k: v for k, v in self.present.items() if rule(old).get(k) == rule(new).get(k)}      # another rule starts afresh
            where = lambda c: [(z["id"], z["lat"], z["lon"], z["radius"]) for z in c["zones"]]  # noqa: E731
            self.at = {k: v for k, v in self.at.items() if rule(old).get(k) == rule(new).get(k) and where(old) == where(new)}        # neither is that an arrival
            if rule(old) != rule(new) or where(old)[:1] != where(new)[:1]:
                self.house = {}
            self.cfg = new
            self.save()
            if self.journal or os.path.exists(JOURNAL_FILE):
                self.save_journal()
            for s in self.state.values():
                if new["zones"] != old["zones"]:
                    s["zone"] = new["zones"][0]["id"] if new["zones"] and self.in_wifi(s) else geo.decide(geo.UNKNOWN, s["loc"], new["zones"]) if s.get("loc") else geo.UNKNOWN
                    s.pop("trail", None)                     # distances from another place
                    if [(z["lat"], z["lon"]) for z in new["zones"][:1]] != [(z["lat"], z["lon"]) for z in old["zones"][:1]]:
                        s.pop("trips", None)
                if not new["address"]:                       # switched off: the looked up addresses go too
                    s.pop("addr", None)
                if not new["places"]:
                    s.pop("stay", None)
            if not new["places"] and (self.places or os.path.exists(PLACES_FILE)):
                self.places = []
                self.save_places()
            if not new["address"]:
                for p in self.places:
                    p.pop("addr", None)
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
                self.cloud.start(self.account.get("user", ""), self.secret, self.cfg["family"])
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
            self.check_settings(dict({"mqtt": new["mqtt"], "udp": new["udp"]}, **q), new)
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
                w = d.get("wifi")
                w = [w.get("mac")] if isinstance(w, dict) else w
                if isinstance(w, list) and src == "icloud":
                    w = self.check_wifi(" ".join(x for x in w if isinstance(x, str)), row, new["devices"])
                    if w:
                        row["wifi"] = w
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

    def end_and_keep(self, *a):
        """update, restart or stopped in the web page: a new service may follow soon"""
        self.keep, self.running = True, False

    def hand_over(self):
        if self.keep and self.secret and self.auth["state"] == "ok":
            log("INFO", "Anmeldung an den neuen Dienst übergeben" if handover.give(HANDOVER, self.account.get("user", ""), self.secret) else "Anmeldung nicht übergeben, bitte im Plugin neu anmelden")

    def take_over(self):
        secret = handover.take(HANDOVER, self.account.get("user", ""))
        if self.auth["state"] != "ok" or not self.account.get("user"):
            return
        if secret:
            self.secret = secret
            log("INFO", "Anmeldung vom vorigen Dienst übernommen")
        elif not self.auth.get("told"):                      # once until the next sign-in, not at every start
            self.auth["told"] = True
            self.save_state()
            log("WARNING", "Nach dem Neustart fehlt das Passwort, bitte im Plugin neu anmelden")
            notify("Wo ist?: Nach einem Neustart kennt das Plugin dein Apple-Passwort nicht mehr. Öffne das Plugin und melde dich neu an. Bis Apple eine neue Anmeldung verlangt, kommen die Positionen noch einige Stunden weiter.")

    def run(self):
        os.makedirs(RAMDIR, mode=0o700, exist_ok=True)
        log("INFO", "Dienst gestartet (Version %s, %d Gerät(e), %d Zone(n))" % (VERSION, len(self.cfg["devices"]), len(self.cfg["zones"])))
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *a: setattr(self, "running", False))
        if hasattr(signal, "SIGUSR1"):
            signal.signal(signal.SIGUSR1, self.end_and_keep)
        self.take_over()
        self.start_mqtt()
        for t in (self.serve, self.cloud_loop, self.tag_loop, self.address_loop, self.wifi_loop):
            threading.Thread(target=t, daemon=True).start()
        n = 0
        while self.running:
            if n % 20 == 0:
                self.counter = (self.counter + 1) % 1000
                if self.mqtt:
                    self.mqtt.publish("service/counter", self.counter, retain=False)
                self.drop_ways()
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
        self.wifi_wake.set()
        self.save_state()
        if self.mqtt:
            self.mqtt.stop()
        self.hand_over()
        log("INFO", "Dienst beendet")


# ------------------------------------------------------------------ Loxone templates

def template(cfg, kind, base=""):
    q = lambda s: quoteattr(str(s), {'"': "&quot;"})  # noqa: E731
    x, note = ['<?xml version="1.0" encoding="utf-8"?>'], q("LoxBerry Plugin Wo ist?")
    devices = [d for d in cfg["devices"] if d["enabled"]]
    if kind == "out":
        x.append('<VirtualOut Title="Wo ist?" Comment=%s Address=%s CmdInit="" CloseAfterSend="true" CmdSep="">' % (note, q(base)))
        rows = [("Positionen abfragen", "refresh", "")] + [("%s Handy suchen" % r["name"], "sound", "&person=" + r["key"]) for r in cfg["presence"]] + [("%s Ton abspielen" % d["name"], "sound", "&device=" + d["key"]) for d in devices if d["src"] == "icloud"]
        for title, do, key in rows:
            x.append('\t<VirtualOutCmd Title=%s Comment="" CmdOnMethod="GET" CmdOn=%s CmdOnHTTP="" CmdOnPost="" CmdOffMethod="GET" CmdOff="" CmdOffHTTP="" CmdOffPost="" Analog="false" Repeat="0" RepeatRate="0"/>'
                     % (q(title), q("/plugins/%s/trigger.php?key=%s&do=%s%s" % (FOLDER, cfg["trigger_key"], do, key))))
        return "\r\n".join(x + ["</VirtualOut>", ""])
    port, mqtt = cfg["udp"]["port"], kind == "mqtt"
    if mqtt:
        port = ((read_json(os.path.join(LBHOME, "config", "system", "mqttgateway.json"), {}) or {}).get("Main") or {}).get("udpport") or 11883
    x.append('<VirtualInUdp Title=%s Comment=%s Address="" Port=%s>' % (q("Wo ist?" + (" MQTT" if mqtt else "")), note, q(port)))
    rows = [("%s %s" % (d["name"], t), d["key"], k) for d in devices for k, t in LABELS.items() if (cfg["coords"] or k not in ("lat", "lon")) and not (d["src"] == "tag" and k in ("charging", "online"))
            and (k != "wifi" or d.get("wifi")) and (k != "battery_low" or cfg["battery"]["enabled"] and carried(d))]
    if cfg["presence"]:
        rows = [("%s anwesend" % r["name"], "presence", r["key"]) for r in cfg["presence"]] + [("Jemand zu Hause", "presence", "anyone")] + [(t, "presence", "anyone" + ("/" if mqtt else " ") + k) for t, k in (("Letzter geht", "last"), ("Erster kommt", "first"), ("Nächste Ankunft in min", "eta"))] + [("%s Ankunft in min" % r["name"], "presence", r["key"] + ("/" if mqtt else " ") + "eta") for r in cfg["presence"]] + [("%s kommt heim" % r["name"], "presence", r["key"] + ("/" if mqtt else " ") + "coming") for r in cfg["presence"]] + [("%s: %s %s" % (r["name"], z["name"], t), "presence", ("/" if mqtt else " ").join((r["key"], "zone%d" % z["id"], w))) for r in cfg["presence"] for z in cfg["zones"] for w, t in (("arrived", "angekommen"), ("left", "verlassen"))] + rows
    for title, a, b in rows + [("Wo ist? Anmeldung nötig", "service", "login"), ("Wo ist? Fehler", "service", "error")]:
        check = "MQTT:\\i%s/%s/%s=\\i\\v" % (cfg["mqtt"]["prefix"], a, b) if mqtt else "%s %s=\\v" % (a, b)
        x.append('\t<VirtualInUdpCmd Title=%s Comment="" Address="" Check=%s Signed="true" Analog="true" SourceValLow="0" DestValLow="0" SourceValHigh="100" DestValHigh="100" DefVal="%d" MinVal="-2147483648" MaxVal="2147483647"/>' % (q(title), q(check), presence.NOT_COMING if re.search("[/ ]eta$", b) else 0))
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
