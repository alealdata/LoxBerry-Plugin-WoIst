"""The adapters with the real libraries pyicloud and FindMy.py; only the answers of Apple are simulated. Needs both libraries"""
import base64
import datetime
import json
import os
import plistlib
import tempfile
import unittest
from unittest import mock

import fake
import cloud
import tags
import woist

try:
    import findmy
    import pyicloud
    from pyicloud import exceptions as x
except ImportError:
    raise unittest.SkipTest("pyicloud und FindMy fehlen")


class Answer:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


@unittest.skipUnless(pyicloud, "")
class ICloud(unittest.TestCase):
    def setUp(self):
        self.c = cloud.Cloud(tempfile.mkdtemp())
        self.c.svc = s = self.c._service("test@example.com", "geheim", True)
        s.data = {"dsInfo": {"dsid": "1", "hsaVersion": 2}, "hsaTrustedBrowser": True}
        s.webservices = {"findme": {"url": "https://example.invalid"}}
        self.posts, self.fail = [], []
        self.content = [fake.raw("A1", "iPhone", prsId="77"), fake.raw("C3", "AirPods", location=None, batteryStatus="Unknown")]

        def post(url=None, params=None, json=None, **k):
            self.posts.append((url.rsplit("/", 1)[1], json))
            if self.fail:
                raise self.fail.pop(0)
            return Answer({"serverContext": {"theftLoss": 1}, "userInfo": {"hasMembers": True, "membersInfo": {"77": {"firstName": "Eva", "lastName": "Test", "deviceFetchStatus": "DONE"}}}, "content": self.content})
        s.session.post = post

    def test_poll(self):
        a, b = self.c.poll(True)
        self.assertEqual([p[0] for p in self.posts], ["initClient", "refreshClient"])
        self.assertTrue(self.posts[1][1]["clientContext"]["shouldLocate"])
        self.assertEqual((a["owner"], a["battery"], a["charging"], a["status"], a["loc"]["acc"]), ("Eva Test", 83, False, "online", 12))
        self.assertEqual((b["loc"], b["battery"], b["charging"]), (None, None, None))
        self.c.poll(False)
        self.assertNotIn("shouldLocate", self.posts[2][1]["clientContext"])

    def test_sound(self):
        self.c.poll(False)
        self.c.sound("A1")
        self.assertEqual((self.posts[-1][0], self.posts[-1][1]["device"]), ("playSound", "A1"))
        with self.assertRaises(cloud.Temporary):
            self.c.sound("weg")

    def test_errors(self):
        self.c.poll(False)
        for e, kind in ((x.PyiCloudConnectionException("x"), cloud.Temporary), (x.PyiCloudAPIResponseException("x", 503), cloud.Temporary), (x.PyiCloudFailedLoginException("x", code=503), cloud.Temporary),
                        (x.PyiCloudFailedLoginException("x", code=401), cloud.NeedLogin), (x.PyiCloudAccountLockedException(-20209, None), cloud.NeedLogin), (x.PyiCloudAcceptTermsException("x"), cloud.NeedLogin), (ValueError("x"), cloud.Temporary)):
            self.fail = [e]
            with self.assertRaises(kind, msg=repr(e)):
                self.c.poll(False)

    def test_code_wanted_again(self):
        """session refused, pyicloud signs in again by itself, Apple wants a code: the user must be asked, not "login expired" """
        self.c.poll(False)
        refused = lambda: x.PyiCloudAuthRequiredException("a", None)  # noqa: E731

        def again(*a, **k):
            self.c.svc.data, self.c.svc._requires_mfa = {}, True
        self.c.svc.authenticate = again
        self.fail = [refused() for _ in range(3)]
        with self.assertRaises(cloud.NeedCode):
            self.c.poll(False)

    def test_start_and_code(self):
        def two_factor(self, **k):
            self._requires_mfa, self._two_factor_delivery_method = True, "sms"
        with mock.patch.object(pyicloud.PyiCloudService, "authenticate", two_factor):
            with self.assertRaisesRegex(cloud.NeedCode, "SMS"):
                self.c.start("test@example.com", "geheim", False, fresh=True)
        with mock.patch.object(pyicloud.PyiCloudService, "validate_2fa_code", lambda s, c: c == "123456"):
            self.c.code("123456")
            with self.assertRaises(cloud.NeedCode):
                self.c.code("000000")
        with mock.patch.object(pyicloud.PyiCloudService, "authenticate", mock.Mock(side_effect=x.PyiCloudFailedLoginException("x"))):
            with self.assertRaises(cloud.NeedLogin):
                self.c.start("test@example.com", "falsch", False, fresh=True)
        self.c.logout()
        self.assertFalse(os.path.exists(self.c.dir))


@unittest.skipUnless(findmy, "")
class Keys(unittest.TestCase):
    def plist(self):
        key = lambda b: {"key": {"data": b}}  # noqa: E731
        return {"privateKey": key(b"\x04" + b"\x01" * 56 + bytes(range(1, 29))), "sharedSecret": key(b"\x11" * 32), "secondarySharedSecret": key(b"\x22" * 32), "pairingDate": datetime.datetime(2026, 12, 1), "model": "AirTag1,1", "identifier": "X-1"}

    def test_formats(self):
        for raw in (plistlib.dumps(self.plist()), plistlib.dumps(self.plist(), fmt=plistlib.FMT_BINARY)):
            (name, data), = tags.parse(raw, "Schlüssel")
            self.assertEqual((name, data["type"], data["master_key"]), ("Schlüssel", "accessory", bytes(range(1, 29)).hex()))
        (name, again), = tags.parse(json.dumps(data).encode())
        self.assertEqual((name, again), ("AirTag1,1", data))
        pk = findmy.KeyPair.new().private_key_b64
        self.assertEqual(tags.parse(pk.encode() + b"\n")[0][1]["type"], "custom_rolling_key_accessory")
        two = [{"id": 1, "name": "Rad", "privateKey": pk, "additionalKeys": []}, {"id": 2, "name": "Koffer", "privateKey": findmy.KeyPair.new().private_key_b64}]
        self.assertEqual([n for n, _ in tags.parse(json.dumps(two).encode(), "egal")], ["Rad", "Koffer"])

    def test_bad(self):
        good = tags.parse(plistlib.dumps(self.plist()))[0][1]
        for raw in (b"", b"hallo", b"{}", b"[]", b"[1]", b"{", b"\xff\xfe\x00", plistlib.dumps({"a": 1}), b"bplist00kaputt", base64.b64encode(b"x" * 27), json.dumps(dict(good, skn="zz")).encode(), json.dumps({"type": "accessory"}).encode(), b"x" * 600000):
            with self.assertRaises(ValueError, msg=raw[:20]) as e:
                tags.parse(raw)
            self.assertRegex(str(e.exception), "^(Die|Der)")

    def test_fetch(self):
        data = tags.parse(plistlib.dumps(self.plist()))[0][1]
        t = tags.Tags(tempfile.mkdtemp())
        with self.assertRaises(cloud.NeedLogin):
            t.fetch(data)
        t.acc = mock.Mock()
        t.acc.to_json.return_value = {}
        when = datetime.datetime(2026, 12, 29, tzinfo=datetime.timezone.utc)
        t.acc.fetch_location.return_value = mock.Mock(latitude=48.2, longitude=16.3, horizontal_accuracy=30, timestamp=when, status=0x80)
        loc, battery, new = t.fetch(data)
        self.assertEqual((loc["lat"], loc["ts"], battery, new["master_key"]), (48.2, int(when.timestamp()), 25, data["master_key"]))
        t.acc.fetch_location.return_value = None
        self.assertEqual(t.fetch(data)[:2], (None, None))
        t.acc.fetch_location.side_effect = findmy.UnauthorizedError("x")
        with self.assertRaises(cloud.NeedLogin):
            t.fetch(data)

    def test_password_not_stored(self):
        t = tags.Tags(tempfile.mkdtemp())
        acc = findmy.AppleAccount(findmy.RemoteAnisetteProvider("http://localhost:1"))
        d = acc.to_json()
        d["account"].update(username="zwei@example.com", password="streng-geheim")
        t.acc = findmy.AppleAccount.from_json(d)
        t._save()
        with open(t.file, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("streng-geheim", text)
        self.assertIn("zwei@example.com", text)
        self.assertEqual(t.acc.to_json()["account"]["password"], "streng-geheim", "in memory it stays, to renew the session")
        with open(t.file, "w", encoding="utf-8") as f:
            json.dump(d, f)                                  # as version 0.5.1 stored it
        self.assertTrue(t.forget_password())
        with open(t.file, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["account"], dict(d["account"], password=None))
        self.assertFalse(t.forget_password())
        t.acc = mock.Mock()
        t.acc.fetch_location.side_effect = ValueError("No username or password specified")
        with self.assertRaises(cloud.NeedLogin):
            t.fetch(tags.parse(plistlib.dumps(self.plist()))[0][1])

    def test_service(self):
        """import, sign-in, query and removal through the service"""
        s = fake.service()
        s.cfg["mqtt"]["enabled"] = False
        ask = lambda a, **q: s.handle(dict(q, action=a))  # noqa: E731
        raw = base64.b64encode(plistlib.dumps(self.plist())).decode()
        self.assertTrue(ask("tag_import", data=raw, name="Schlüsselbund")["ok"])
        self.assertIn("schon", ask("tag_import", data=raw, name="Nochmal")["error"])
        self.assertNotIn(bytes(range(1, 29)).hex(), json.dumps(ask("get")), "keys never come back")
        self.assertTrue(ask("tag_login", user="zwei@example.com", password="x")["ok"])
        self.assertEqual(len(ask("get")["tags"]["ways"]), 2)
        self.assertTrue(ask("tag_request", way=1)["ok"])
        self.assertFalse(ask("tag_code", way=1, code="000000")["ok"])
        self.assertTrue(ask("tag_code", way=1, code="123456")["ok"])
        s.tags.answer = ({"lat": fake.HOME[0], "lon": fake.HOME[1], "acc": 20, "ts": 1798000000}, 60)
        s.poll_tags()
        self.assertEqual(ask("get")["devices"][-1]["values"]["battery"], 60)
        ref = s.cfg["devices"][-1]["ref"]
        full, bare = ask("backup", keys=True)["backup"], ask("backup")["backup"]
        self.assertIn(ref, full["tags"])
        self.assertNotIn(bytes(range(1, 29)).hex(), json.dumps(bare))
        self.assertTrue(ask("delete_device", key="schluesselbund")["ok"])
        self.assertIn("fehlt der Schlüssel", ask("restore", backup=bare)["hints"][0])
        self.assertIn("beschädigt", ask("restore", backup=dict(full, tags={ref: {"type": "accessory"}}))["error"])
        self.assertFalse(os.path.exists(s.tag_file(ref)))
        self.assertEqual(ask("restore", backup=full)["hints"], [])
        self.assertTrue(os.path.exists(s.tag_file(ref)))
        self.assertTrue(ask("restore_undo")["ok"])
        self.assertFalse(os.path.exists(s.tag_file(ref)), "no key stays behind")
        self.assertTrue(ask("restore", backup=full)["ok"])
        self.assertTrue(ask("delete_device", key="schluesselbund")["ok"])
        self.assertFalse(os.path.exists(woist.TAG_DIR + "/%s.json" % ref))


if __name__ == "__main__":
    unittest.main()
