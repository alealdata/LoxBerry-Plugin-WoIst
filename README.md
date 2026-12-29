# LoxBerry-Plugin „Wo ist?“

Meldet Loxone, ob iPhone, Apple Watch, iPad, Mac und AirPods zu Hause sind, dazu Zone, Entfernung und Akku. Loxone kann ein Gerät klingeln
lassen. Eine Karte zeigt alle Geräte und Zonen. AirTags und Eigenbau-Tags gehen mit ihrer Schlüsseldatei.

- **Anwesenheit je Person** aus mehreren Geräten: iPhone oder Watch, iPhone und Watch, mindestens zwei von drei. Dazu „Jemand zu Hause“ und „kommt gerade heim“
- **WLAN als zweiter Nachweis**, damit die Ankunft schneller bemerkt wird
- **Handy suchen** je Person, **Akku-Warnung** am Abend
- **Tracking bei Bedarf:** Weg eines Geräts auf der Karte, für höchstens 4 Stunden
- **Akkuschonend:** seltenere Abfragen, wenn alle zu Hause sind, und nachts
- **Zonen** direkt auf der Karte anlegen, verschieben und löschen
- **Werte** per MQTT oder UDP, Vorlagen für Loxone Config
- **Sicherung** als Datei und automatisch vor jedem Update

**Voraussetzungen:** LoxBerry 3 oder 4 mit Debian 12 oder 13, 64 Bit, Internetzugang. Apple-Account mit Zwei-Faktor-Code.

## Einrichten

1. ZIP in der Plugin-Verwaltung installieren. Die Bibliotheken werden dabei geladen.
2. Plugin öffnen, bei Apple anmelden, Code eingeben.
3. Geräte auswählen, Zuhause auf der Karte festlegen und unter „Anwesenheit“ die Geräte je Person verknüpfen.
4. Vorlage unter „Loxone“ laden und in Loxone Config importieren.

## Gut zu wissen

- Apple bietet keine offizielle Schnittstelle. Das Plugin nutzt den Webzugang von iCloud; er kann sich jederzeit ändern.
- Die Werte kommen mit Minuten Verzögerung. Nicht für Türen, Tore oder Alarmanlagen verwenden.
- AirTags: Schlüssel lassen sich laut FindMy.py nur auf einem Mac exportieren, unter macOS 26 derzeit gar nicht. Einzelheiten in der Hilfe.
- Updates meldet oder installiert die Plugin-Verwaltung von LoxBerry, je nach Einstellung.
- Standorte sind personenbezogene Daten. Geräte anderer nur mit deren Einverständnis aufnehmen.

## Aufbau

| Datei | Aufgabe |
|---|---|
| `bin/woist.py` | Dienst: Abfrage, MQTT, UDP, Vorlagen, Einrichtung |
| `bin/cloud.py` | Apple-Geräte über iCloud (pyicloud) |
| `bin/tags.py` | Tags (FindMy.py) |
| `bin/geo.py`, `bin/presence.py` | Zonen, Anwesenheit je Person |
| `bin/wifi.py` | iPhones im Heimnetz erkennen |
| `bin/backup.py` | Sicherung und Backups |
| `bin/address.py` | Anschrift über OpenStreetMap, anfangs aus |
| `webfrontend/htmlauth` | Oberfläche, spricht über einen lokalen Socket mit dem Dienst |

Tests: `python -m unittest discover -s tests`. ZIP bauen: `build.ps1`.
