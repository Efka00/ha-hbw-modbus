# Änderungen

Neueste zuerst. Nach jedem Update Home Assistant neu starten.

## v1.2.0 (2026-12-21)

- **Symbol in Orange:** Hintergrund orange statt blau, die obere Busleitung
  rot statt gelb (Gelb ging auf Orange unter).
- **Zählermodul HBW-MB-S0 entfernt:** Es wird nicht gebaut, S0-Zähler laufen
  über ESPHome. Weg sind die Zähler-Entitäten, „Konfigurieren“ (Impulse pro
  kWh) am Modul, die Aktion `hbw_modbus.set_meter_reading` und die IDs
  21–29. „Bus durchsuchen“ fragt dadurch nur noch die IDs 1–19 und 247 ab,
  die Erkennung eines Moduls braucht eine Anfrage weniger (kein IR7 mehr).

## v1.1.0 (2026-12-10)

- **Firmware-Update über den Bus:** am Bus-Gerät „Konfigurieren“ → HEX-Datei
  hochladen; HA erkennt an der Kennung, zu welchen Modulen sie passt. Update-
  Anzeige je Modul mit Fortschritt, „Alle Module aktualisieren“ am Bus-Gerät.
  Braucht den Bus-Bootloader (einmalig per ISP) und Firmware ab Sw v1.13,
  Bl v1.09, S0 v1.04.
- **Sperre je Rollladen** (z. B. Fensterputzen): Fahrbefehle aus HA werden
  ignoriert, Stopp geht immer; hebt sich nach 4 h selbst auf.
- **Invertiert** je Kanal und **Rollladen-Kanäle** am Schaltmodul in HA.
- **Geschätzter Verbrauch:** Leistung je Kanal eintragen → Leistung und
  Energie fürs Energie-Dashboard.
- **Neustart-Meldungen:** Stromausfall im Verteiler (ab 3 Modulen eine
  Meldung, `kind: power`), einzelne Module ohne Strom, mit Unterspannung oder
  Watchdog (`kind: restart`). Neustart-Grund „Bootloader“.
- Ab Firmware Sw v1.13 / Bl v1.09: **Nach Stromausfall** je Kanal (letzter
  Zustand, aus, ein), **Sammelbefehle** (mehrere Kanäle in einem Telegramm),
  **Schaltspiele** je Relais (in HA dauerhaft summiert), **Relais-Test** für
  Rollläden je Rollladen und je Modul.

## v1.0.1 (2026-12-09)

- Behoben: „Konfigurieren“ (Impulse pro kWh, Mindestleistung) erschien bei
  jedem Eintrag, auch beim Bus und bei Schalt- und Rollladenmodulen. Jetzt
  nur noch beim Zählermodul.
- Laufzeit als „12 d 3 h 15 min“ statt als Stunden. Der Wert ändert sich
  nur noch einmal pro Minute.

## v1.0.0 (2026-12-09)

Erste stabile Version: Die Integration läuft auf einem Bus mit elf Modulen
produktiv.

- **Gateway-Adresse ändern:** „Neu konfigurieren“ am Bus oder an einem
  Modul stellt alle Einträge des Gateways auf eine neue IP-Adresse oder
  einen neuen Port um. Umgestellt wird erst, wenn unter der neuen Adresse
  ein Modul antwortet. Entitäts-IDs, Namen, Dashboards und Automationen
  bleiben.
- **Sicherung sichtbar:** Diagnosesensor „Sicherung der Einstellungen“ je
  Modul mit dem Zeitpunkt der letzten Änderung.
- Eigenes Logo der Integration (ab Home Assistant 2026.3).
- README für neue Nutzer überarbeitet, dieses Changelog.

## v0.17.0 (2026-12-09)

- CRC-Fehler zurücksetzen: Knopf je Modul und am Bus-Gerät für alle Module.
  Der Nullpunkt liegt in HA, übersteht Neustarts und braucht keinen
  Busverkehr.

## v0.16.0 (2026-11-15)

- **Notbetrieb** (Firmware HBW-MB-Sw v1.12 / HBW-MB-Bl v1.08): Fällt HA
  länger aus, schaltet jedes Modul selbst, was je Kanal und Rollladen
  eingestellt ist. Meldung einmal über `hbw_modbus_alarm` mit
  `kind: emergency`, Diagnosesensor „Notbetrieb ausgelöst“.

## v0.15.0 (2026-11-14)

- **Gateway-Überwachung:** Sensor „Gateway“ (Verbunden, Nicht erreichbar,
  Bus stumm), eine Reparaturmeldung für das Gateway statt einer je Modul,
  Ereignisse `gateway_offline` / `gateway_online`.
- Behoben: Ein gescheiterter Verbindungsaufbau zählte als verlorene
  Antwort.

## v0.14.0 (2026-11-14)

- **Modultausch:** HA sichert die Einstellungen jedes Moduls und bietet für
  einen frischen Nano unter ID 247 „Ersatz für …“ an. Einstellungen und alte
  ID werden ins neue Modul geschrieben, der Eintrag bleibt.
- Behoben: `hbw_modbus.turn_on_for` ging nur für Kanäle vom Typ Licht.
  Zählerstände gingen beim Neuladen bis zu 60 s verloren.
- Tests und CI (pytest, hassfest, HACS-Prüfung).

## v0.13.1 (2026-11-14)

- Suche: „Neues Modul gefunden“ wechselt auf „Erledigt“, sobald die
  Rückfrage erledigt ist, spätestens nach 30 Minuten auf „Bereit“.

## v0.13.0 (2026-11-13)

- Rollläden: Position während der Fahrt aus der Wickelkennlinie berechnet
  statt jede Sekunde abgefragt, rund 90 % weniger Busanfragen.

## v0.12.0 – v0.12.2 (2026-11-13)

- **Busstatistik** (Firmware Sw v1.11 / Bl v1.07 / S0 v1.03):
  Busfehlerquote, verlorene Anfragen und Antworten.
- Firmware-Version richtig angezeigt (1.10 statt 1.16).
- „Dauer ein“: Ausschalten wird still ignoriert statt abgelehnt.
- Behoben: Nach dem Neuladen eines Moduls konnten andere Module dauerhaft
  ausfallen.

## v0.11.0 – v0.11.1 (2026-11-12)

- Einlernfahrt für Rollläden in HA, Typ je Kanal (Schalter oder Licht).
- Verlorene Befehle werden einmal wiederholt.

## v0.10.0 (2026-11-12)

- Ausfälle sichtbar: Sensor „Verbindung“, Reparaturmeldungen bei Ausfall
  und Busstörungen, Ereignis `hbw_modbus_alarm`.

## v0.9.0 (2026-11-12)

- „Dauer ein“ je Kanal (Firmware HBW-MB-Sw v1.10).

## v0.8.0 – v0.8.2 (2026-11-08 – 11)

- Rollladenmodul HBW-MB-Bl.
- Nicht erreichbare Module blockieren die Verbindung nicht mehr.
- Befehle haben Vorrang vor Abfragen.

## v0.6.0 – v0.7.0 (2026-11-08)

- Bus-Gerät mit „Neues Modul suchen“ und „Bus durchsuchen“, Rückfrage und
  ID-Vergabe, Sensor „Suche“. Feste ID-Bereiche (1–19, 21–29).
- Zählermodul: Mindestleistung.

## v0.1.1 – v0.5.0 (2026-11-07)

- Erste Versionen: Schaltmodul, Gerätestruktur wie bei HM485, Zählermodul
  HBW-MB-S0, Rollladen auf dem Schaltmodul mit Einstellungen.
