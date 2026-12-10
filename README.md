# HBW Modbus für Home Assistant

Integration für Homematic-Wired-Homebrew-Module (HBW), die mit der
Modbus-RTU-Firmware **HBW-MB** laufen (Arduino Nano mit MAX485 am
RS485-Bus). Die Module hängen über ein Modbus-TCP-Gateway im Netz, z. B.
einen Waveshare RS485 TO ETH im Modus „Modbus TCP to RTU“.

Jedes Modul wird ein eigenes Gerät in Home Assistant. Kein YAML, kein
MQTT-Broker, keine weitere Software.

**Was die Integration kann:**

- Schaltmodule (Schalter oder Licht je Kanal, Timer, „Dauer ein“),
  Rollladenmodule und Rollläden auf Schaltmodulen (Position, Einstellungen,
  Einlernfahrt), S0-Zählermodule (Zählerstand und Leistung fürs
  Energie-Dashboard)
- Module am Bus suchen und einrichten, neuen Modulen eine ID vergeben
- Notbetrieb: Module schalten selbst, wenn HA länger ausfällt
- Modul tauschen mit allen Einstellungen, ohne Entitäten neu anzulegen
- Firmware-Update der Module über den Bus, direkt aus HA
- Überwachung von Gateway, Modulen und Busqualität mit Reparaturmeldungen,
  Meldung bei Stromausfall im Verteiler und einem Ereignis für
  Push-Nachrichten

**Inhalt:** [Installation](#installation) ·
[Module hinzufügen](#module-hinzufügen) ·
[Schaltmodul](#schaltmodul-hbw-mb-sw) ·
[Rollladenmodul](#rollladenmodul-hbw-mb-bl) ·
[Notbetrieb](#notbetrieb-ab-firmware-hbw-mb-sw-v112--hbw-mb-bl-v108) ·
[Zählermodul](#zählermodul-hbw-mb-s0) · [Betrieb](#betrieb) ·
[Modul tauschen](#modul-tauschen) ·
[Gateway-Adresse ändern](#gateway-adresse-ändern) ·
[Firmware-Update](#firmware-update-über-den-bus) ·
[Ausfälle und Störungen](#ausfälle-und-störungen) ·
[Änderungen](CHANGELOG.md)

## Installation

Über den Marketplace (früher HACS): Marketplace → ⋮ → Benutzerdefinierte
Repositories → `Efka00/ha-hbw-modbus`, Typ „Integration“. Dann „HBW
Modbus“ herunterladen und Home Assistant neu starten.

## Module hinzufügen

### Automatisch über den Bus (empfohlen)

Ist ein Modul eingerichtet, bietet HA den **Bus** des Gateways als
„Gefunden“ an (oder von Hand: Integration hinzufügen → „HBW Modbus“ →
„Bus hinzufügen“). Das Bus-Gerät `HBW-Bus 192.168.1.42` hat zwei Knöpfe:

| Knopf | Was passiert |
|---|---|
| Neues Modul suchen | eine Anfrage an die Service-ID 247 – dort meldet sich ein frisch geflashter Nano |
| Bus durchsuchen | die IDs 1–19, 21–29 und 247 außer den schon eingerichteten, je höchstens 0,3 s (zusammen höchstens etwa 10 s) |

Von sich aus fragt der Bus nichts ab: Ein Modbus-Modul antwortet nur, wenn
es gefragt wird, und der Bus soll schlank bleiben. Der Sensor **Suche** am
Bus-Gerät zeigt, was gerade passiert: „Läuft“ (Attribut Fortschritt, z. B.
12/29), danach „Nichts gefunden“, „Neues Modul gefunden“ oder „Gefunden,
nicht einrichtbar“ (es hat sich etwas gemeldet, das HA nicht einrichten
kann: ein in HA ignoriertes Modul, ein fremdes Modbus-Gerät oder eine
unvollständige Antwort); das Ergebnis steht im Attribut „Ergebnis“ und
zusätzlich in einer Benachrichtigung. „Neues Modul gefunden“ wechselt auf
**Erledigt**, sobald die Rückfrage erledigt ist (eingerichtet, ersetzt oder
ignoriert; das Ergebnis nennt die IDs), spätestens nach 30 Minuten auf
**Bereit** – das ist auch der Zustand vor der ersten Suche. Die
Benachrichtigung verschwindet dabei.

Gefundene Module erscheinen unter Einstellungen → Geräte & Dienste als
„Gefunden“ und werden erst nach **Rückfrage** eingerichtet:

- Modul mit eigener ID (z. B. ein umgeflashtes HBW-Modul, das seine
  A-Nummer übernommen hat): bestätigen, fertig.
- Modul unter ID 247: Die Rückfrage schlägt die nächste freie ID vor
  (Schalt- und Rollladenmodule 1–19, Zähler 21–29). Vor dem Schreiben
  prüft die Integration, dass am Bus niemand unter der neuen ID antwortet;
  danach, dass das Modul unter ihr antwortet.
- Antwortet gerade ein Modul derselben Art nicht, fragt HA zuerst
  „Ersatz für ein ausgefallenes Modul“ oder „Neues Modul: ID vergeben“ –
  siehe [Modul tauschen](#modul-tauschen).

**Vergabe der IDs:** 1–19 für Schalt- und Rollladenmodule (A-Nummer =
ID, `HBWMB_A01` …), 21–29 für Zähler (`HBWMB_S01` = ID 21 …). Die ID 0 ist
der Broadcast an alle Module.

Neue Nanos nacheinander anschließen: Zwei Module unter ID 247 antworten
gleichzeitig und stören sich.

### Von Hand

Integration hinzufügen → „HBW Modbus“ → „Modul hinzufügen“:

| Feld | Inhalt |
|---|---|
| Gateway | IP oder Name des Modbus-TCP-Gateways |
| Port | meist 502 |
| Modbus-ID | ID des Moduls (1–247) |
| Name | optional, Name des Modulgeräts (leer = `HBWMB_A` + Modbus-ID, z. B. `HBWMB_A03`; Zählermodule ab ID 21 = `HBWMB_S01`) |

Die Integration liest Firmware-Version, Kanalzahl und Modultyp aus dem
Modul. Je Modul entsteht ein Eintrag, alle Module an einem Gateway teilen
sich eine Verbindung.

## Schaltmodul (HBW-MB-Sw)

Aufgebaut wie die bisherigen HM485-Geräte:

| Gerät | Geräte-Informationen | Entitäten |
|---|---|---|
| Modul, Name `HBWMB_A03` (A + Modbus-ID) | „HBW-MB-Sw (12 Kanäle) von HM485MB“, Firmware-Version | Verbindung; Diagnose: Laufzeit, CRC-Fehler; ab Firmware v1.08 zusätzlich Neustart-Grund, Watchdog-Neustarts, Starts, Betriebsspannung; ab v1.11 Busfehlerquote, verlorene Anfragen/Antworten; ab v1.12 „Notbetrieb nach“ (Konfiguration) und „Notbetrieb ausgelöst“. Konfiguration: Rollladen Motor-Kanal, Richtungs-Kanal, „Richtungskanal an“ (siehe unten); Firmware (Update-Anzeige) |
| je Kanal, Name `HBWMB_A03 Kanal n` | „HBWMB_A03 von HM485MB“, verbunden über das Modul | Schalter oder Licht (siehe Typ). `switch.toggle` schaltet im Modul selbst um. Attribut `timer_remaining`: Restzeit des Ausschalt-Timers in s. Konfiguration: Typ, Dauer ein (ab v1.10), Bei Ausfall (ab v1.12), Invertiert, Leistung bei Ein, Nach Stromausfall (ab v1.13). Diagnose: Schaltspiele (ab v1.13). Mit eingetragener Leistung: Leistung und Energie (geschätzt) |

Die Kanalgeräte lassen sich wie gewohnt umbenennen, z. B. in
„EG_AK_BL_Decke“.

**Rollladen auf zwei Kanälen:** Ist am Modul ein Rollladen eingerichtet
(HR4 Motor, HR5 Richtung, siehe Firmware), gibt es für diese beiden Kanäle
kein Kanalgerät. Stattdessen erscheint das Gerät `HBWMB_A03 Rollladen` mit
einem Rollladen (Auf, Ab, Stopp, Position). Fahrlogik, Kennlinie und
Schutzpausen laufen im Modul. Solange die Position nach dem Einrichten oder
einem Neustart während der Fahrt unbekannt ist, zeigt HA keine Position an;
die erste Fahrt in eine Endlage macht sie wieder bekannt. Während einer
Fahrt rechnet die Integration die Position selbst fort – mit derselben
Wickelkennlinie wie das Modul (`blindcalc.py`, gegen den Firmware-Code
getestet) – und fragt das Modul erst bei der berechneten Ankunft wieder ab.
Das spart pro Fahrt rund 90 % der Busanfragen, wichtig wenn viele Rollläden
gleichzeitig fahren. Die Endposition kommt immer aus dem Modul; unterwegs
kann die Anzeige um 1–2 % abweichen (Relaispausen vor dem Anlauf). Nur
während einer Einlernfahrt fragt sie jede Sekunde ab. Positionen: 0 % = zu, 10 % = Lüftungsschlitze
ganz offen (ab Firmware HBW-MB-Sw v1.09 / HBW-MB-Bl v1.06, vorher 1 %),
50 % = Endleiste in der Fenstermitte, 100 % = auf. Dafür muss die „Zeit
bis Endleiste hebt ab“ eingestellt sein.

Am Rollladengerät stehen unter „Konfiguration“ die Einstellungen, die das
Modul speichert:

| Einstellung | Bereich | Bedeutung |
|---|---|---|
| Fahrzeit auf / zu | 1–600 s | gesamte Fahrzeit ab Motorstart |
| Zeit bis Endleiste hebt ab | 0–600 s | Schlitzphase beim Auffahren, 0 = keine |
| Zeit bis Endleiste in der Mitte | 0–600 s | Kennlinie (Wickelradius), 0 = linear |
| Totzeit beim Anlauf | 0–5 s | Zeit ohne Bewegung nach Motorstart |
| Endlagenzuschlag | 0–100 % | Nachlauf an den Endlagen, Standard 10 % |
| Referenzfahrt nach Zwischenfahrten | 0–1000 | nach so vielen Fahrten ohne Endlage erst in eine Endlage, 0 = aus |
| Bei Ausfall | Nichts / Auffahren / Zufahren | [Notbetrieb](#notbetrieb-ab-firmware-hbw-mb-sw-v112--hbw-mb-bl-v108), ab Firmware HBW-MB-Sw v1.12 / HBW-MB-Bl v1.08 |

**Rollladen-Kanäle einrichten:** Am Modulgerät unter „Konfiguration“
wählst du „Rollladen: Motor-Kanal“, „Rollladen: Richtungs-Kanal“ und, was
„Richtungskanal an“ bedeutet (zu oder auf). Das geht nur im Stillstand;
sobald beide Kanäle gesetzt sind, lädt der Eintrag neu und aus den beiden
Kanalgeräten wird das Rollladengerät. „Kein Rollladen“ macht es rückgängig.

**Invertiert:** Für Relais, deren Ruhekontakt die Last schaltet. Achtung:
Das Relais kippt beim Umschalten sofort, der angezeigte Zustand des Kanals
bleibt gleich.

**Nach Stromausfall (ab v1.13):** je Kanal „Letzter Zustand“, „Aus“ oder
„Ein“ – etwa Licht aus, Steckdosen wie vorher. Gilt nur, wenn die Relais
wirklich ohne Strom waren; nach einem Neustart ohne Reset (Watchdog,
Firmware-Update) bleibt alles, wie es war.

**Schalten mehrerer Kanäle (ab v1.13):** Schaltet HA mehrere Kanäle eines
Moduls auf einmal, etwa „alle Lichter aus“, wird daraus ein einziges
Telegramm. Die Firmware schaltet ein mit 30 ms Abstand je Kanal (schont den
Sicherungsautomaten), aus sofort.

**Schaltspiele (ab v1.13):** Wie oft ein Relais geschaltet hat. Das Modul
zählt seit seinem Start, HA liest einmal pro Minute und summiert dauerhaft
– auch über Neustarts von Modul und HA hinweg.

**Geschätzter Verbrauch:** Unter „Leistung bei Ein“ trägst du ein, was die
Last am Kanal zieht (z. B. 12 W). Dann gibt es „Leistung (geschätzt)“ und
„Energie (geschätzt)“ in kWh fürs Energie-Dashboard, gerechnet aus der
Einschaltzeit. Gemessen wird nichts; für Lampen mit fester Leistung passt
es gut, für Kanäle mit „Dauer ein“ hinter einer Zigbee-Lampe nicht. 0 W =
keine Schätzung (die Sensoren verschwinden).

### Typ je Kanal: Schalter oder Licht

Am Kanalgerät steht unter „Konfiguration“ die Auswahl **Typ**:
„Schalter“ (Standard) legt `switch.…` an, „Licht“ ein einfaches Licht
(ein/aus) `light.…`. Name, Gerät und Funktionen (Timer-Dienst, Dauer ein)
bleiben gleich, nur die Art der Entität wechselt; der Eintrag lädt sich
dafür kurz neu. Die Entitäts-ID ergibt sich aus dem Gerätenamen, z. B.
Gerät „EG_WZ1_LED1“ → `light.eg_wz1_led1`.

### Dauer ein (ab Firmware HBW-MB-Sw v1.10)

Für Leuchten, hinter denen eine Zigbee-Lampe sitzt und die deshalb immer
Strom brauchen: Am Kanalgerät steht unter „Konfiguration“ der Schalter
**Dauer ein**.

- Eingeschaltet geht der Kanal sofort an. Das Modul hält ihn selbst an,
  auch nach einem Stromausfall und unabhängig von Home Assistant.
- Ausschalten, Umschalten und Timer auf diesem Kanal ignoriert die
  Integration still, der Kanal bleibt an. So laufen Automationen, Szenen und Assist („alle Lichter im
  Raum aus“) ohne Fehler weiter, nur dieser Kanal bleibt an. Das Modul
  selbst würde einen Ausschaltbefehl ebenfalls ablehnen.
- Wieder ausgeschaltet bleibt der Kanal zunächst an und lässt sich dann
  normal schalten.
- Das Attribut `always_on` am Kanalschalter zeigt die Sperre an.

### Einschalten mit Timer

Das Modul schaltet den Kanal nach der Zeit selbst wieder aus, auch ohne
Verbindung zu Home Assistant.

```yaml
action: hbw_modbus.turn_on_for
target:
  entity_id: switch.og_flur_kanal_3
data:
  seconds: 300
```

### Einlernfahrt (Rollladen)

Am Rollladengerät stehen unter „Konfiguration“ die Knöpfe **Einlernfahrt
starten**, **Marker setzen** und **Einlernfahrt abbrechen**. Der Sensor
**Einlernen** zeigt jederzeit, was gerade passiert und welcher Marker als
Nächstes kommt:

1. „Einlernfahrt starten“: Der Rollladen fährt ganz zu (Sensor: „Fährt zu
   (warten)“) und danach auf.
2. „Marker setzen“, wenn die Endleiste abhebt, wenn sie in der Fenstermitte
   steht und wenn der Rollladen oben ankommt.
3. Er fährt wieder zu: „Marker setzen“, wenn er unten ankommt.
4. Sensor „Fertig, Zeiten gespeichert“ – Fahrzeiten, „Zeit bis Endleiste
   hebt ab“ und „Mitte“ stehen jetzt in den Einstellungen.

Jeder andere Befehl bricht die Einlernfahrt ab, ebenso 5 Minuten ohne
Marker.

## Rollladenmodul (HBW-MB-Bl)

Je Modul vier Rollläden, jeder als eigenes Gerät:

| Gerät | Geräte-Informationen | Entitäten |
|---|---|---|
| Modul, Name `HBWMB_A04` (A + Modbus-ID) | „HBW-MB-Bl (4 Rollläden) von HM485MB“, Firmware-Version | Diagnose wie beim Schaltmodul (Neustart-Grund usw. ab Firmware v1.05) |
| je Rollladen, Name `HBWMB_A04 Rollladen n` | „HBWMB_A04 von HM485MB“, verbunden über das Modul | Rollladen (Auf, Ab, Stopp, Position), Gesperrt und die Einstellungen aus der Tabelle oben; ab Firmware v1.09 Relais-Test und Schaltspiele Motor/Richtung (Diagnose) |

Verhalten, Positionen und Einstellungen sind dieselben wie beim Rollladen
auf dem Schaltmodul. Je Abfrage liest die Integration alle vier Rollläden
mit einer Anfrage; die Einstellungen liest sie nur beim Start und nach
einer Einlernfahrt, Änderungen aus HA übernimmt sie direkt.

### Sperre (alle Rollläden)

Der Schalter **Gesperrt** am Rollladengerät, z. B. zum Fensterputzen:
Fahrbefehle aus HA – auch von Automationen und der Rollladensteuerung –
werden still ignoriert (Zeile im Log), Stopp geht immer, Einlernfahrt und
Relais-Test werden abgelehnt. Die Sperre hebt sich nach 4 Stunden selbst
auf (Attribut „Gesperrt bis“) und übersteht einen Neustart von HA. Der
Notbetrieb im Modul beachtet sie bewusst nicht.

### Relais-Test (ab Firmware Sw v1.13 / Bl v1.09)

Zum Prüfen der Relais **bei abgeschaltetem Laststromkreis** (Sicherung der
Motoren aus): Knopf „Relais-Test“ am Rollladengerät, am Rollladenmodul
zusätzlich „Relais-Test aller Rollläden“ (nacheinander). Das Modul schaltet
Richtungs- und Motorrelais je einmal in beide Richtungen, mit denselben
Schutzpausen wie bei einer Fahrt, rund 2,5 s je Rollladen. Die Position
bleibt; ist der Strom doch an, fährt der Rollladen nur kurz ab und wieder
auf.

## Notbetrieb (ab Firmware HBW-MB-Sw v1.12 / HBW-MB-Bl v1.08)

Ohne Home Assistant geht im Haus nichts, auch die Taster nicht. Fällt HA
länger aus, schaltet jedes Modul deshalb selbst, was dafür eingestellt ist:

- Am Modul: **Notbetrieb nach** (Minuten, Standard 30, 0 = aus). So lange
  darf HA das Modul nicht abfragen, bevor es auslöst. HA fragt alle 5 s, ein
  Neustart oder Update von HA bleibt weit darunter.
- Je Kanal des Schaltmoduls: **Bei Ausfall** – Nichts, Einschalten oder
  Ausschalten. „Dauer ein“ bleibt immer an.
- Je Rollladen: **Bei Ausfall** – Nichts, Auffahren oder Zufahren.
- Der Notbetrieb löst einmal aus, danach bleibt alles so, bis es jemand
  ändert. Was er eingeschaltet hat, bleibt an, bis du es ausschaltest.
- Kommt HA zurück, feuert für jedes ausgelöste Modul **einmal** das
  Ereignis `hbw_modbus_alarm` mit `kind: emergency`. Zu quittieren gibt es
  nichts. Der Diagnosesensor **Notbetrieb ausgelöst** zählt die Auslösungen
  seit dem Start des Moduls.
- Die Einstellungen stehen im Modul und in der Sicherung für den
  Modultausch. HA liest sie einmal beim Start, danach kein Busverkehr dafür.

## Zählermodul (HBW-MB-S0)

| Gerät | Geräte-Informationen | Entitäten |
|---|---|---|
| Modul, Name `HBWMB_S01` (Modbus-ID 21 = S01) | „HBW-MB-S0 (8 Eingänge) von HM485MB“ | Diagnose wie beim Schaltmodul |
| je Eingang, Name `HBWMB_S01 Eingang n` | „HBWMB_S01 von HM485MB“ | „Zählerstand“ in kWh (für das Energie-Dashboard, Attribut `pulses` = Impulse), „Leistung“ in W |

- **Impulse pro kWh:** Standard 1000, einstellbar unter „Konfigurieren“ am
  Eintrag (gilt für alle Eingänge des Moduls).
- **Leistung:** aus dem Abstand der letzten beiden Impulse. Kommen keine
  Impulse mehr, sinkt sie mit der Zeit seit dem letzten Impuls ab.
- **Mindestleistung:** Standard 10 W, einstellbar unter „Konfigurieren“
  (0 = aus). Leistungen darunter zeigt HA als 0 W. Mit 1 Wh pro Impuls ist
  kleine Leistung ohnehin erst nach vielen Minuten erkennbar; so fällt die
  Anzeige nach dem Abschalten in absehbarer Zeit auf 0 (bei 10 W und 1000
  Impulsen/kWh 6 Minuten nach dem letzten Impuls). Beispiel Waschmaschine:
  „fertig“, wenn die Leistung 2 Minuten lang 0 W ist. Der Zählerstand zählt
  immer alles, auch Standby unter der Mindestleistung.
- **Zählerstand angleichen:**

  ```yaml
  action: hbw_modbus.set_meter_reading
  target:
    entity_id: sensor.hbwmb_s01_eingang_1_zahlerstand
  data:
    value: 12345.678
  ```

- **Schutz vor Rücksprüngen:** Das Modul speichert seine Zählerstände nur
  alle 10 Minuten. Fällt der Strom aus, meldet es danach etwas weniger. Die
  Integration merkt sich den höchsten Stand je Eingang und schreibt ihn
  dann ins Modul zurück, damit das Energie-Dashboard keinen Sprung macht.
  Einen Zählerstand nach unten setzen deshalb nur über
  `hbw_modbus.set_meter_reading`, nicht über die USB-Konsole des Moduls.

## Betrieb

- Jedes Modul wird alle 5 s abgefragt (drei bis vier Anfragen).
- Antwortet ein Modul nicht, sind seine Entitäten „nicht verfügbar“, bis es
  wieder antwortet. Bis dahin fragt die Integration es nur noch einmal pro
  Minute ab, mit einer einzigen Anfrage und 1 s Wartezeit. So blockiert ein
  ausgefallenes oder abgeklemmtes Modul die gemeinsame Verbindung nicht für
  die anderen Module (Schaltbefehle, Suche). Antwortet es wieder, gilt
  sofort wieder der 5-s-Takt.
- Befehle haben Vorrang vor Abfragen: Schalten, Rollladen fahren und
  Einstellungen schreiben laufen vor allen wartenden Abfragen. Wartet eine
  Abfrage schon länger als 0,2 s auf ihre Antwort (z. B. von einem Modul,
  das nicht antwortet), gibt sie die Verbindung frei und wird nach dem
  Befehl neu gestellt. Eine normale Antwort (rund 30 ms) läuft vorher
  ungestört durch, damit der Befehl nicht in eine laufende Antwort am Bus
  fällt.
- Befehle warten 0,5 s auf die Quittung des Moduls. Bleibt sie aus, etwa
  weil das Telegramm am Bus gestört wurde, wird der Befehl einmal
  wiederholt (1 s Wartezeit) und im Log als Warnung „zweiter Versuch“
  vermerkt. Erst wenn auch das scheitert, meldet HA einen Fehler – nach
  höchstens rund 1,5 s. Wiederholt werden nur Befehle, die doppelt
  ausgeführt dasselbe Ergebnis haben: Ein/Aus, Timer, „Dauer ein“,
  Rollladen auf/zu/Stopp/Position, Parameter und Zählerstände. Nicht
  wiederholt werden Umschalten, Einlernen starten, Einlern-Marker und das
  Ändern der Modul-ID.
- Nach einem Firmware-Update, einem Modultausch unter derselben ID oder
  wenn am Modul ein Rollladen ein- oder ausgerichtet wird, lädt sich der
  Eintrag selbst neu. Gerät und Entitäten passen dann zum neuen Stand.
- Der Waveshare schickt die Antworten vom Bus an alle verbundenen
  TCP-Clients. Die Integration verwirft fremde Antworten, andere Programme
  am selben Gateway (z. B. die Modbus-YAML von Home Assistant) melden dann
  aber Fehler. Am besten greift nur diese Integration auf das Gateway zu.

## Modul tauschen

HA sichert je Modul, was im Nano gespeichert ist: Invertierung,
Einschaltverhalten, Rollladen-Kanäle, „Dauer ein“, Fahrzeiten und
Einlernwerte, Notbetrieb, beim Zähler Entprellzeit und Speicherintervall –
aus den normalen Abfragen, ohne zusätzlichen Busverkehr.

Fällt ein Modul aus: neuen Nano mit aktueller Firmware flashen, anstecken,
am Bus-Gerät **Neues Modul suchen**. Antwortet ein Modul derselben Art mit
gleich vielen Kanälen gerade nicht, fragt HA „Ersatz für ein ausgefallenes
Modul“ oder „Neues Modul: ID vergeben“. Beim Ersatz schreibt HA die
Einstellungen ins neue Modul, prüft sie und vergibt die alte ID. Der
Eintrag in HA bleibt derselbe, mit allen Entitäten, Namen und
Automationen; Zählerstände schreibt HA ebenfalls zurück. Ist die Firmware
des neuen Moduls älter als die des alten, schreibt HA nichts.

Der Diagnosesensor **Sicherung der Einstellungen** am Modulgerät zeigt,
wann sich zuletzt eine Einstellung im Modul geändert hat und die Sicherung
nachgezogen wurde (Attribute: Anzahl der Register, Firmware). „Unbekannt“
heißt: Es gibt noch keine vollständige Sicherung, etwa direkt nach dem
Einrichten, bevor das Modul einmal ganz gelesen wurde.

## Gateway-Adresse ändern

Bekommt das Gateway eine andere IP-Adresse oder einen anderen Port:
Einstellungen → Geräte & Dienste → HBW Modbus → beim Bus oder einem Modul
⋮ → **Neu konfigurieren**. Die neue Adresse gilt für den Bus und alle
Module an diesem Gateway. HA stellt erst um, wenn unter der neuen Adresse
eines der eingerichteten Module antwortet; sonst bleibt alles beim Alten.
Entitäts-IDs, Namen, Bereiche, Dashboards und Automationen bleiben
erhalten, ebenso Zählerstände, Sicherung und CRC-Nullpunkt.

## Firmware-Update über den Bus

Voraussetzung: Der Nano hat einmalig per ISP den Bus-Bootloader HBW-MB-Boot
bekommen, und die Firmware kennt ihn (ab Sw v1.13, Bl v1.09, S0 v1.04).
Sonst lehnt das Modul ab und HA sagt das.

1. **Hochladen:** Einstellungen → Geräte & Dienste → HBW Modbus → beim Bus
   ⋮ → **Konfigurieren** → HEX-Datei auswählen. HA erkennt an der Kennung
   in der Datei (`HBWMBFW:Sw:12:0x0114`), zu welchen Modulen sie passt, und
   speichert je Modulart eine Datei unter `/config/hbw_modbus/firmware/`.
   Eine neuere ersetzt die alte, der Dateiname ist egal.
2. **Installieren:** Jedes passende Modul zeigt unter Einstellungen →
   Updates bzw. auf seiner Geräteseite „Update verfügbar“. „Installieren“
   überträgt die Firmware mit Fortschritt in Prozent, rund 20–30 s je Modul.
   Am Bus-Gerät aktualisiert **Alle Module aktualisieren** alle Module
   nacheinander.

Während des Updates fragt HA das Modul nicht ab und meldet es nicht als
ausgefallen. Die Relais bleiben, wie sie sind. Fährt gerade ein Rollladen,
lehnt das Modul ab („später noch einmal“). Bricht das Update ab, wartet das
Modul im Bootloader – für HA „nicht erreichbar“, aber nicht kaputt –, und
„Installieren“ setzt einfach neu an. Danach steht der Neustart-Grund auf
„Bootloader (Firmware-Update)“.

## Ausfälle und Störungen

- Am Bus-Gerät zeigt der Sensor **Gateway**, ob das Gateway erreichbar ist:
  Verbunden, Nicht erreichbar (keine TCP-Verbindung) oder Bus stumm
  (Gateway erreichbar, aber seit 60 s antwortet kein Modul – RS485-Seite
  prüfen). Hält ein Problem 2 Minuten an, gibt es **eine** Reparaturmeldung
  für das Gateway; die Meldungen der einzelnen Module bleiben so lange aus.

- Am Modulgerät zeigt der Diagnosesensor **Verbindung** (verbunden /
  getrennt), ob das Modul antwortet. Er bleibt auch bei einem Ausfall
  sichtbar und hat die Attribute `last_seen` und `offline_since`.
- Antwortet ein Modul länger als **2 Minuten** nicht – auch wenn es schon
  beim Start von Home Assistant fehlt –, erscheint unter Einstellungen →
  Reparaturen „HBWMB_A11 antwortet nicht“. Die Meldung verschwindet, sobald
  es wieder antwortet.
- Steigt der CRC-Fehlerzähler eines Moduls innerhalb einer Stunde um mehr
  als **10**, erscheint „Busstörungen bei …“. Sie verschwindet nach einer
  ruhigen Stunde.
- **CRC-Fehler zurücksetzen:** am Modulgerät der Knopf „CRC-Fehler
  zurücksetzen“, am Bus-Gerät „CRC-Fehler aller Module zurücksetzen“. HA
  merkt sich den Zählerstand als Nullpunkt (gespeichert, ohne Busverkehr);
  der Sensor „CRC-Fehler“ zählt danach ab 0, Attribut „Seit“ nennt den
  Zeitpunkt, „Seit Start des Moduls“ den Zähler im Modul. Startet das Modul
  neu, zählt es ohnehin ab 0 – HA erkennt das am Startzähler.
- Ab Firmware HBW-MB-Sw v1.11 (Bl v1.07, S0 v1.03) zählt das Modul die
  Rahmen am Bus mit (IR36..38). Dazu kommen drei Diagnosesensoren:
  - **Busfehlerquote**: Anteil gestörter Rahmen (CRC-Fehler, zu kurz/zu
    lang) an allen Rahmen, die das Modul in der letzten Stunde gesehen hat.
    Bei einem gesunden Bus nahe 0 %.
  - **Verlorene Anfragen**: Anfragen und Befehle von HA, die das Modul nie
    verstanden hat (Hinweg: Gateway, Leitung, Störung). HA vergleicht dazu
    seine gesendeten Anfragen mit dem Anfragezähler des Moduls.
  - **Verlorene Antworten**: Das Modul hat die Anfrage verstanden, die
    Antwort kam aber nicht bei HA an (Rückweg).

  Beide Verlustzähler beginnen beim Start von HA bei 0. Zeiten, in denen
  das Modul offline war oder neu gestartet ist, zählen nicht mit. Jeder
  Verlust steht außerdem als Info-Meldung im Log. Ein verlorener Befehl
  wird automatisch wiederholt; die Zähler zeigen, wie oft das nötig war
  und auf welchem Weg es hakt.
- **Neustarts:** HA sieht an Starts und Neustart-Grund jedes Moduls, wenn
  es neu gestartet ist, und sammelt das 90 s lang. Sind mindestens drei
  Module am selben Gateway eingeschaltet worden, meldet es einmal
  „Stromausfall im Verteiler: 11 Module um 14:03 neu gestartet“ (`kind:
  power`). Ein einzelnes Modul ohne Strom, mit Unterspannung oder nach dem
  Watchdog meldet es einzeln (`kind: restart`). Neustarts über die
  Reset-Taste/USB und nach einem Firmware-Update sind gewollt und bleiben
  still. Kein zusätzlicher Busverkehr.
- Zu jeder Meldung und Entwarnung feuert das Ereignis `hbw_modbus_alarm`
  mit `module`, `kind` (`offline`, `online`, `crc`, `crc_ok`,
  `gateway_offline`, `gateway_online`, `emergency`, `power`, `restart`) und
  `message`. Eine Automation kann daraus eine Push-Nachricht machen:

```yaml
triggers:
  - trigger: event
    event_type: hbw_modbus_alarm
actions:
  - action: notify.mobile_app_mein_handy
    data:
      title: HBW-Bus
      message: "{{ trigger.event.data.message }}"
```

## Tests

```bash
uv run --no-project --python 3.14 --with-requirements requirements_test.txt pytest -q --timeout=90
```

Die Tests laufen gegen ein nachgebautes Gateway mit Schalt-, Rollladen-
und Zählermodulen. GitHub führt sie bei jedem Push aus, zusammen mit
hassfest und der HACS-Prüfung.

## Lizenz

MIT, siehe [LICENSE](LICENSE). Änderungen je Version stehen im
[CHANGELOG](CHANGELOG.md).
