"""Logic of the service with a simulated Apple"""
import json
import os
import shutil
import time
import unittest
import xml.dom.minidom

import fake
import address
import cloud
import geo
import presence
import woist
from cloud import NeedCode, NeedLogin, Temporary

ZONE = {"id": 1, "name": "Zuhause", "lat": fake.HOME[0], "lon": fake.HOME[1], "radius": 150}
M = 1 / 111195                                   # degrees of latitude per metre


def at(metres, acc=10):
    return {"lat": fake.HOME[0] + metres * M, "lon": fake.HOME[1], "acc": acc, "ts": 1}


class Geo(unittest.TestCase):
    def test_distance(self):
        self.assertAlmostEqual(geo.distance(48.20849, 16.37208, 47.80949, 13.05501), 251300, delta=1500)       # Vienna - Salzburg

    def test_zone(self):
        d = lambda old, m, acc=10: geo.decide(old, at(m, acc), [ZONE])  # noqa: E731
        self.assertEqual(d(-1, 20), 1)
        self.assertEqual(d(-1, 5000), 0)
        self.assertEqual(d(0, 149), 1)
        self.assertEqual(d(1, 190), 1, "within the margin")
        self.assertEqual(d(1, 400, 300), 1, "coarse: may still be at home")
        self.assertEqual(d(1, 400, 20), 0)
        self.assertEqual(d(0, 190), 0, "no arrival outside the radius")
        self.assertEqual(d(0, 50, 3000), 0, "coarse position is no arrival")
        self.assertEqual(d(-1, 50, 3000), -1)
        self.assertEqual(d(-1, 3000, 2500), -1)
        self.assertEqual(geo.decide(1, at(0), []), -1)

    def test_two_zones(self):
        work = dict(ZONE, id=2, lat=fake.HOME[0] + 1000 * M)
        self.assertEqual(geo.decide(1, at(1000), [ZONE, work]), 2)
        self.assertEqual(geo.decide(7, at(5000), [ZONE, work]), 0, "deleted zone")


class Base(unittest.TestCase):
    def setUp(self):
        for d in ("config", "data", "log"):
            shutil.rmtree(os.path.join(woist.LBHOME, d), ignore_errors=True)
        self.s = fake.service()
        self.s.cfg["mqtt"]["enabled"] = False
        self.out = []
        self.notes = []
        woist.notify = self.notes.append
        woist.udp.send = lambda host, port, p: (self.out.extend(x.decode() for x in p), (True, ""))[1]

    def ask(self, action, ok=True, **q):
        r = self.s.handle(dict(q, action=action))
        self.assertEqual(r["ok"], ok, r)
        json.dumps(r)
        return r

    def login(self, **q):
        self.ask("login", user="test@example.com", password="richtig", **q)
        self.ask("code", code="123 456")

    def ready(self):
        self.login()
        self.assertTrue(self.s.poll(False))
        self.ask("add_device", id="A1", name="Handy Test")
        self.ask("add_device", id="B2")
        self.ask("save_zones", zones=[dict(ZONE, id=0)])


class Flow(Base):
    def test_login(self):
        self.assertIn("ab", self.ask("login", False, user="test@example.com", password="falsch")["error"])
        self.assertEqual(self.s.auth["state"], "login")
        self.ask("login", False, user="quatsch", password="x")
        self.assertEqual(self.ask("login", user="test@example.com", password="richtig")["state"], "code")
        self.ask("code", False, code="12")
        self.assertFalse(os.path.exists(woist.ACCOUNT_FILE), "nothing is stored before the login worked")
        self.ask("code", False, code="111111")
        self.assertEqual(self.s.auth["state"], "code")
        self.ask("code", code="123456")
        self.assertEqual(woist.read_json(woist.ACCOUNT_FILE), {"user": "test@example.com"})
        self.login(remember=True)
        self.assertEqual(woist.read_json(woist.ACCOUNT_FILE), {"user": "test@example.com"}, "the password is never stored, not even on request")
        woist.write_json(woist.ACCOUNT_FILE, {"user": "test@example.com", "password": "richtig"})      # as version 0.5.1 could store it
        self.assertEqual(fake.service().account, {"user": "test@example.com"})
        with open(woist.ACCOUNT_FILE, encoding="utf-8") as f:
            self.assertNotIn("richtig", f.read())
        self.assertNotIn("richtig", json.dumps(self.ask("get")), "the password never comes back")
        self.ask("logout")
        self.assertFalse(os.path.exists(woist.ACCOUNT_FILE))

    def test_values(self):
        self.ready()
        d = {x["key"]: x for x in self.ask("get")["devices"]}
        v = d["handy_test"]["values"]
        self.assertEqual((v["home"], v["zone"], v["battery"], v["charging"], v["distance"], v["age"]), (1, 1, 83, 0, 0.0, 1))
        self.assertNotIn("lat", v)
        w = d["test_watch"]["values"]
        self.assertEqual((w["home"], w["zone_name"], w["battery"], w["charging"]), (0, "unterwegs", 41, 1))
        self.assertAlmostEqual(w["distance"], 4.62, delta=0.05)

    def test_errors_keep_home(self):
        self.ready()
        self.s.cloud.fail = Temporary("Keine Verbindung zu Apple")
        self.assertFalse(self.s.poll(True))
        self.assertEqual(self.s.values(self.s.cfg["devices"][0])["home"], 1)
        self.assertEqual((self.s.auth["state"], self.s.fails, self.notes), ("ok", 1, []))
        self.s.cloud.fail = None
        self.assertTrue(self.s.poll(True))
        self.assertEqual((self.s.fails, self.s.error), (0, ""))

    def test_no_more_polls_without_login(self):
        self.ready()
        for e, state in ((NeedLogin("abgelaufen"), "login"), (NeedCode("Code"), "code")):
            self.s.set_auth("ok")
            self.notes.clear()
            self.s.cloud.fail = e
            self.s.poll(False)
            n = len(self.s.cloud.polls)
            self.s.poll(False)
            self.assertEqual((len(self.s.cloud.polls), self.s.auth["state"], len(self.notes)), (n, state, 1))

    def test_restart(self):
        self.ready()
        again = fake.service()
        self.assertEqual((again.auth["state"], again.values(again.cfg["devices"][0])["home"]), ("ok", 1))
        self.s.set_auth("code", "x")
        self.assertEqual(fake.service().auth["state"], "login", "an open code request does not survive")

    def test_old_position(self):
        self.ready()
        d = self.s.cfg["devices"][0]
        self.s.update(d, dict(at(9000), ts=int(time.time()) - 5000))
        self.assertEqual(self.s.values(d)["home"], 1)

    def test_new_id(self):
        self.ready()
        self.s.cloud.devices[0]["id"] = "NEU"
        self.s.poll(False)
        self.assertEqual(self.s.cfg["devices"][0]["ref"], "NEU")
        self.s.cloud.devices = [fake.raw("X", "iPhone von Test"), fake.raw("Y", "iPhone von Test")]
        self.s.poll(False)
        self.assertEqual(self.s.cfg["devices"][0]["ref"], "NEU", "two equal ones: no guessing")

    def test_udp(self):
        self.ready()
        self.s.cfg["udp"]["enabled"] = True
        self.out.clear()
        self.s.publish(True)
        self.assertIn("handy_test home=1", self.out)
        self.assertIn("service login=0", self.out)
        self.assertFalse([x for x in self.out if "name" in x or "lat" in x])
        self.out.clear()
        self.s.publish()
        self.assertEqual(self.out, [], "only changes")

    def test_devices(self):
        self.ready()
        self.ask("add_device", False, id="A1")
        self.ask("save_device", key="handy_test", name="<b>Neu</b>", enabled=False)
        g = self.ask("get")["devices"][0]
        self.assertNotRegex(g["name"], "[<>]")
        self.assertIsNone(g["loc"], "switched off: position deleted")
        self.ask("sound", False, key="handy_test")
        self.ask("delete_device", key="handy_test")
        self.assertIn("A1", [f["id"] for f in self.ask("get")["found"]])

    def test_persons(self):
        self.ready()
        self.ask("add_device", id="D4")
        dev = lambda: {d["name"]: d["person"] for d in self.ask("get")["devices"]}  # noqa: E731
        self.assertEqual(dev()["Berts Handy"], "Bert")
        d = next(x for x in self.s.cfg["devices"] if x["ref"] == "A1")
        del d["person"]                                       # settings of an older version
        self.s.poll(False)
        self.assertEqual(d["person"], "Anna")
        self.ask("save_device", key=d["key"], name="Handy", person="Chris", enabled=True)
        self.s.poll(False)
        self.assertEqual(dev()["Handy"], "Chris", "own choice stays")
        self.ask("save_device", key=d["key"], name="Handy", person="", enabled=True)
        self.s.poll(False)
        self.assertEqual(dev()["Handy"], "", "removed on purpose")
        two = {"firstName": "Max", "lastName": "A", "membersInfo": {"1": {"firstName": "Max", "lastName": "B"}, "2": {"firstName": "Eva"}}}
        self.assertEqual(cloud.persons(two), {"": "Max A", "1": "Max B", "2": "Eva"})
        self.assertEqual(cloud.persons(None), {"": ""})

    def test_address(self):
        self.ready()
        asked = []
        woist.address.PAUSE_S = 0
        woist.address.lookup = lambda lat, lon, acc, version: (asked.append(lat), "Weg 1, 1190 Wien")[1]
        row = lambda ref: next(d for d, c in zip(self.ask("get")["devices"], self.s.cfg["devices"]) if c["ref"] == ref)  # noqa: E731
        self.s.look_up()
        self.assertEqual(asked, [], "off at the start: no position leaves the house")
        self.s.cfg["address"] = True
        self.s.look_up()
        self.s.look_up()
        self.assertEqual(asked, [48.25], "only the device outside the zones, once")
        self.assertEqual((row("B2")["address"], row("A1")["address"]), ("Weg 1, 1190 Wien", ""))
        self.assertFalse([k for k in self.s.sent if "addr" in k])
        self.s.update(self.s.cfg["devices"][1], {"lat": 48.26, "lon": 16.37, "acc": 10, "ts": time.time()})
        self.assertEqual(row("B2")["address"], "", "moved on: the old address is gone")
        s = self.s.state[self.s.cfg["devices"][0]["key"]]
        s.update(zone=-1, loc=dict(s["loc"], acc=3000))
        self.assertEqual(row("A1")["near"], "Zuhause")
        q = {"interval": 5, "tag_interval": 30, "mqtt": {"prefix": "woist"}, "udp": {"port": 7073}}
        self.ask("save_settings", **q)
        self.assertNotIn("addr", json.dumps(self.s.state))
        t = address.text
        self.assertEqual(t({"address": {"road": "Weg", "house_number": "1", "postcode": "4020", "city": "Linz"}}), "Weg 1, 4020 Linz")
        self.assertEqual(t({"address": {"hamlet": "Au", "postcode": "4020"}}), "4020 Au")
        self.assertEqual((t({"error": "x"}), t([]), t({"address": {}})), ("", "", ""))

    def test_presence_rule(self):
        d = presence.decide
        self.assertEqual([d("any", 1, h) for h in ([1, 0], [0, 0], [1, None], [0, None], [None], [])], [1, 0, 1, None, None, None])
        self.assertEqual([d("all", 1, h) for h in ([1, 1], [1, 0], [0, None], [1, None])], [1, 0, 0, None])
        self.assertEqual([d("count", 2, h) for h in ([1, 1, 0], [1, 0, 0], [1, 0, None], [1])], [1, 0, None, 1])

    def test_presence(self):
        self.ready()                                          # A1 at home, B2 away
        a, b = (d["key"] for d in self.s.cfg["devices"])
        rule = lambda name, mode, *dev, **k: dict({"name": name, "mode": mode, "count": 2, "devices": list(dev)}, **k)  # noqa: E731
        self.ask("save_presence", presence=[rule("Anna", "any", a, b), rule("Und", "all", a, b), rule("Service", "count", a, b)])
        self.assertEqual(self.ask("get")["present"], {"anna": 1, "und": 0, "service_2": 0, "anyone": 1})
        self.assertEqual((self.s.sent["presence/anna"], self.s.sent["presence/anyone"]), (1, 1))
        for bad in (None, [rule("", "any", a)], [rule("x", "xor", a)], [rule("x", "any")], [rule("x", "any", "fremd")], [rule("x", "count", a, count=0)]):
            self.ask("save_presence", False, presence=bad)
        rows = self.s.cfg["presence"]
        self.assertEqual([r["key"] for r in self.s.check_presence([rule("Neu", "any", a), dict(rows[0], name="Anders")], self.s.cfg["devices"])], ["neu", "anna"], "the key stays when the name changes")
        for x in ("presence anna=\\v", "presence anyone=\\v"):
            self.assertIn(x, self.ask("template", kind="udp")["xml"])
        self.ask("save_presence", presence=[rule("Anna", "any", a, key="anna")])
        s = self.s.state[a]
        s["zone"] = -1
        self.s.publish()
        self.assertEqual(self.s.presences(), {"anna": 1, "anyone": 1}, "open: the last answer stays")
        self.assertEqual(woist.Service(fake.FakeCloud(), fake.FakeTags()).present, {"anna": 1}, "also after a restart")
        s["zone"] = 0
        self.assertEqual(self.s.presences(), {"anna": 0, "anyone": 0})
        file = self.ask("backup")["backup"]
        self.ask("delete_device", key=a)
        self.assertEqual(self.s.cfg["presence"][0]["devices"], [])
        self.assertEqual(self.s.presences(), {})
        self.ask("restore", backup=file)
        self.assertEqual(self.s.cfg["presence"][0]["devices"], [a])
        self.ask("save_presence", presence=[])
        self.assertEqual(self.ask("get")["present"], {})

    def test_backup(self):
        self.ready()
        cfg = json.loads(json.dumps(self.s.cfg))
        b = self.ask("backup")["backup"]
        self.assertNotIn("trigger_key", b["config"])
        self.assertNotIn("test@example.com", json.dumps(b), "no account data")
        self.assertEqual(self.ask("backup", keys=True)["backup"]["config"]["trigger_key"], cfg["trigger_key"])
        self.ask("save_zones", zones=[])
        self.ask("delete_device", key=cfg["devices"][1]["key"])
        now = json.loads(json.dumps(self.s.cfg))
        dev = lambda **k: dict(b, config=dict(b["config"], devices=[dict(cfg["devices"][0], **k)]))  # noqa: E731
        for bad in (None, {}, dict(b, type="x"), dict(b, format=2), dict(b, config=dict(b["config"], interval=0)), dict(b, config=dict(b["config"], zones=[{}])), dict(b, config=dict(b["config"], mqtt=5)), dict(b, config=dict(b["config"], devices=5)),
                    dev(key="../x"), dev(key="service"), dev(src="x"), dev(src="tag", ref="../../x"), dev(name=""), dict(b, config=dict(b["config"], devices=[cfg["devices"][0]] * 2))):
            self.ask("restore", False, backup=bad)
            self.assertEqual(self.s.cfg, now, "nothing changes when the file is wrong")
        self.assertFalse(self.ask("get")["undo"])
        self.assertEqual(self.ask("restore", backup=b)["hints"], [])
        self.assertEqual(self.s.cfg, cfg)
        self.assertEqual(self.s.values(cfg["devices"][0])["home"], 1, "the position is still known")
        self.assertTrue(self.ask("get")["undo"])
        self.ask("restore_undo")
        self.assertEqual(self.s.cfg, now)
        self.assertFalse(self.ask("get")["undo"])
        self.ask("restore_undo", False)
        lost = self.ask("restore", backup=dev(src="tag", ref="t0123456789ab"))
        self.assertIn("fehlt der Schlüssel", lost["hints"][0])
        used = dict(b, config=dict(b["config"], udp={"enabled": True, "ms": "1", "port": 11883}))
        self.assertIn("UDP ist ausgeschaltet", self.ask("restore", backup=used)["hints"][0])
        self.assertFalse(self.s.cfg["udp"]["enabled"])

    def test_auto_backup(self):
        self.ready()
        d = os.path.join(woist.BACKUP_DIR, "20261228-181500-0.1.0")
        old = {k: v for k, v in self.s.cfg.items() if k != "address"}      # as version 0.1.0 wrote it
        for x in old["devices"]:
            x.pop("person", None)
        woist.write_json(os.path.join(d, "woist.json"), old)
        os.makedirs(os.path.join(woist.BACKUP_DIR, "fremd"))
        rows = self.ask("get")["backups"]
        self.assertEqual([(r["name"], r["version"], r["devices"], r["zones"]) for r in rows], [("20261228-181500-0.1.0", "0.1.0", 2, 1)])
        self.ask("save_zones", zones=[])
        for bad in ("fremd", "../woist", "", None, "20261228-181500"):
            self.ask("auto_restore", False, name=bad)
        self.ask("auto_restore", name=rows[0]["name"])
        self.assertEqual((len(self.s.cfg["zones"]), self.s.cfg["address"]), (1, False))
        self.s.poll(False)
        self.assertEqual(self.s.cfg["devices"][0]["person"], "Anna", "persons are still filled in afterwards")
        os.utime(woist.BEFORE_FILE, (1, 1))
        self.assertFalse(self.ask("get")["undo"])
        self.assertFalse(os.path.exists(woist.BEFORE_FILE), "gone after a week")
        self.ask("auto_clear")
        self.assertEqual((self.ask("get")["backups"], os.listdir(woist.BACKUP_DIR)), ([], ["fremd"]))

    def test_sound_and_trigger(self):
        self.ready()
        self.ask("trigger", False, key="falsch", do="sound", device="handy_test")
        k = self.s.cfg["trigger_key"]
        self.ask("trigger", key=k, do="sound", device="handy_test")
        self.ask("trigger", False, key=k, do="sound", device="handy_test")
        self.assertEqual(self.s.cloud.sounds, ["A1"])
        self.ask("trigger", False, key=k, do="erase", device="handy_test")
        self.ask("trigger", False, do="refresh")

    def test_zones(self):
        self.ready()
        for bad in ({"lat": None}, {"lat": 95}, {"radius": 1}, {"name": ""}, {"lat": True}):
            self.ask("save_zones", False, zones=[dict(ZONE, **bad)])
        self.ask("save_zones", zones=[ZONE, dict(ZONE, id=0, name="Arbeit", lat=48.25)])
        self.assertEqual([z["id"] for z in self.s.cfg["zones"]], [1, 2])
        self.assertEqual(self.s.values(self.s.cfg["devices"][1])["zone"], 2)
        self.ask("save_zones", zones=[ZONE, dict(ZONE, id=0, name="Schule")])
        self.assertEqual([z["id"] for z in self.s.cfg["zones"]], [1, 3])

    def test_settings(self):
        self.ready()
        q = {"interval": 5, "tag_interval": 30, "locate": True, "family": False, "coords": True, "mqtt": {"enabled": False, "prefix": "wo/ist"}, "udp": {"enabled": True, "ms": "1", "port": 7073}}
        self.ask("save_settings", **q)
        self.assertIn("lat", self.s.values(self.s.cfg["devices"][0]))
        self.assertIn("MQTT-Gateway", self.ask("save_settings", False, **dict(q, udp={"enabled": True, "ms": "1", "port": 11883}))["error"])
        self.ask("save_settings", False, **dict(q, mqtt={"enabled": True, "prefix": "a/#"}))
        self.ask("save_settings", False, **dict(q, interval=1))
        self.assertEqual(woist.load_config()["interval"], 5)

    def test_broken_files(self):
        for text in ("", "[]", '{"zones": 5, "mqtt": {"prefix": 7}}'):
            with open(woist.CFG_FILE, "w") as f:
                f.write(text)
            c = woist.load_config()
            self.assertEqual((c["zones"], c["mqtt"]["prefix"]), ([], "woist"))

    def test_templates(self):
        self.ready()
        for kind, part in (("udp", "handy_test home=\\v"), ("mqtt", "MQTT:\\iwoist/handy_test/home=\\i\\v"), ("out", "do=sound&amp;device=handy_test")):
            x = self.ask("template", kind=kind, base="http://192.0.2.1")["xml"]
            xml.dom.minidom.parseString(x.encode())
            self.assertIn(part, x)

    def test_unknown(self):
        self.ask("handle", False)
        self.ask("__init__", False)


if __name__ == "__main__":
    unittest.main()
