"""Backups of the settings: as a file for the user, and those that preupgrade.sh makes on the LoxBerry before every update.
Login and password of the Apple account are in none of them."""
import json
import os
import re
import shutil
import time

TYPE, FORMAT = "woist-sicherung", 1
NAME = re.compile(r"(\d{8}-\d{6})(?:-([\d.]+))?")
TAG_REF = re.compile(r"t[0-9a-f]{12}")
UNDO_S = 7 * 86400


def make(cfg, tags, version, keys):
    """keys: also the key files of the tags and the key for Loxone"""
    cfg = json.loads(json.dumps(cfg))
    if not keys:
        cfg.pop("trigger_key", None)
    return {"type": TYPE, "format": FORMAT, "version": version, "ts": int(time.time()), "keys": bool(keys), "config": cfg, "tags": tags if keys else {}}


def opened(b):
    """a file that is brought back -> (settings, keys of the tags); ValueError with a text for the user"""
    if not isinstance(b, dict) or b.get("type") != TYPE or not isinstance(b.get("config"), dict):
        raise ValueError("Das ist keine Sicherung dieses Plugins")
    if b.get("format") != FORMAT:
        raise ValueError("Die Sicherung stammt von einer neueren Version. Aktualisiere zuerst das Plugin")
    tags = b.get("tags")
    return b["config"], tags if isinstance(tags, dict) else {}


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read(folder, name):
    """one backup of the LoxBerry -> (settings, keys of the tags) or None"""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    cfg = _json(os.path.join(folder, name, "woist.json"))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("devices"), list):
        return None
    tags, d = {}, os.path.join(folder, name, "tags")
    for f in os.listdir(d) if os.path.isdir(d) else ():
        ref, ext = os.path.splitext(f)
        data = _json(os.path.join(d, f)) if ext == ".json" and TAG_REF.fullmatch(ref) else None
        if data:
            tags[ref] = data
    return cfg, tags


def listed(folder):
    """newest first"""
    out = []
    for name in sorted(os.listdir(folder), reverse=True) if os.path.isdir(folder) else ():
        b = read(folder, name)
        if b:
            m = NAME.fullmatch(name)
            count = lambda k: len(b[0][k]) if isinstance(b[0].get(k), list) else 0  # noqa: E731
            out.append({"name": name, "ts": int(time.mktime(time.strptime(m[1], "%Y%m%d-%H%M%S"))), "version": m[2] or "", "devices": count("devices"), "zones": count("zones")})
    return out


def clear(folder):
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        if NAME.fullmatch(name):
            shutil.rmtree(os.path.join(folder, name))
