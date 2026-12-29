"""Is a person at home? Several devices of a person together give one answer. Pure calculation, no files, no network."""
import math

WALK = 2                     # metres per second, slower is on foot or a stop
LEARNED = 3                  # so many values of the own trips are needed
MODES = ("any", "all", "count")
NOT_COMING = 999             # minutes. Higher than any limit in Loxone, so "at most 20" is enough there


def decide(mode, count, homes):
    """homes: 1, 0 or None (unknown) of each device -> 1, 0 or None when the unknown ones could still turn the answer"""
    if not homes:
        return None
    need = {"any": 1, "all": len(homes)}.get(mode, max(1, min(count, len(homes))))
    sure = sum(1 for h in homes if h)
    if sure >= need:
        return 1
    return None if sure + sum(1 for h in homes if h is None) >= need else 0


def way_home(trail):
    """the part from the turning point on. The way there must not count, it came past the same distances"""
    if not trail:
        return []
    far = max(m for _, m in trail)
    return trail[max(i for i, x in enumerate(trail) if x[1] == far):]


def coming(trail, now, fresh_s):
    """trail: [[time, metres from home], ...], oldest first. 1 when the way home got clearly shorter and still does"""
    way = way_home(trail)
    if len(way) < 2 or now - way[-1][0] > fresh_s:
        return 0
    far, last = way[0][1], way[-1][1]
    return int(far - last >= max(1000, 0.2 * far) and last <= min(m for _, m in way[:-1]) + 300)


def usual(metres, trips):
    """speed towards home in m/s, as the crow flies: from the own trips at a similar distance, otherwise a rough value for a car"""
    near = sorted(m / t for m, t in trips if metres / 2 <= m <= metres * 2)
    if len(near) >= LEARNED:
        return near[len(near) // 2], True
    km = metres / 1000
    return (6 + 8 * min(1, max(0, km - 5) / 25) + 6 * min(1, max(0, km - 30) / 70)), False


def eta(trail, now, fresh_s, trips=()):
    """minutes until the arrival, NOT_COMING when nobody is on the way. trips: [[metres, seconds until the arrival], ...] of earlier
    ways home. Distances are as the crow flies, but the speed is measured the same way, so detours cancel each other out"""
    if not coming(trail, now, fresh_s):
        return NOT_COMING
    way = way_home(trail)
    ts, last = way[-1]
    legs = [(a[1] - b[1], max(1, b[0] - a[0])) for a, b in zip(way, way[1:])]
    moving = [x for x in legs if x[0] / x[1] >= WALK][-3:]                 # a break or a stop on the way says nothing about the rest
    if moving:
        speed, (normal, own) = sum(m for m, _ in moving) / sum(t for _, t in moving), usual(last, trips)
        # one part alone may hide a stop between two queries. The more parts there are, the more the trip speaks for itself
        n = len(moving) / (2 if own else 1)
        speed = (n * speed + normal) / (n + 1)
    else:
        speed = (way[0][1] - last) / max(1, ts - way[0][0])                # on foot
    return min(NOT_COMING - 1, max(1, math.ceil((last / max(speed, 0.1) - (now - ts)) / 60)))


def learn(trail, arrived, trips):
    """a way home is over -> trips with what it teaches. Only distances and times, no places. The arrival was somewhere between the
    last position outside and the first one at home"""
    way = way_home(trail)
    if len(way) < 2 or not coming(trail, way[-1][0], 1) or not 0 < arrived - way[-1][0] <= 900:
        return trips
    end = (way[-1][0] + arrived) / 2
    new = [[m, round(end - t)] for t, m in way[1:] if m >= 1500 and WALK <= m / max(1, end - t) <= 45]
    return (trips + new[-4:])[-60:]


def house(state, anyone, now, wait_s):
    """state: {"empty": bool, "since": time everybody is out or None} -> (new state, "first", "last" or None). A short gap counts as
    nothing, and the first one only comes after the last one has gone"""
    if anyone is None:
        return state, None
    if "empty" not in state:                                 # the first answer is no event
        return {"empty": not anyone, "since": None}, None
    if anyone:
        return {"empty": False, "since": None}, "first" if state["empty"] else None
    if state["empty"]:
        return state, None
    since = min(state.get("since") or now, now)
    return ({"empty": True, "since": None}, "last") if now - since >= wait_s else ({"empty": False, "since": since}, None)


def within(now, start, end):
    """is the minute of the day between two times "HH:MM"? Also across midnight"""
    a, b = (int(x[:2]) * 60 + int(x[3:]) for x in (start, end))
    return a <= now < b if a <= b else now >= a or now < b
