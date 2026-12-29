#!/bin/bash
# Runs as user loxberry after the files have been copied
PNAME=$2
PFOLDER=$3
PVERSION=$4
LBHOME=${5:-$LBHOMEDIR}
BIN="$LBHOME/bin/plugins/$PFOLDER"
DATA="$LBHOME/data/plugins/$PFOLDER"
KEEP="$LBHOME/data/plugins/$PFOLDER.upgrade"

echo "<INFO> Installiere $PNAME $PVERSION"
chmod +x "$BIN/woist.py" "$BIN/woist.sh"
mkdir -p "$DATA" "$LBHOME/log/plugins/$PFOLDER"
chmod 700 "$DATA"
chmod 600 "$LBHOME/config/plugins/$PFOLDER/woist.json" 2>/dev/null
for x in venv session tags account.json state.json places.json journal.json before_restore.json; do
    [ -e "$KEEP/$x" ] && [ ! -e "$DATA/$x" ] && mv "$KEEP/$x" "$DATA/$x"
done
echo "<INFO> Bibliotheken einrichten (dauert beim ersten Mal ein paar Minuten)"
if ! LBHOMEDIR="$LBHOME" PYTHONUTF8=1 python3 "$BIN/woist.py" setup; then
    echo "<WARNING> Noch nicht einsatzbereit - im Plugin unter 'Einstellungen' die Einrichtung erneut starten"
fi
exit 0
