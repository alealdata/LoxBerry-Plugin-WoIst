"""Is a person at home? Several devices of a person together give one answer. Pure calculation, no files, no network."""
import math

ETA_S = 1800                 # the speed of the last half hour counts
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


def coming(trail, now, fresh_s):
    """trail: [[time, metres from home], ...], oldest first. 1 when the way home got clearly shorter and still does"""
    if len(trail) < 2 or now - trail[-1][0] > fresh_s:
        return 0
    last, before = trail[-1][1], [m for _, m in trail[:-1]]
    far = max(before)
    return int(far - last >= max(1000, 0.2 * far) and last <= min(before) + 300)


def eta(trail, now, fresh_s):
    """minutes until the arrival, NOT_COMING when nobody is on the way. Distances are as the crow flies, but the speed is measured the
    same way, so detours cancel each other out"""
    if not coming(trail, now, fresh_s):
        return NOT_COMING
    (ts, last), before = trail[-1], trail[:-1]
    far = max(m for _, m in before)
    way = before[max(i for i, x in enumerate(before) if x[1] == far):]                       # from the turning point on
    ref = next((x for x in way if ts - x[0] <= ETA_S), way[-1])
    speed = max((ref[1] - last) / max(1, ts - ref[0]), 0)
    if speed < 1:                                            # traffic jam or a break: the average of the whole way
        speed = (far - last) / max(1, ts - way[0][0])
    return min(NOT_COMING - 1, max(1, math.ceil((last / max(speed, 0.1) - (now - ts)) / 60)))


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
