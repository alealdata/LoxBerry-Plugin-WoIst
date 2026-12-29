#!/bin/bash
# Runs after an upgrade (after postinstall): bring the settings back
PFOLDER=$3
LBHOME=${5:-$LBHOMEDIR}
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
if [ -f "$KEEP/woist.json" ]; then
    if cp -p "$KEEP/woist.json" "$CFG" && cmp -s "$KEEP/woist.json" "$CFG"; then
        rm -f "$KEEP/woist.json"
        echo "<OK> Einstellungen zurueckgespielt"
    else
        echo "<WARNING> Einstellungen konnten nicht zurueckgespielt werden - Sicherung liegt in $KEEP"
    fi
fi
# is everything back? Otherwise from the backup that was made a few minutes ago
LAST=$(find "$BACK" -mindepth 1 -maxdepth 1 -type d -mmin -120 2>/dev/null | sort | tail -1)
if [ -n "$LAST" ] && [ "$(count "$CFG")" -lt "$(count "$LAST/woist.json")" ]; then
    if cp "$LAST/woist.json" "$CFG" && chmod 600 "$CFG" && cmp -s "$LAST/woist.json" "$CFG"; then
        rm -f "$KEEP/woist.json"
        echo "<OK> Einstellungen aus dem Backup zurueckgeholt"
    else
        echo "<WARNING> Einstellungen fehlen. Das Backup liegt in $LAST"
    fi
elif [ -n "$LAST" ]; then
    echo "<OK> Geraete und Zonen geprueft, alles da"
fi
rmdir "$KEEP" 2>/dev/null
exit 0
