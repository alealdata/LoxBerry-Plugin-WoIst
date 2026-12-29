"""Silent devices, WLAN, coming home, battery warning, saver and tracking with a simulated Apple"""
import time
import unittest

import fake
import presence
import test_woist
import wifi
import woist
from cloud import Temporary

IP, MAC = "192.168.1.50", "02:00:00:00:00:01"
ALWAYS, NEVER = {"from": "00:00", "to": "23:59"}, {"from": "00:00", "to": "00:00"}
M = test_woist.M


class New(test_woist.Base):
    def setUp(self):
        super().setUp()
        self.ready()                                          # A1 at home, B2 (Watch) away
        self.s.cfg["saver"].update(NEVER)
        self.s.cfg["battery"].update(ALWAYS)
        self.there = {}
        wifi.ANSWER_S, wifi.knock, wifi.answered = 0, lambda ips: None, lambda: self.there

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

    def test_wifi(self):
        self.link("any", self.a["key"])
        self.go(self.a, 5000)
        self.assertEqual(self.s.presences()["anna"], 0)
        for bad in ("8.8.8.8", "quatsch", "127.0.0.1", "192.168.1.500"):
            self.ask("save_device", False, key=self.a["key"], name="H", enabled=True, wifi=bad)
        self.ask("save_device", False, key=self.b["key"], name="Watch", enabled=True, wifi=IP)
        self.ask("save_device", key=self.a["key"], name="H", enabled=True, wifi=IP)
        self.s.look_wifi()
        self.assertEqual((self.s.presences()["anna"], self.s.values(self.a)["wifi"]), (0, 0))
        self.there = {IP: MAC}
        self.s.look_wifi()
        v = self.s.values(self.a)
        self.assertEqual((self.s.presences()["anna"], v["home"], v["wifi"], v["distance"]), (1, 1, 1, 0.0))
        self.assertEqual(self.a["wifi"], {"ip": IP, "mac": MAC})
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
        self.there = {IP: "02:00:00:00:00:99"}
        self.s.look_wifi()
        self.assertEqual(self.s.values(self.a)["home"], 0, "another device has the address now")
        self.assertTrue(self.ask("get")["devices"][0]["wifi"]["other"])
        self.ask("wifi_learn", key=self.a["key"])
        self.s.look_wifi()
        self.assertEqual(self.s.values(self.a)["home"], 1)
        file = self.ask("backup")["backup"]
        self.ask("save_device", key=self.a["key"], name="H", enabled=True, wifi="")
        self.assertNotIn("wifi", self.s.values(self.a))
        self.ask("restore", backup=file)
        self.assertEqual(self.s.cfg["devices"][0]["wifi"]["ip"], IP)

    def test_wifi_table(self):
        t = "192.168.1.50 dev eth0 lladdr 02:00:00:00:00:01 REACHABLE\n192.168.1.51 dev eth0 lladdr 02:00:00:00:00:02 STALE\n192.168.1.52 dev eth0  FAILED\n192.168.1.53 dev eth0 lladdr 02:00:00:00:00:03 ref 1 used 0/0/0 probes 1 REACHABLE \n"
        self.assertEqual(wifi.parse(t), {"192.168.1.50": MAC, "192.168.1.53": "02:00:00:00:00:03"})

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
        self.s.cfg["saver"].update(ALWAYS)
        self.assertEqual(self.s.pause(), 600, "coming home at night: normal pause")
        self.st(self.a)["loc"]["ts"] -= 60
        self.go(self.a, 0)
        self.assertEqual((self.s.comings(), "trail" in self.st(self.a)), ({"anna": 0}, False))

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
