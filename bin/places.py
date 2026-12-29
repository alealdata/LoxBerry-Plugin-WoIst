"""Places visited again and again, to suggest them as zones. Only stays are remembered, without the name of device or person,
and only for 60 days. Pure calculation, no files, no network."""
import geo

NEAR_M, STAY_S, ACC_M = 150, 1200, 150
DAYS, KEEP_DAYS, MOST = 3, 60, 200


def stay(old, loc):
    """follows one device: {"lat","lon","from","last"} as long as it does not move on"""
    if old and geo.distance(old["lat"], old["lon"], loc["lat"], loc["lon"]) <= NEAR_M:
        return dict(old, last=loc["ts"])
    return {"lat": loc["lat"], "lon": loc["lon"], "from": loc["ts"], "last": loc["ts"]}


def in_zone(p, zones):
    return any(geo.distance(p["lat"], p["lon"], z["lat"], z["lon"]) <= z["radius"] + NEAR_M for z in zones)


def add(places, s, day):
    """a stay that lasted long enough -> True when something new was noted. day: number of the day"""
    if s["last"] - s["from"] < STAY_S:
        return False
    p = min(places, key=lambda x: geo.distance(x["lat"], x["lon"], s["lat"], s["lon"]), default=None)
    if not p or geo.distance(p["lat"], p["lon"], s["lat"], s["lon"]) > NEAR_M:
        p = {"id": max([x["id"] for x in places] + [0]) + 1, "lat": s["lat"], "lon": s["lon"], "days": [], "skip": False}
        places.append(p)
    if day in p["days"]:
        return False
    n = len(p["days"])
    p["lat"], p["lon"] = round((p["lat"] * n + s["lat"]) / (n + 1), 6), round((p["lon"] * n + s["lon"]) / (n + 1), 6)
    p["days"].append(day)
    return True


def tidy(places, day):
    """forgets old days; a place that is not to be suggested any more is remembered as such"""
    for p in places:
        p["days"] = [d for d in p["days"] if d > day - KEEP_DAYS]
    return sorted((p for p in places if p["days"] or p["skip"]), key=lambda p: (p["skip"], len(p["days"])))[-MOST:]


def suggested(places, zones):
    return sorted((p for p in places if len(p["days"]) >= DAYS and not p["skip"] and not in_zone(p, zones)), key=lambda p: -len(p["days"]))[:10]
