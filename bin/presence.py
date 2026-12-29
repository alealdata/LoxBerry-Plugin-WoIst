"""Is a person at home? Several devices of a person together give one answer. Pure calculation, no files, no network."""
MODES = ("any", "all", "count")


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


def within(now, start, end):
    """is the minute of the day between two times "HH:MM"? Also across midnight"""
    a, b = (int(x[:2]) * 60 + int(x[3:]) for x in (start, end))
    return a <= now < b if a <= b else now >= a or now < b
