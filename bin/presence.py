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
