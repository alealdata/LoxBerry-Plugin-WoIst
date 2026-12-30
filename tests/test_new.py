"""Silent devices, WLAN, coming home, battery warning, saver and tracking with a simulated Apple"""
import os
import time
import unittest

import fake
import geo
import journal
import places
import presence
import projekt
import test_woist
import wifi
import woist
from cloud import Temporary

IP, MAC, MAC2 = "192.168.1.50", "02:00:00:00:00:01", "02:00:00:00:00:02"
ALWAYS, NEVER = {"from": "00:00", "to": "23:59"}, {"from": "00:00", "to": "00:00"}
M = test_woist.M


class New(test_woist.Base):
    def setUp(self):
        super().setUp()
        self.ready()                                          # A1 at home, B2 (Watch) away
        self.s.cfg["saver"].update(NEVER)
        self.s.cfg["battery"].update(ALWAYS)
        self.there = {}
        self.asked = []
        wifi.ANSWER_S, wifi.knock, wifi.answered, wifi.network = 0, lambda ips: self.asked.append(list(ips)), lambda: self.there, lambda: ["192.168.1.1", "192.168.1.2"]

    a = property(lambda self: self.s.cfg["devices"][0])       # settings are replaced as a whole when they are stored
    b = property(lambda self: self.s.cfg["devices"][1])

    def link(self, mode="any", *dev):
        self.ask("save_presence", presence=[{"name": "Anna", "mode": mode, "count": 1, "devices": list(dev or (self.a["key"], self.b["key"]))}])

    def st(self, d):
        return self.s.state[d["key"]]

    def go(self, d, metres, minutes_ago=0):
        self.s.update(d, {"lat": fake.HOME[0] + metres * M, "lon": fake.HOME[1], "acc": 10, "ts": int(time.time() - 60 * minutes_ago)})

    def test_silent(self):
        self.link()
        self.s.cloud.devices[0]["location"]["timeStamp"] -= 4 * 3600 * 1000
        self.st(self.a)["loc"]["ts"] -= 4 * 3600             # its battery ran empty at home
        self.s.poll(True)
        self.assertEqual(self.s.presences()["anna"], 1, "the devices are still answering")
        self.s.poll(False)
        self.assertEqual(self.s.presences(), {"anna": 0, "anyone": 0}, "only the watch decides")
        self.assertEqual(woist.Service(fake.FakeCloud(), fake.FakeTags()).presences()["anna"], 0, "also after a restart")
        self.s.cfg["silent_h"] = 0
        self.s.poll(False)
        self.assertEqual(self.s.presences()["anna"], 1)

    def test_all_silent_and_outage(self):
        self.link()
        for i, d in enumerate((self.a, self.b)):
            self.s.cloud.devices[i]["location"]["timeStamp"] -= 5 * 3600 * 1000
            self.st(d)["loc"]["ts"] -= 5 * 3600
        self.s.cloud.fail = Temporary("x")
        self.s.poll(False)
        self.assertFalse(self.st(self.a).get("silent"), "an outage says nothing about the devices")
        self.s.cloud.fail = None
        self.s.poll(False)
        self.assertEqual(self.s.presences()["anna"], 1, "nobody reports: the last answer stays")

    def save_wifi(self, d, text, ok=True):
        return self.ask("save_device", ok, key=d["key"], name=d["name"], enabled=True, wifi=text)

    def test_wifi(self):
        self.link("any", self.a["key"])
        self.go(self.a, 5000)
        self.assertEqual(self.s.presences()["anna"], 0)
        for bad in ("192.168.1.5", "quatsch", "02:00:00:00:00", "01:00:00:00:00:01", " ".join("02:00:00:00:00:%02d" % i for i in range(5))):
            self.save_wifi(self.a, bad, False)
        self.save_wifi(self.a, "02-00-00-00-00-01, 020000000002")       # one device with two addresses
        self.assertEqual(self.a["wifi"], [MAC, MAC2])
        self.save_wifi(self.b, MAC2, False)
        self.s.look_wifi()
        self.assertEqual((self.s.presences()["anna"], self.s.values(self.a)["wifi"], len(self.asked[-1])), (0, 0, 2), "missing: the whole network is asked")
        self.s.look_wifi()
        self.assertEqual(self.asked[-1], [], "but not every time")
        self.there = {MAC2: IP}
        self.s.look_wifi()
        v = self.s.values(self.a)
        self.assertEqual((self.s.presences()["anna"], v["home"], v["wifi"], v["distance"]), (1, 1, 1, 0.0))
        self.there = {MAC: "192.168.1.51", MAC2: IP}
        self.s.look_wifi()
        self.assertEqual(self.asked[-1], [IP])
        self.assertEqual(self.s.presences(), {"anna": 1, "anyone": 1}, "both answer: still one device")
        self.go(self.a, 5000, 5)
        self.there = {}
        self.st(self.a)["wifi_ts"] -= 700                    # asleep, the position is older than the last answer
        self.go(self.a, 5000, 20)
        self.assertEqual(self.s.values(self.a)["home"], 1)
        self.s.polled = 0
        self.s.wake.clear()
        self.s.look_wifi()
        self.assertTrue(self.s.wake.is_set(), "left or asleep: Apple is asked")
        self.s.wake.clear()
        self.s.look_wifi()
        self.assertFalse(self.s.wake.is_set(), "once")
        self.go(self.a, 5000)
        self.assertEqual((self.s.values(self.a)["home"], self.s.presences()["anna"]), (0, 0))
        file = self.ask("backup")["backup"]
        self.save_wifi(self.a, "")
        self.assertNotIn("wifi", self.s.values(self.a))
        self.ask("restore", backup=file)
        self.assertEqual(self.a["wifi"], [MAC, MAC2])
        self.a["wifi"] = {"ip": IP, "mac": MAC}              # as version 0.4.0 stored it
        self.s.save()
        self.assertEqual(woist.Service(fake.FakeCloud(), fake.FakeTags()).cfg["devices"][0]["wifi"], [MAC])

    def test_wifi_find(self):
        self.save_wifi(self.a, MAC)
        self.there = {MAC: IP, "02:00:00:00:00:07": "192.168.1.7", "00:11:22:33:44:55": "192.168.1.8", "00:11:22:33:44:56": "192.168.1.9"}
        wifi.phones = lambda ips: {"192.168.1.8"}
        rows = self.ask("wifi_find", **{"from": "192.168.1.7"})["rows"]
        self.assertEqual([(r["ip"], r["viewer"], r["phone"], r["used"]) for r in rows], [("192.168.1.7", True, False, ""), ("192.168.1.8", False, True, ""), (IP, False, False, "Handy Test")])

    def test_wifi_expires(self):
        tables = [{MAC: IP}, {MAC2: "192.168.1.51"}]
        wifi.answered = lambda: tables.pop(0)
        self.assertEqual(wifi.look([IP]), {MAC: IP, MAC2: "192.168.1.51"})

    def test_wifi_table(self):
        t = "192.168.1.50 dev eth0 lladdr 02:00:00:00:00:01 REACHABLE\n192.168.1.51 dev eth0 lladdr 02:00:00:00:00:02 STALE\n192.168.1.52 dev eth0  FAILED\n192.168.1.53 dev eth0 lladdr 02:00:00:00:00:03 ref 1 used 0/0/0 probes 1 REACHABLE \n"
        self.assertEqual(wifi.parse(t), {MAC: "192.168.1.50", "02:00:00:00:00:03": "192.168.1.53"})
        self.assertEqual((len(wifi.hosts("192.168.1.5", 24)), len(wifi.hosts("10.1.2.3", 8)), len(wifi.hosts("192.168.1.5", 28)), wifi.hosts("8.8.8.8", 24)), (253, 253, 13, []))

    def test_places(self):
        self.s.cfg["devices"][1]["enabled"] = False
        self.s.state = {}
        base = int(time.time()) - 5 * 86400
        def day(n, metres, minutes=40, hour=0):  # noqa: E306
            for m in (0, minutes):
                self.s.update(self.a, {"lat": fake.HOME[0] + metres * M, "lon": fake.HOME[1], "acc": 20, "ts": base + n * 86400 + hour * 3600 + m * 60})
        for n in range(3):
            day(n, 100)                                      # at home
            day(n, 5000 + 20 * n, hour=2)                            # work
            day(n, 9000, 5, 4)                                  # only passing by
        day(3, 12000, hour=6)
        g = self.ask("get")["places"]
        self.assertEqual([(p["days"], round(geo.distance(p["lat"], p["lon"], *fake.HOME), -2)) for p in g], [(3, 5000)])
        self.assertEqual(set(woist.read_json(woist.PLACES_FILE)[0]), {"id", "lat", "lon", "days", "skip"}, "without a name")
        self.assertEqual(len(woist.Service(fake.FakeCloud(), fake.FakeTags()).places), 2)
        zone = {"id": 0, "name": "Arbeit", "lat": g[0]["lat"], "lon": g[0]["lon"], "radius": 150}
        self.ask("save_zones", zones=self.s.cfg["zones"] + [zone])
        self.assertEqual(self.ask("get")["places"], [], "is a zone now")
        self.ask("save_zones", zones=self.s.cfg["zones"][:1])
        self.ask("place_skip", id=g[0]["id"])
        self.assertEqual(self.ask("get")["places"], [])
        self.ask("place_skip", False, id=99)
        self.assertEqual([p["skip"] for p in places.tidy(self.s.places, 10 ** 7)], [True], "old days are forgotten")
        self.ask("save_settings", interval=5, tag_interval=30)
        self.assertEqual((self.s.places, woist.read_json(woist.PLACES_FILE)), ([], []), "switched off: deleted")

    def test_old_devices(self):
        new = self.s.cloud.devices
        gone = dict(deviceStatus="201", location=None)
        new += [fake.raw("O1", "Ganz anderer Name", deviceDisplayName="iPhone SE", **gone), fake.raw("O2", "Berts altes", prsId="77", deviceDisplayName="iPhone 8", **gone),
                fake.raw("P1", "iPad", deviceDisplayName="iPad Air"), fake.raw("P2", "iPad Küche", deviceDisplayName="iPad mini", **gone), fake.raw("P3", "iPad", deviceDisplayName="iPad 6", **gone),
                fake.raw("W2", "Alte Uhr", deviceDisplayName="Apple Watch SE", age=8 * 86400, deviceStatus="201"), fake.raw("X1", "iPhone Urlaub", age=3 * 86400, deviceStatus="201")]
        self.s.poll(False)
        old = lambda: {f["id"] for f in self.ask("get")["found"] if f["old"]}  # noqa: E731
        self.assertEqual(old(), {"O1", "O2", "P3", "W2"}, "a second iPad with its own name and a phone silent for three days are not old")
        self.ask("add_device", id="O1")
        self.assertEqual([d["old"] for d in self.ask("get")["devices"]], [False, False, True])
        for d in new:
            d["location"] = None
        self.s.poll(False)
        self.assertEqual(old(), set(), "nobody reports: no judgement")

    def test_moves(self):
        woist.PULSE_S = 0.2
        got, udp_got = [], []
        class Broker:  # noqa: E306
            connected, error = True, ""
            publish = staticmethod(lambda t, v, retain=True: got.append((t, v, retain)))
            stop = staticmethod(lambda: None)
        send, woist.udp.send = woist.udp.send, lambda h, p, rows: (udp_got.extend(rows), (0, ""))[1]
        self.addCleanup(setattr, woist.udp, "send", send)
        self.ask("save_zones", zones=self.s.cfg["zones"][:1] + [{"id": 0, "name": "Arbeit", "lat": fake.HOME[0] + 5000 * M, "lon": fake.HOME[1], "radius": 150}])
        self.link("any", self.a["key"], self.b["key"])
        self.s.cfg["udp"].update(enabled=True, ms="192.0.2.9")
        self.s.mqtt = Broker
        home, work = (z["id"] for z in self.s.cfg["zones"])
        on = lambda: [t.split("/", 2)[2] for t, v, _ in got if v == 1 and t.startswith("presence/anna/zone")]  # noqa: E731
        log = lambda: [(r["name"], r["come"]) for r in self.ask("journal")["rows"][::-1]]  # noqa: E731
        self.go(self.b, 2000)
        self.s.publish(True)
        self.assertEqual((on(), log()), ([], []), "the first answer is no arrival")
        self.go(self.a, 2000)
        self.s.publish()
        self.s.publish()                                     # once is enough
        self.assertEqual((on(), log()), (["zone%d/left" % home], [("Zuhause", False)]))
        self.assertEqual({r for t, _, r in got if t.startswith("presence/anna/zone")}, {False}, "never kept by the broker")
        self.assertIn(b"presence anna zone%d left=1" % home, udp_got)
        time.sleep(0.5)
        self.assertEqual([v for t, v, _ in got if t.endswith("zone%d/left" % home)][-2:], [1, 0])
        got.clear()
        self.go(self.a, 5000)
        self.s.publish()
        self.s.update(self.a, {"lat": fake.HOME[0], "lon": fake.HOME[1], "acc": 9000, "ts": int(time.time()) + 1})        # coarse: no change
        self.s.publish()
        self.assertEqual(on(), ["zone%d/arrived" % work])
        self.assertEqual(self.ask("get")["at"], {"anna": work}, "the page shows where")
        s = woist.Service(fake.FakeCloud(), fake.FakeTags())
        s.publish()
        self.assertEqual((s.at["anna"], len(s.journal)), (work, 2), "a restart is no arrival")
        time.sleep(0.3)
        got.clear()
        self.st(self.a)["loc"]["ts"] -= 60
        self.go(self.a, 0)
        self.s.publish()
        self.assertEqual(sorted(on()), sorted(["zone%d/left" % work, "zone%d/arrived" % home]))
        self.assertEqual(log(), [("Zuhause", False), ("Arbeit", True), ("Arbeit", False), ("Zuhause", True)])
        for kind, text in (("udp", "presence anna zone%d arrived=" % work), ("mqtt", "presence/anna/zone%d/left=" % work)):
            self.assertIn(text, self.ask("template", kind=kind)["xml"])
        n = len(self.s.journal)
        self.ask("save_zones", zones=[dict(z, radius=400) for z in self.s.cfg["zones"]])
        self.assertEqual(len(self.s.journal), n, "another size of the zone is no arrival")
        self.s.journal[0]["ts"] -= 31 * 86400
        self.assertEqual(len(self.ask("journal")["rows"]), n - 1)
        self.ask("save_settings", interval=5, tag_interval=30)
        self.assertEqual(self.s.cfg["journal"], 30)
        self.assertNotIn("journal.json", str(self.ask("backup")))
        self.ask("save_presence", presence=[])
        self.assertEqual(woist.read_json(woist.JOURNAL_FILE), [], "entries go with the person")
        self.s.journal = [{"ts": int(time.time()), "who": "anna", "zone": 1, "name": "x", "come": True}]
        self.ask("save_settings", interval=5, tag_interval=30, journal=0)
        self.assertEqual((self.s.journal, self.ask("journal")["days"]), ([], 0))

    def test_place(self):
        z, rule = [(1, "Zuhause"), (2, "Arbeit"), (3, "Schule")], lambda mode, *at: {"mode": mode, "count": 1, "at": list(at)}
        for want, r, home, was in ((1, rule("any", 1, 2), 1, None), (2, rule("any", 0, 2), 0, 1), (0, rule("all", 0, 2), 0, 2), (3, rule("all", 3, 3), 0, 2),
                                   (2, rule("any", -1), 0, 2), (None, rule("any", -1), 0, None), (0, rule("any", -1), 0, 1), (0, rule("any", 0), 0, None), (2, rule("any"), 0, 2)):
            self.assertEqual(journal.place(r, home, z, was), want, (r, home, was))

    def test_udp_check(self):
        calls = []
        ms = {"1": {"name": "Haus", "base": "http://192.0.2.9", "auth": "x"}}
        projekt.miniservers = lambda g: ms
        def read(m, old):  # noqa: E306
            calls.append(1)
            return {"datei": "sps_1_20261229120000.zip", "ein": [[7073, "Heizung"], [7074, "Wo ist?"]], "aus": []}
        projekt.read = read
        with_ms = lambda **q: self.ask("udp_check", ms="192.0.2.9", **q)  # noqa: E731
        r = with_ms(port=7073)
        self.assertEqual((len(r["conflicts"]), r["suggest"], r["projects"][0]["count"]), (1, 7074, 2))
        r = with_ms(port=7074)
        self.assertEqual((r["conflicts"], r["input"], len(calls)), ([], True, 1), "read once")
        with_ms(port=7074, refresh=True)
        self.assertEqual(len(calls), 2)
        send = lambda ok, port: self.ask("save_transfer", ok, mqtt={"enabled": False, "prefix": "woist"}, udp={"enabled": True, "ms": "192.0.2.9", "port": port})  # noqa: E731
        self.assertIn("Loxone-Projekt", send(False, 7073)["error"])
        before = dict(self.s.cfg)
        send(True, 7074)
        self.assertEqual({k for k in before if before[k] != self.s.cfg[k]}, {"udp"})
        self.assertEqual(projekt.ports('<C Type="VirtualUdpIn" Title="A &amp; B" Port="7080"/> /dev/udp/192.0.2.3/7999'), {"ein": [[7080, "A & B"]], "aus": [["192.0.2.3", 7999]]})

    def test_coming(self):
        c = lambda *m, age=0: presence.coming([[i * 600, x] for i, x in enumerate(m)], (len(m) - 1) * 600 + age, 1200)  # noqa: E731
        self.assertEqual([c(20000, 14000), c(20000, 19500), c(20000), c(), c(3000, 1500), c(900, 100), c(50000, 45000)], [1, 0, 0, 0, 1, 0, 0])
        self.assertEqual((c(20000, 8000, 12000), c(20000, 8000, 8100), c(20000, 8000, age=1300)), (0, 1, 0))
        self.link("any", self.a["key"])
        self.go(self.a, 20000, 10)                           # older than the position at home: ignored
        self.assertEqual(self.s.comings(), {"anna": 0})
        self.st(self.a)["loc"]["ts"] -= 3600
        self.go(self.a, 20000, 10)
        self.go(self.a, 9000)
        self.s.publish()
        self.assertEqual((self.s.comings(), self.s.sent["presence/anna/coming"]), ({"anna": 1}, 1))
        n = self.s.sent["presence/anna/eta"]
        self.assertTrue(8 <= n <= 15)
        self.assertEqual((self.s.sent["presence/anyone/eta"], self.ask("get")["eta"]["anna"]), (n, n))
        for kind, text in (("udp", 'Check="presence anna eta=\\v"'), ("mqtt", "presence/anyone/eta="), ("udp", "presence anyone last="), ("mqtt", "presence/anyone/first=")):
            self.assertIn(text, self.ask("template", kind=kind)["xml"])
        self.assertEqual(self.ask("template", kind="udp")["xml"].count('DefVal="999"'), 2)
        self.s.cfg["saver"].update(ALWAYS)
        self.assertEqual(self.s.pause(), 120 if n <= 10 else 300, "coming home, also at night: more often")
        self.st(self.a)["loc"]["ts"] -= 60
        self.go(self.a, 0)
        self.assertEqual((self.s.comings(), "trail" in self.st(self.a)), ({"anna": 0}, False))
        self.assertEqual(self.s.etas(), {"anna": 0, "anyone": 0})

    def test_eta(self):
        e = lambda *m, age=0, step=600, trips=(): presence.eta([[i * step, x] for i, x in enumerate(m)], (len(m) - 1) * step + age, 1200, trips)  # noqa: E731
        self.assertEqual([e(20000, 19500), e(), e(20000), e(3000, 200, age=900)], [999, 999, 999, 1])
        self.assertTrue(15 <= e(20000, 14000) <= 26 and e(20000, 14000, age=300) == e(20000, 14000) - 5)
        self.assertNotEqual(e(1000, 5000, 6500, 1400, step=200), 999, "the way there came past the same distances")
        self.assertEqual(e(40000, 40000, 20000, 10000), e(40000, 20000, 10000), "waiting before the start does not count")
        self.assertEqual(e(20000, 10000, 10000, 10000), e(20000, 10000), "neither does a break")
        self.assertEqual(e(3000, 2400, 1800), 30, "on foot: as fast as before")
        slow, fast = [[10000, 2500]] * 3, [[10000, 500]] * 3
        self.assertTrue(e(20000, 10000, trips=slow) > e(20000, 10000) > e(20000, 10000, trips=fast))
        self.assertEqual(e(20000, 10000, trips=slow[:2]), e(20000, 10000), "two trips are too few")
        self.assertEqual(e(60000, 40000, trips=slow), e(60000, 40000), "another distance")

    def test_learn(self):
        way = [[0, 300], [600, 9000], [1200, 9000], [1500, 6000], [1800, 3000], [1920, 1000]]
        self.assertEqual(presence.learn(way, 2040, []), [[6000, 480], [3000, 180]], "arrival in the middle, no way there, nothing close")
        for trail, home in (([], 100), (way[:2], 700), (way, 5000), (way, 1900), ([[0, 9000], [600, 8800]], 700)):
            self.assertEqual(presence.learn(trail, home, [[1, 1]]), [[1, 1]])
        self.assertEqual(len(presence.learn(way, 2040, [[5000, 500]] * 60)), 60)

    def test_many_zones(self):
        self.link("any", self.a["key"])
        home = self.s.cfg["zones"][0]
        many = lambda n: [home] + [{"id": 0, "name": "Ort %d" % i, "lat": home["lat"] + i * 0.02, "lon": home["lon"], "radius": 200} for i in range(1, n)]  # noqa: E731
        self.assertIn("50", str(self.ask("save_zones", False, zones=many(51))))
        self.assertEqual(len(self.s.cfg["zones"]), 1)
        self.ask("save_zones", zones=many(50))
        zones = self.ask("get")["config"]["zones"]
        self.assertEqual((len(zones), len({z["id"] for z in zones})), (50, 50))
        self.st(self.a)["loc"]["ts"] -= 7200
        self.go(self.a, 49 * 0.02 * 111195, 5)
        self.assertEqual(self.st(self.a)["zone"], zones[49]["id"], "the last one works like the others")
        with open(os.path.join(os.path.dirname(fake.HERE), "webfrontend", "htmlauth", "ui.js"), encoding="utf-8") as f:
            self.assertIn("zs.length >= %d)" % woist.ZONES_MAX, f.read())

    def test_learn_service(self):
        self.link("any", self.a["key"], self.b["key"])
        self.st(self.a)["loc"]["ts"] -= 7200
        for metres, ago in ((9000, 20), (6000, 15), (3000, 10)):
            self.go(self.a, metres, ago)
        self.st(self.b)["trail"] = [[int(time.time()) - 1200, 9000], [int(time.time()) - 900, 6500]]       # the watch lags behind
        now = self.s.etas()["anna"]
        self.assertEqual(now, presence.eta(self.st(self.a)["trail"], time.time(), 1200), "the latest position decides")
        self.assertEqual(self.s.pause(), 120, "nearly there")
        self.go(self.a, 0, 6)
        self.assertEqual([m for m, _ in self.st(self.a)["trips"]], [6000, 3000])
        self.assertNotIn("trail", self.st(self.a))
        self.assertNotIn("trips", str(self.ask("get")))
        z = self.s.cfg["zones"][0]
        self.ask("save_zones", zones=[dict(z, radius=z["radius"] + 50)])
        self.assertIn("trips", self.st(self.a), "only the size changed")
        self.ask("save_zones", zones=[dict(z, lat=z["lat"] + 0.01)])
        self.assertNotIn("trips", self.st(self.a), "another home")

    def test_house(self):
        h, s, log = presence.house, {}, []
        for now, anyone in ((0, 1), (60, 0), (300, 0), (400, 1), (500, 0), (900, None), (1099, 0), (1100, 0), (1200, 0), (1300, None), (1400, 1), (1500, 1)):
            s, event = h(s, anyone, now, 600)
            log += [(now, event)] if event else []
        self.assertEqual(log, [(1100, "last"), (1400, "first")])
        self.assertEqual(h({}, 0, 5, 600), ({"empty": True, "since": None}, None), "the first answer is no event")
        self.assertEqual(h({"empty": False, "since": None}, 0, 5, 0)[1], "last", "without waiting")

    def test_house_service(self):
        self.link("any", self.a["key"])
        on = lambda: sorted(t for t, v in self.s.sent.items() if t.startswith("presence/anyone/") and v == 1)  # noqa: E731
        self.s.publish()
        self.go(self.a, 5000)
        self.s.publish()
        self.assertEqual((on(), self.s.house["empty"]), ([], False))
        self.s.house["since"] -= 601
        self.s.publish()
        self.assertEqual(on(), ["presence/anyone/last"])
        s = woist.Service(fake.FakeCloud(), fake.FakeTags())
        s.publish()
        self.assertEqual((s.house["empty"], s.pulses), (True, set()), "a restart is no departure")
        self.ask("save_presence", presence=self.s.cfg["presence"])
        self.assertTrue(self.s.house["empty"], "saving without a change keeps it")
        self.st(self.a)["loc"]["ts"] -= 60
        self.go(self.a, 0)
        self.s.publish()
        self.assertIn("presence/anyone/first", on())
        self.ask("save_settings", interval=5, tag_interval=30, empty=0)
        self.assertEqual(self.s.cfg["empty"], 0)
        self.ask("save_settings", False, interval=5, tag_interval=30, empty=500)
        self.ask("save_presence", presence=[])
        self.s.publish()
        self.assertEqual((self.s.house, [k for k in self.s.sent if k.startswith("presence")]), ({}, []))

    def test_battery(self):
        low = lambda: self.s.values(self.a).get("battery_low")  # noqa: E731
        self.assertEqual(low(), 0)
        self.st(self.a)["battery"] = 12
        self.assertEqual(low(), 1)
        for change in ({"charging": 1}, {"online": False}, {"silent": True}, {"zone": 0}):
            old = dict(self.st(self.a))
            self.st(self.a).update(change)
            self.assertEqual(low(), 0, change)
            self.s.state[self.a["key"]] = old
        self.s.cfg["battery"].update(NEVER)
        self.assertEqual(low(), 0)
        self.s.cfg["battery"]["enabled"] = False
        self.assertIsNone(low())
        self.assertEqual([presence.within(x, "23:00", "06:00") for x in (1380, 0, 359, 360, 720)], [True, True, True, False, False])

    def test_saver(self):
        self.assertEqual(self.s.pause(), 600)
        self.link("any", self.a["key"])
        self.assertEqual(self.s.pause(), 1800, "all at home")
        self.s.cfg["saver"].update(ALWAYS)
        self.assertEqual(self.s.pause(), 3600)
        self.s.fails = 2
        self.assertEqual(self.s.pause(), 1800)
        self.s.fails, self.s.cfg["saver"]["enabled"] = 0, False
        self.assertEqual(self.s.pause(), 600)
        q = {"interval": 5, "tag_interval": 30, "mqtt": {"prefix": "woist"}, "udp": {"port": 7073}}
        for bad in ({"saver": {"home": 1}}, {"saver": {"from": "25:00"}}, {"battery": {"below": "x"}}, {"silent_h": 99}):
            self.ask("save_settings", False, **dict(q, **bad))
        self.ask("save_settings", **dict(q, saver={"enabled": True, "home": 45, "night": 90, "from": "22:00", "to": "05:30"}, silent_h=5))
        c = woist.load_config()
        self.assertEqual((c["saver"]["home"], c["saver"]["to"], c["silent_h"]), (45, "05:30", 5))

    def test_find_phone(self):
        self.link()
        self.ask("sound", person="anna")
        self.assertEqual(self.s.cloud.sounds, ["A1"])
        self.s.cloud.devices.append(fake.raw("N1", "Neues Handy"))
        self.s.poll(False)
        self.ask("add_device", id="N1")
        n = self.s.cfg["devices"][2]
        self.link("any", self.a["key"], n["key"])
        self.st(self.a)["online"] = False
        self.ask("trigger", key=self.s.cfg["trigger_key"], do="sound", person="anna")
        self.assertEqual(self.s.cloud.sounds, ["A1", "N1"])
        self.ask("sound", False, person="fremd")
        self.assertIn("do=sound&amp;person=anna", self.ask("template", kind="out")["xml"])
        self.assertIn("presence anna coming=\\v", self.ask("template", kind="udp")["xml"])
        self.assertIn("woist/presence/anna/coming=", self.ask("template", kind="mqtt")["xml"])
        got = []
        m = woist.Mqtt("woist", lambda *a: got.append(a), None)
        for t in ("woist/presence/anna/cmd/sound", "woist/handy/cmd/sound", "woist/presence/anna", "woist/a/b/cmd/sound"):
            m._on_message(None, None, type("X", (), {"topic": t, "retain": False, "payload": b"1"}))
        time.sleep(0.1)
        self.assertEqual(sorted(got), [("anna", "sound", True), ("handy", "sound", False)])

    def test_track(self):
        for bad in (5, None, "60", True):
            self.ask("track", False, key=self.a["key"], minutes=bad)
        self.ask("track", key=self.a["key"], minutes=60)
        self.assertEqual(self.s.pause(), woist.TRACK_S)
        self.go(self.a, 500)
        self.go(self.a, 500)
        self.go(self.b, 9000)
        t = self.ask("get")["devices"]
        self.assertEqual((len(t[0]["track"]["points"]), t[1]["track"]), (2, None), "start and one new place, only this device")
        self.assertNotIn("track", str(self.ask("backup", keys=True)))
        self.assertFalse([k for k in self.s.sent if "track" in k])
        self.assertTrue(woist.Service(fake.FakeCloud(), fake.FakeTags()).followed(), "goes on after a restart")
        self.ask("track", key=self.a["key"], minutes=0)
        self.assertNotEqual(self.s.pause(), woist.TRACK_S)
        self.st(self.a)["loc"]["ts"] -= 60
        self.st(self.a)["track"]["until"] -= 5
        self.go(self.a, 900)
        self.assertEqual(len(self.st(self.a)["track"]["points"]), 2)
        self.st(self.a)["track"]["until"] -= 90000
        self.s.drop_ways()
        self.assertNotIn("track", self.st(self.a))


if __name__ == "__main__":
    unittest.main()
