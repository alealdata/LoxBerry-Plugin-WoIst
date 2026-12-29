# Fremde Software und Marken

Das Plugin steht unter der MIT-Lizenz ([LICENSE](LICENSE)). Das Paket enthält die Kartenbibliothek Leaflet
([Lizenz](webfrontend/htmlauth/leaflet-LICENSE.txt)), sonst keine fremden Programme. Bei der Installation lädt der
LoxBerry die Bibliotheken direkt von PyPI. Ihre Lizenztexte liegen danach unter `data/plugins/woist/venv/lib/python3.*/site-packages/*.dist-info/`.

| Bestandteil | Lizenz |
|---|---|
| [pyicloud](https://github.com/timlaing/pyicloud) | MIT |
| [FindMy.py](https://github.com/malmeloo/FindMy.py) (nur für Tags) | MIT |
| [Leaflet](https://leafletjs.com) 1.9.4 | BSD-2-Clause |
| Kartenbilder: © OpenStreetMap-Mitwirkende, nur beim Öffnen der Karte geladen | ODbL |
| Anschriften: Nominatim, © OpenStreetMap-Mitwirkende, nur wenn eingeschaltet | ODbL |
| paho-mqtt | EPL-2.0 oder EDL-1.0 |

Deren eigene Abhängigkeiten bringen ihre Lizenzen selbst mit. Nur für Tags lädt FindMy.py bei der ersten Anmeldung Programmteile von
Apple nach. Sie gehören Apple und sind nicht Teil dieses Plugins.

Apple, iPhone, Apple Watch, AirTag, AirPods, iCloud und „Wo ist?“ sind Marken der Apple Inc., Loxone gehört der Loxone Electronics GmbH.
Das Plugin ist mit keinem dieser Unternehmen verbunden und wird von keinem unterstützt.
