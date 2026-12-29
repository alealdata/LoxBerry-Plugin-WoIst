"""Street address of a position, from Nominatim of OpenStreetMap. Only used when the user has switched it on: the position leaves the house.
Rules of the service: at most one request per second, results are kept, the program names itself."""
import json
import urllib.request

URL = "https://nominatim.openstreetmap.org/reverse?format=jsonv2&addressdetails=1&accept-language=de&zoom=%d&lat=%.5f&lon=%.5f"
PAUSE_S = 1.5
SAME_M = 75                   # a device lying still gets no new request because its position trembles


def text(answer):
    """answer of Nominatim -> "Straße 1, 1010 Wien", "" when there is nothing"""
    a = answer.get("address") if isinstance(answer, dict) else None
    if not isinstance(a, dict):
        return ""
    get = lambda *keys: next((str(a[k]).strip() for k in keys if a.get(k)), "")  # noqa: E731
    place = get("city", "town", "village", "municipality", "hamlet", "county")
    street = get("road", "pedestrian", "footway", "path", "square", "hamlet", "suburb", "neighbourhood")
    first = " ".join(x for x in (street, get("house_number")) if x) if street != place else ""
    return ", ".join(x for x in (first, " ".join(x for x in (get("postcode"), place) if x)) if x)[:120]


def lookup(lat, lon, acc, version):
    """raises OSError or ValueError when the service does not answer"""
    r = urllib.request.Request(URL % (18 if acc <= 100 else 16 if acc <= 500 else 13, lat, lon), headers={"User-Agent": "LoxBerry-Plugin-WoIst/" + version})
    with urllib.request.urlopen(r, timeout=10) as f:
        return text(json.loads(f.read(200000)))
