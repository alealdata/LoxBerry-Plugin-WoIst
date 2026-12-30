#!/bin/bash
# Runs before an upgrade: stop the service, keep settings, login, tag keys and libraries
PFOLDER=$3
LBHOME=${5:-$LBHOMEDIR}
DATA="$LBHOME/data/plugins/$PFOLDER"
KEEP="$LBHOME/data/plugins/$PFOLDER.upgrade"
CFG="$LBHOME/config/plugins/$PFOLDER/woist.json"
BACK="$LBHOME/data/plugins/$PFOLDER.backup"

# devices and zones in a settings file; -1: missing or broken
count() {
    python3 - "$1" 2>/dev/null <<'PY' || echo -1
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    c = json.load(f)
print(len(c.get("devices") or []) + len(c.get("zones") or []))
PY
}
umask 077
# an earlier update was cut off: the settings still lie there, and the empty ones of now must not replace them
if [ "$(count "$KEEP/woist.json")" -gt 0 ] && [ "$(count "$CFG")" -le 0 ]; then
    cp -p "$KEEP/woist.json" "$CFG" && echo "<OK> Einstellungen aus einem abgebrochenen Update uebernommen"
fi
TAGS="$DATA/tags"
[ -d "$TAGS" ] || TAGS="$KEEP/tags"
# settings and tag keys: the last five backups stay. Without a backup the update does not start
if [ "$(count "$CFG")" -gt 0 ]; then
    OLD=$(sed -n 's/^VERSION = "\([0-9.]*\)".*/\1/p' "$LBHOME/bin/plugins/$PFOLDER/woist.py" 2>/dev/null | head -1)
    NEW="$BACK/$(date +%Y%m%d-%H%M%S)${OLD:+-$OLD}"
    if mkdir -p "$NEW" && cp -p "$CFG" "$NEW/woist.json" && cmp -s "$CFG" "$NEW/woist.json" && { [ ! -d "$TAGS" ] || cp -rp "$TAGS" "$NEW/tags"; }; then
        rm -f "$NEW/tags/account.json" "$NEW/tags/anisette.bin"      # no login data in the backup
        ls -1d "$BACK"/*/ | sort -r | tail -n +6 | while read -r d; do rm -rf "$d"; done
        echo "<OK> Backup der Einstellungen angelegt"
    else
        rm -rf "$NEW"
        echo "<FAIL> Backup der Einstellungen nicht moeglich (Speicher voll?). Das Update wird nicht ausgefuehrt, es bleibt alles, wie es ist"
        exit 2
    fi
fi
LBHOMEDIR="$LBHOME" bash "$LBHOME/bin/plugins/$PFOLDER/woist.sh" stop keep >/dev/null 2>&1
mkdir -p "$KEEP"
[ -s "$CFG" ] && cp -p "$CFG" "$KEEP/woist.json"
for x in venv session tags account.json state.json places.json journal.json before_restore.json; do
    [ -e "$DATA/$x" ] && { rm -rf "${KEEP:?}/$x"; mv "$DATA/$x" "$KEEP/$x"; }
done
exit 0
