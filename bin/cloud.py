"""Devices of an Apple account (iPhone, Watch, iPad, Mac, AirPods) through the web service of iCloud, library pyicloud.

Rules that protect the account:
- a refused login is never repeated by itself (Apple locks accounts after too many attempts)
- when Apple wants a code, polling stops until the user has entered it (otherwise a code would pop up on the devices again and again)
- lost mode and erasing are deliberately not offered
"""
import os
import shutil

STATUS = {"200": "online", "201": "offline", "203": "wartet", "204": "nicht registriert"}


class NeedLogin(Exception):
    """the user has to sign in (again)"""


class NeedCode(Exception):
    """Apple wants a two-factor code"""


class Temporary(Exception):
    """Apple or the internet connection does not answer; try again later"""


def explain(e):
    """exception of pyicloud -> own exception with a text for the user. The original text may hold account data and is not passed on"""
    import requests
    from pyicloud import exceptions as x
    code = getattr(e, "code", None)
    status = getattr(getattr(e, "response", None), "status_code", None)
    if isinstance(e, (NeedLogin, NeedCode, Temporary)):
        return e
    if isinstance(e, x.PyiCloudAccountLockedException):
        return NeedLogin("Apple hat den Account gesperrt. Entsperre ihn auf iforgot.apple.com und melde dich dann neu an")
    if isinstance(e, x.PyiCloudAcceptTermsException):
        return NeedLogin("Apple hat neue Nutzungsbedingungen. Bestätige sie auf icloud.com und melde dich dann neu an")
    if isinstance(e, x.PyiCloudNoDevicesException):
        return Temporary("Apple liefert keine Geräte. Ist „Wo ist?“ auf den Geräten eingeschaltet?")
    if any(isinstance(c, int) and (c >= 500 or c == 429) for c in (code, status)):
        return Temporary("Apple antwortet gerade nicht (Fehler %s)" % (status or code))
    if isinstance(e, (x.PyiCloudConnectionException, requests.RequestException, TimeoutError, ConnectionError)):
        return Temporary("Keine Verbindung zu Apple")
    if isinstance(e, x.PyiCloudFailedLoginException) and "No password set" in map(str, e.args):      # Apple has refused nothing
        return NeedLogin("Apple verlangt eine neue Anmeldung, und nach einem Neustart kennt das Plugin dein Passwort nicht mehr")
    if isinstance(e, x.PyiCloudFailedLoginException):
        return NeedLogin("Apple lehnt die Anmeldung ab. Stimmen Apple-Account und Passwort?")
    if isinstance(e, (x.PyiCloudAuthRequiredException, x.PyiCloud2FARequiredException, x.PyiCloud2SARequiredException)):
        return NeedLogin("Die Anmeldung bei Apple ist abgelaufen")
    if isinstance(e, x.PyiCloudServiceUnavailable):
        return Temporary("„Wo ist?“ ist für diesen Account gerade nicht verfügbar")
    return Temporary("Unerwartete Antwort von Apple (%s)" % type(e).__name__)


def number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def persons(info):
    """userInfo of Apple -> {prsId: name}, the own devices carry no prsId and stand under "". First names, full names where two are alike"""
    info = info or {}
    people = {"": info}
    people.update({str(k): v for k, v in (info.get("membersInfo") or {}).items() if isinstance(v, dict)})
    first = {k: str(v.get("firstName") or "").strip() for k, v in people.items()}
    double = {n for n in first.values() if list(first.values()).count(n) > 1}
    return {k: n if n and n not in double else " ".join(str(people[k].get(x) or "") for x in ("firstName", "lastName")).strip() for k, n in first.items()}


def normalize(d, members, people=None):
    """raw answer of Apple -> what the plugin needs"""
    battery = number(d.get("batteryLevel"))
    state = str(d.get("batteryStatus") or "Unknown")
    out = {"id": str(d.get("id") or ""), "name": str(d.get("name") or "").strip() or "Gerät", "model": str(d.get("deviceDisplayName") or d.get("modelDisplayName") or ""),
           "kind": str(d.get("deviceClass") or ""), "owner": "", "person": (people or {}).get(str(d.get("prsId") or ""), ""), "sound": bool((d.get("features") or {}).get("SND")),
           "status": STATUS.get(str(d.get("deviceStatus")), "unbekannt"),
           "battery": round(battery * 100) if battery is not None and state != "Unknown" else None,
           "charging": state in ("Charging", "Charged") if state != "Unknown" else None, "loc": None}
    who = (members or {}).get(str(d.get("prsId") or ""))
    if isinstance(who, dict):
        out["owner"] = " ".join(str(who.get(k) or "") for k in ("firstName", "lastName")).strip()
    loc = d.get("location")
    if isinstance(loc, dict) and number(loc.get("latitude")) is not None and number(loc.get("longitude")) is not None and number(loc.get("timeStamp")):
        out["loc"] = {"lat": float(loc["latitude"]), "lon": float(loc["longitude"]), "acc": round(number(loc.get("horizontalAccuracy")) or 0), "ts": int(loc["timeStamp"] / 1000)}
    return out


class Cloud:
    def __init__(self, session_dir):
        self.dir, self.svc, self.family = session_dir, None, False

    def _service(self, user, password, family):
        from pyicloud import PyiCloudService
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.family = family
        return PyiCloudService(user, password or None, cookie_directory=self.dir, with_family=family, refresh_interval=None, authenticate=False)

    def _check(self):
        if self.svc.requires_2fa or self.svc.requires_2sa:
            if self.svc.two_factor_delivery_method == "security_key":
                raise NeedLogin("Dieser Account verlangt einen Sicherheitsschlüssel. Das unterstützt das Plugin nicht")
            raise NeedCode({"sms": "Apple hat einen Code per SMS geschickt"}.get(self.svc.two_factor_delivery_method, "Apple zeigt auf deinen Geräten einen Code an"))

    def start(self, user, password, family, fresh=False):
        """fresh: the user signs in. Otherwise the stored session is taken up again after a restart"""
        if fresh:
            shutil.rmtree(self.dir, ignore_errors=True)
        self.svc = self._service(user, password, family)
        try:
            self.svc.authenticate()
            self._check()
        except NeedCode:
            raise
        except Exception as e:  # noqa: BLE001
            err = explain(e)
            if not isinstance(err, Temporary) or fresh:
                self.svc = None
            raise err from None

    def code(self, code):
        if not self.svc:
            raise NeedLogin("Bitte melde dich neu an")
        try:
            ok = self.svc.validate_2fa_code(code)
        except Exception as e:  # noqa: BLE001
            if "TrustedDevice" in type(e).__name__:
                raise NeedCode("Der Code wurde nicht angenommen. Fordere einen neuen an") from None
            raise explain(e) from None
        if not ok:
            raise NeedCode("Der Code wurde nicht angenommen. Fordere einen neuen an")

    def new_code(self):
        if not self.svc:
            raise NeedLogin("Bitte melde dich neu an")
        try:
            sent = self.svc.request_2fa_code()
        except Exception as e:  # noqa: BLE001
            raise explain(e) from None
        if not sent:
            raise NeedLogin("Apple schickt keinen Code. Bitte melde dich neu an")

    def poll(self, locate):
        """-> list of devices. locate: the devices are asked for a fresh position (costs a little battery)"""
        if not self.svc:
            raise NeedLogin("Bitte melde dich an")
        try:
            if not self.svc.data:                          # the start after a reboot had no connection
                self.svc.authenticate()
                self._check()
            man = self.svc.devices                         # the first access fetches the list
            man.refresh(locate=locate)
            info = dict(man.user_info or {})
            return [normalize(d.data, info.get("membersInfo"), persons(info)) for d in man.devices.values()]
        except NeedCode:
            raise
        except Exception as e:  # noqa: BLE001
            err = explain(e)
            if not isinstance(err, Temporary):
                self._check()                              # pyicloud signed in again by itself and Apple now wants a code
            raise err from None

    def sound(self, ref):
        if not self.svc:
            raise NeedLogin("Bitte melde dich an")
        try:
            d = self.svc.devices.devices.get(ref)
            if d is None:
                raise Temporary("Apple kennt das Gerät gerade nicht")
            if not d.sound_available:
                raise Temporary("Dieses Gerät kann keinen Ton abspielen")
            d.play_sound("Wo ist?")
        except Exception as e:  # noqa: BLE001
            raise explain(e) from None

    def logout(self):
        if self.svc:
            try:
                self.svc.logout()
            except Exception:  # noqa: BLE001  # the local session is deleted in any case
                pass
        self.svc = None
        shutil.rmtree(self.dir, ignore_errors=True)
