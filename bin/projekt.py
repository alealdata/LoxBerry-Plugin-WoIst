"""UDP ports of the Loxone project that lies on the Miniserver.

It is only read. Of the project only name and port of the virtual UDP inputs and the targets of UDP outputs are kept;
the project itself is never stored. The Miniserver user of the LoxBerry needs full access for that.
"""
import base64
import html
import io
import re
import ssl
import struct
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

MAX = 80 * 1024 * 1024
NAME = re.compile(r"\bsps_\d+_(\d{14})\.zip\b", re.I)


class LoxoneError(Exception):
    pass


class Denied(LoxoneError):
    """login refused or address blocked: do not try again soon"""


def miniservers(general):
    """general.json -> {number: {"name","base","auth"}}"""
    out = {}
    for nr, m in ((general or {}).get("Miniserver") or {}).items():
        if not isinstance(m, dict) or not m.get("Ipaddress"):
            continue
        tls = str(m.get("Preferhttps") or "").lower() in ("1", "true", "on") or m.get("Transport") == "https"
        host = str(m["Ipaddress"])
        port = m.get("Porthttps") if tls else m.get("Port")
        user = m.get("Admin_raw") or urllib.parse.unquote(str(m.get("Admin") or ""))
        pw = m.get("Pass_raw") or urllib.parse.unquote(str(m.get("Pass") or ""))
        out[str(nr)] = {"name": str(m.get("Name") or "Miniserver %s" % nr),
                        "base": "%s://%s%s" % ("https" if tls else "http", "[%s]" % host if ":" in host else host, ":%s" % port if port else ""),
                        "auth": "Basic " + base64.b64encode(("%s:%s" % (user, pw)).encode("utf-8")).decode("ascii")}
    return out


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None                                      # the login must not travel to another address


def get(ms, path, timeout=8):
    return get_raw(ms, path, timeout).decode("utf-8", "replace")


def get_raw(ms, path, timeout=8):
    req = urllib.request.Request(ms["base"] + path, headers={"Authorization": ms["auth"], "User-Agent": "LoxBerry-WoIst"})
    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=timeout) as r:
            return r.read(MAX)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Denied("Der Miniserver lehnt die Anmeldung ab (HTTP %d). Zugang in den LoxBerry-Einstellungen prüfen." % e.code) from None
        if 300 <= e.code < 400:
            raise LoxoneError("Der Miniserver leitet um (vermutlich auf https). Bitte in den LoxBerry-Einstellungen anpassen.") from None
        raise LoxoneError("Baustein nicht gefunden" if e.code == 404 else "Miniserver: HTTP %d" % e.code) from None
    except (urllib.error.URLError, OSError) as e:
        why = getattr(e, "reason", e)
        if isinstance(why, ssl.SSLError):
            raise LoxoneError("Das Zertifikat des Miniservers passt nicht zur eingetragenen Adresse") from None
        raise LoxoneError("Miniserver nicht erreichbar (%s)" % type(why).__name__) from None


def newest(listing):
    """file list of /prog -> name of the project saved last"""
    found = {m.group(0): m.group(1) for m in NAME.finditer(listing)}
    return max(found, key=found.get) if found else ""


def unpack(raw):
    """LoxCC (header with sizes and checksum, then LZ4 blocks) -> bytes"""
    try:
        magic, size, full, crc = struct.unpack("<LLLL", raw[:16])
        if magic != 0xAABBCCEE or full > MAX:
            raise ValueError
        data, out, i = raw[16:16 + size], bytearray(), 0
        while i < len(data):
            token = data[i]
            i += 1
            n = token >> 4
            if n == 15:
                while True:
                    n += data[i]
                    i += 1
                    if data[i - 1] != 255:
                        break
            out += data[i:i + n]
            i += n
            if i >= len(data):
                break
            back = data[i] | data[i + 1] << 8
            i += 2
            n = (token & 15) + 4
            if n == 19:
                while True:
                    n += data[i]
                    i += 1
                    if data[i - 1] != 255:
                        break
            if not back or back > len(out) or len(out) + n > full:
                raise ValueError
            start = len(out) - back
            out += out[start:start + n] if back >= n else (out[start:] * (n // back + 1))[:n]
    except (struct.error, IndexError, ValueError):
        raise LoxoneError("Das Loxone-Projekt ist nicht lesbar") from None
    if zlib.crc32(out) != crc:
        raise LoxoneError("Das Loxone-Projekt ist nicht lesbar (Prüfsumme)")
    return bytes(out)


def ports(xml):
    """-> {"ein": [[port, name]], "aus": [[address, port]]}"""
    ein, aus = set(), set()
    for tag in re.findall(r'<C Type="VirtualUdpIn"[^>]*>', xml):
        a = {k: html.unescape(v) for k, v in re.findall(r'(\w+)="([^"]*)"', tag)}
        if a.get("Port", "").isdigit() and 0 < int(a["Port"]) < 65536:
            ein.add((int(a["Port"]), a.get("Title") or a.get("IName") or "ohne Namen"))
    for host, port in re.findall(r"/dev/udp/([^/\"\s]{1,80})/(\d{1,5})", xml):
        if 0 < int(port) < 65536:
            aus.add((host, int(port)))
    return {"ein": [list(x) for x in sorted(ein)], "aus": [list(x) for x in sorted(aus)]}


def read(ms, old=None, get=None, get_raw=None):
    """-> {"datei","ein","aus"}; the project is only fetched when a newer one was saved"""
    get, get_raw = get or globals()["get"], get_raw or globals()["get_raw"]
    name = newest(get(ms, "/dev/fslist/prog"))
    if not name:
        raise LoxoneError("Kein Loxone-Projekt auf dem Miniserver gefunden")
    if old and old.get("datei") == name:
        return old
    try:
        with zipfile.ZipFile(io.BytesIO(get_raw(ms, "/dev/fsget/prog/" + name, 60))) as z:
            f = next(i for i in z.infolist() if i.filename.lower() == "sps0.loxcc")
            if f.file_size > MAX:
                raise ValueError
            raw = z.read(f)
    except (zipfile.BadZipFile, StopIteration, ValueError):
        raise LoxoneError("Das Loxone-Projekt ist nicht lesbar") from None
    return dict(ports(unpack(raw).decode("utf-8", "replace")), datei=name)
