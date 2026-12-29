"""Zones: is a position at home, at work or on the way? Pure calculation, no files, no network."""
import math

AWAY, UNKNOWN = 0, -1
MARGIN_M = 50                 # a zone is only left when the position is this far outside, plus its inaccuracy
MAX_ACC_M = 2000


def distance(lat1, lon1, lat2, lon2):
    """metres between two points"""
    a1, a2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((a2 - a1) / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(h)))


def decide(old, loc, zones):
    """zone id for a new position. old: zone so far (UNKNOWN at the start), loc: {"lat", "lon", "acc"}.
    A coarse position never moves a device into a zone or out of it, otherwise Loxone would see comings and goings that never happened"""
    if not zones:
        return UNKNOWN
    acc = max(0.0, float(loc.get("acc") or 0))
    dist = {z["id"]: distance(loc["lat"], loc["lon"], z["lat"], z["lon"]) for z in zones}
    inside = sorted((z for z in zones if dist[z["id"]] <= z["radius"]), key=lambda z: dist[z["id"]] / z["radius"])
    now = next((z for z in zones if z["id"] == old), None)
    if now and dist[old] <= now["radius"]:
        return old
    if inside:
        z = inside[0]
        if acc <= max(2 * z["radius"], 500):
            return z["id"]
        return old if old in dist or old == AWAY else UNKNOWN
    if now:
        return old if dist[old] - acc <= now["radius"] + MARGIN_M else AWAY
    if old == AWAY:
        return AWAY
    # first position: outside only if it is certain
    return UNKNOWN if acc > MAX_ACC_M or any(dist[z["id"]] - acc <= z["radius"] for z in zones) else AWAY
