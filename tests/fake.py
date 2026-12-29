"""Simulated Apple for tests and for looking at the web page. Places are in the middle of Vienna, all names are invented."""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["LBHOMEDIR"] = os.environ.get("WO_TEST_HOME") or tempfile.mkdtemp(prefix="woist-test-")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import woist  # noqa: E402
from cloud import NeedCode, NeedLogin, normalize, persons  # noqa: E402

HOME = (48.20849, 16.37208)


def raw(i, name, lat=HOME[0], lon=HOME[1], age=60, **more):
    return dict({"id": i, "name": name, "deviceDisplayName": "iPhone 17", "deviceClass": "iPhone", "deviceStatus": "200", "batteryLevel": 0.83, "batteryStatus": "NotCharging", "prsId": None, "features": {"SND": True, "LOC": True},
                 "location": {"latitude": lat, "longitude": lon, "horizontalAccuracy": 12.4, "timeStamp": (time.time() - age) * 1000}}, **more)


class FakeCloud:
    """password "richtig" works, code 123456"""

    def __init__(self):
        self.devices = [raw("A1", "iPhone von Test"), raw("B2", "Test Watch", lat=48.25, deviceDisplayName="Apple Watch Series 11", deviceClass="Watch", batteryLevel=0.41, batteryStatus="Charging"),
                        raw("C3", "Kopfhörer", deviceDisplayName="AirPods Pro", location=None, batteryStatus="Unknown", batteryLevel=0, features={}),
                        raw("D4", "Berts Handy", lat=48.2105, lon=16.376, prsId="77")]
        self.info = {"firstName": "Anna", "lastName": "Muster", "membersInfo": {"77": {"firstName": "Bert", "lastName": "Muster"}}}
        self.fail, self.sounds, self.starts, self.polls = None, [], 0, []

    def start(self, user, password, family, fresh=False):
        self.starts += 1
        if fresh:
            if password != "richtig":
                raise NeedLogin("Apple lehnt die Anmeldung ab. Stimmen Apple-Account und Passwort?")
            raise NeedCode("Apple zeigt auf deinen Geräten einen Code an")

    def code(self, code):
        if code != "123456":
            raise NeedCode("Der Code wurde nicht angenommen. Fordere einen neuen an")

    def new_code(self):
        pass

    def poll(self, locate):
        self.polls.append(locate)
        if self.fail:
            raise self.fail
        return [normalize(d, self.info["membersInfo"], persons(self.info)) for d in self.devices]

    def sound(self, ref):
        self.sounds.append(ref)

    def logout(self):
        pass


class FakeTags:
    def __init__(self):
        self.answer, self.ways = (None, None), ["Code auf meinen Apple-Geräten", "SMS an •• 12"]

    def login(self, user, password):
        return self.ways

    def request(self, i):
        pass

    def code(self, i, code):
        if code != "123456":
            raise NeedCode("Der Code wurde nicht angenommen")

    def fetch(self, data):
        return self.answer[0], self.answer[1], data

    def logout(self):
        pass


def service():
    return woist.Service(FakeCloud(), FakeTags())
