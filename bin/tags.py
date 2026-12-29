"""Tags: AirTags and other objects with a key file, and self-made tags (OpenHaystack), library FindMy.py.

iCloud does not hand out the positions of objects: they are encrypted, and only the key of the tag opens them. So a tag can only be
followed with its key file. The keys stay on the LoxBerry (files readable for the user loxberry only) and are never shown again.
"""
import base64
import binascii
import json
import os
import plistlib
import re

from cloud import NeedCode, NeedLogin, Temporary

BATTERY = {0: 100, 1: 60, 2: 25, 3: 5}          # AirTags only report four levels
MAX_BYTES = 512 * 1024


def installed():
    try:
        import findmy  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _keys(values):
    """private keys (base64) of a self-made tag -> bytes, checked"""
    from findmy import KeyPair
    out = []
    for v in values:
        raw = base64.b64decode(str(v), validate=True)
        if len(raw) != 28:
            raise ValueError
        KeyPair(raw)
        out.append(raw)
    if not out:
        raise ValueError
    return out


def parse(raw, name=""):
    """content of a key file -> list of (name, json data). Understands: JSON of FindMy.py, decrypted plist, devices.json of
    macless-haystack, and a single private key (base64)"""
    from findmy import FindMyAccessory
    from findmy.accessory import FixedRollingKeyPairAccessory as Fixed
    if len(raw) > MAX_BYTES:
        raise ValueError("Die Datei ist zu groß für einen Schlüssel")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        text = ""
    try:
        if raw[:6] == b"bplist" or text.startswith("<?xml") or text.startswith("<plist"):
            data = plistlib.loads(raw)
            if not isinstance(data, dict) or "privateKey" not in data:
                raise ValueError("Diese plist-Datei enthält keinen Schlüssel. Ist sie noch verschlüsselt?")
            tags = [FindMyAccessory.from_plist(data)]
        elif text[:1] in ("{", "["):
            data = json.loads(text)
            tags = []
            for d in data if isinstance(data, list) else [data]:
                if d.get("type") == "accessory":
                    tags.append(FindMyAccessory.from_json(d))
                elif d.get("type") == "custom_rolling_key_accessory":
                    tags.append(Fixed.from_json(d))
                elif d.get("privateKey"):
                    tags.append(Fixed(private_keys=_keys(list(d.get("additionalKeys") or []) + [d["privateKey"]]), name=d.get("name"), identifier=str(d.get("id") or "")))
                else:
                    raise ValueError("Diese JSON-Datei enthält keinen Schlüssel eines Tags")
        elif re.fullmatch(r"[A-Za-z0-9+/=]{36,44}", text):
            tags = [Fixed(private_keys=_keys([text]), name=None, identifier=None)]
        else:
            raise ValueError("Dieses Format kennt das Plugin nicht")
        for t in tags:
            t.keys_at(0)                                   # broken keys show up here and not in the first query
    except (KeyError, TypeError, AttributeError, AssertionError, binascii.Error, plistlib.InvalidFileException, json.JSONDecodeError):
        raise ValueError("Die Datei ist unvollständig oder beschädigt") from None
    except ValueError as e:
        raise ValueError(str(e) if str(e).startswith(("Die", "Diese", "Dieses")) else "Der Schlüssel ist ungültig") from None
    if not tags:
        raise ValueError("Die Datei enthält keine Tags")
    one = len(tags) == 1
    return [((name if one else "") or t.name or getattr(t, "model", None) or "Tag", t.to_json()) for t in tags]


def load(data):
    from findmy import FindMyAccessory
    from findmy.accessory import FixedRollingKeyPairAccessory as Fixed
    return FindMyAccessory.from_json(data) if data.get("type") == "accessory" else Fixed.from_json(data)


def explain(e):
    from findmy import errors as x
    if isinstance(e, (NeedLogin, NeedCode, Temporary)):
        return e
    if isinstance(e, x.InvalidCredentialsError):
        return NeedLogin("Apple lehnt die Anmeldung ab. Stimmen Apple-Account und Passwort?")
    if isinstance(e, (x.UnauthorizedError, x.InvalidStateError)):
        return NeedLogin("Die Anmeldung für Tags ist abgelaufen")
    return Temporary("Tag-Dienst von Apple antwortet nicht wie erwartet (%s)" % type(e).__name__)


class Tags:
    """has its own login: Apple treats it as an additional device of the account"""

    def __init__(self, folder):
        self.dir, self.acc, self.methods = folder, None, []
        self.file, self.libs = os.path.join(folder, "account.json"), os.path.join(folder, "anisette.bin")

    def _save(self):
        """the session, never the password: it only stays in memory until the service ends"""
        d = self.acc.to_json()
        if d.get("account"):
            d = dict(d, account=dict(d["account"], password=None))
        tmp = self.file + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, self.file)

    def forget_password(self):
        """up to version 0.5.1 the password lay in the file"""
        try:
            with open(self.file, encoding="utf-8") as f:
                d = json.load(f)
            if not (d.get("account") or {}).get("password"):
                return False
            d["account"]["password"] = None
            with open(os.open(self.file + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                json.dump(d, f)
            os.replace(self.file + ".tmp", self.file)
            return True
        except (OSError, ValueError, AttributeError):
            return False

    def signed_in(self):
        return os.path.exists(self.file)

    def login(self, user, password):
        from findmy import AppleAccount, LocalAnisetteProvider, LoginState, SmsSecondFactorMethod
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        self.acc = AppleAccount(LocalAnisetteProvider(libs_path=self.libs))
        try:
            if self.acc.login(user, password) == LoginState.REQUIRE_2FA:
                self.methods = list(self.acc.get_2fa_methods())
                if not self.methods:
                    raise NeedLogin("Apple bietet keinen Code an (Passkey oder Sicherheitsschlüssel?)")
                return ["SMS an %s" % m.phone_number if isinstance(m, SmsSecondFactorMethod) else "Code auf meinen Apple-Geräten" for m in self.methods]
            self._save()
            return []
        except Exception as e:  # noqa: BLE001
            self.acc = None
            raise explain(e) from None

    def request(self, i):
        if not self.acc or not 0 <= i < len(self.methods):
            raise NeedLogin("Bitte melde dich neu an")
        try:
            self.methods[i].request()
        except Exception as e:  # noqa: BLE001
            raise explain(e) from None

    def code(self, i, code):
        if not self.acc or not 0 <= i < len(self.methods):
            raise NeedLogin("Bitte melde dich neu an")
        try:
            self.methods[i].submit(code)
        except Exception as e:  # noqa: BLE001
            err = explain(e)
            raise NeedCode("Der Code wurde nicht angenommen") if not isinstance(err, Temporary) or "UnhandledProtocolError" in type(e).__name__ else err from None
        self.methods = []
        self._save()

    def fetch(self, data):
        """data of one tag -> (position or None, battery or None, changed data)"""
        from findmy import AppleAccount
        if not self.acc:
            if not self.signed_in():
                raise NeedLogin("Bitte melde dich für Tags an")
            try:
                with open(self.file, encoding="utf-8") as f:
                    self.acc = AppleAccount.from_json(json.load(f), anisette_libs_path=self.libs)
            except (OSError, ValueError, KeyError):
                raise NeedLogin("Die Anmeldung für Tags ist beschädigt, bitte neu anmelden") from None
        tag = load(data)
        try:
            r = self.acc.fetch_location(tag)
            self._save()
        except ValueError as e:                              # Apple wants a new login, and the password is not known any more
            if "password" in str(e):
                raise NeedLogin("Die Anmeldung für Tags ist abgelaufen") from None
            raise explain(e) from None
        except Exception as e:  # noqa: BLE001
            raise explain(e) from None
        if not r:
            return None, None, tag.to_json()
        battery = BATTERY[(r.status >> 6) & 3] if data.get("type") == "accessory" else None
        return {"lat": r.latitude, "lon": r.longitude, "acc": int(r.horizontal_accuracy), "ts": int(r.timestamp.timestamp())}, battery, tag.to_json()

    def logout(self):
        self.acc, self.methods = None, []
        for p in (self.file,):
            try:
                os.remove(p)
            except OSError:
                pass
