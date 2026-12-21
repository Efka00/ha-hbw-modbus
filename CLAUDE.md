# ha-hbw-modbus – Hinweise für Claude

Custom Integration `hbw_modbus` für Home Assistant: HBW-Module (umgeflashte
Arduino-Nano-Knoten) am RS485-Bus über Modbus RTU. Installiert über den
Marketplace (HACS). Sprache im Code, in der Oberfläche und im Chat: Deutsch.

## Tests

    pip install -r requirements_test.txt
    pytest -q --timeout=60 -p no:cacheprovider

In GitHub laufen sie bei jedem Push (`.github/workflows/tests.yml`: pytest,
hassfest, HACS).

## Ablauf einer Änderung (geht komplett aus einem Claude-Chat)

1. Code ändern, Tests ergänzen und laufen lassen.
2. Änderung im `CHANGELOG.md` unter „## Unveröffentlicht“ eintragen.
3. Für ein Release: Version in `custom_components/hbw_modbus/manifest.json`
   hochzählen und „## Unveröffentlicht“ in „## vX.Y.Z (JJJJ-MM-TT)“
   umbenennen. Dieser Abschnitt wird zum Release-Text.
4. Commit auf `main`, mit `Co-Authored-By`-Zeile. Erst pushen, wenn Martin
   zugestimmt hat.
5. Nach dem Push legt der Job `release` in `tests.yml` Tag und Release
   `vX.Y.Z` selbst an – nur wenn pytest, hassfest und HACS grün sind und es die
   Version noch nicht gibt. Keinen Tag pushen und kein Release per API anlegen:
   beides ist aus Chat-Sitzungen gesperrt.
6. Prüfen über REST (GraphQL ist gesperrt):
   `gh api repos/Efka00/ha-hbw-modbus/actions/runs?per_page=3` und
   `gh api repos/Efka00/ha-hbw-modbus/releases --jq '.[0].tag_name'`.
7. Update in HA über den Marketplace, danach Neustart. Snapshot macht Martin
   selbst; ohne sein OK nicht neu starten.

## Symbol

`custom_components/hbw_modbus/brand/icon.png` (256 px) und `icon@2x.png`
(512 px): oranger Hintergrund (#E8833A), rote und weiße Busleitung, drei
weiße Module. Gleiches Orange wie bei ha-rollladen.
