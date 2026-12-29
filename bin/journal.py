"""Who came and went where: one entry per arrival and departure of a person. Pure calculation, no files, no network."""
import geo
import presence

MOST = 5000


def place(rule, home, zones, was):
    """zone in which a person is. rule: mode and count, home: answer of the presence, zones: [(number, name), ...] with the home first,
    was: last answer or None. rule["at"]: zone of each device -> number of the zone, AWAY, or None as long as nothing is known"""
    if home:
        return zones[0][0]
    votes = {z: presence.decide(rule["mode"], rule["count"], [None if x == geo.UNKNOWN else int(x == z) for x in rule["at"]]) for z, _ in zones[1:]}
    sure = next((z for z, v in votes.items() if v), None)
    if sure is not None:
        return sure
    if None in votes.values() and (was is None or votes.get(was, 0) is None):
        return was                                       # too coarse to say whether it has changed
    return geo.AWAY


def moves(was, now, names):
    """-> [(zone, name, True for arrived)]. The first answer is no arrival"""
    if was is None or now is None or was == now:
        return []
    return [(z, names[z], come) for z, come in ((was, False), (now, True)) if z in names]


def tidy(rows, now, days, people):
    """only the last days, only persons that still exist"""
    return [r for r in rows if r["ts"] > now - days * 86400 and r["who"] in people][-MOST:] if days else []
