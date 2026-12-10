"""Konstanten der HBW-Modbus-Integration."""

from datetime import timedelta

DOMAIN = "hbw_modbus"
MANUFACTURER = "HM485MB"

CONF_DEVICE_ADDRESS = "device_address"

DEFAULT_PORT = 502
DEFAULT_TIMEOUT = 3.0
SCAN_INTERVAL = timedelta(seconds=5)
# Antwortet ein Modul nicht, wird es nur noch selten und kurz abgefragt
# (eine Anfrage, 1 s Wartezeit), damit es die gemeinsame Verbindung zum
# Gateway nicht für die anderen Module blockiert.
OFFLINE_INTERVAL = timedelta(seconds=60)
OFFLINE_TIMEOUT = 1.0

KIND_SWITCH = "sw"  # HBW-MB-Sw (Schaltmodul)
KIND_BLIND = "bl"   # HBW-MB-Bl (Rollladenmodul)
KIND_S0 = "s0"      # HBW-MB-S0 (S0-Impulszähler)
KIND_BUS = "bus"    # kein Modul: der Bus am Gateway (Suche nach neuen Modulen)
CONF_KIND = "kind"

# Suche nach Modulen: neue Nanos melden sich unter der Service-ID 247.
# Bei freien IDs wartet der Waveshare selbst ~200 ms, bevor er die nächste
# Anfrage auf den Bus gibt.
SERVICE_ID = 247
PROBE_TIMEOUT = 0.3
SEARCH_TIMEOUT = 1.0
# Vergebene IDs (0 ist der Broadcast): A = Ausgänge (Schalt- und
# Rollladenmodule) 1–19, S = Zähler 21–29 (21 = S01). Nur diese IDs und die
# Service-ID werden bei „Bus durchsuchen“ abgefragt.
ID_RANGES = {
    KIND_SWITCH: range(1, 20),
    KIND_BLIND: range(1, 20),
    KIND_S0: range(21, 30),
}
SCAN_IDS = [*range(1, 20), *range(21, 30), SERVICE_ID]

# IR7 = Modultyp (ab HBW-MB-S0; ältere Firmware kennt IR7 nicht)
IR_MODULE_TYPE = 7
MODULE_TYPE_S0 = 3

# Register des Zählermoduls
IR_COUNTS = 10         # IR10..25: Zählerstand je Eingang, 32 Bit
HR_COUNTS = 10         # HR10..25: Zählerstand setzen
IR_PULSE = 40          # IR40..55 Impulsabstand ms, IR56..71 seit letztem Impuls ms, je 32 Bit
NO_PULSE = 0xFFFFFFFF
CONF_PULSES_PER_KWH = "pulses_per_kwh"
DEFAULT_PULSES_PER_KWH = 1000
# Leistungen darunter zeigt die Integration als 0 W. Mit 1 Wh pro Impuls ist
# kleine Leistung ohnehin erst nach vielen Minuten erkennbar; so fällt die
# Anzeige nach dem Abschalten in absehbarer Zeit auf 0 (10 W: nach 6 min).
CONF_MIN_POWER = "min_power"
DEFAULT_MIN_POWER = 10

# Register der Schaltmodul-Firmware (siehe README)
HR_CONFIG = 0          # HR0..7: ID, Invertierung, Ausgänge, Flags, Rollladen, Umschalten
HR_INVERT = 1
HR_OUTPUTS = 2
HR_FLAGS = 3           # Bit0: nach dem Einschalten letzten Zustand wiederherstellen
HR_BLIND_ACT = 4
HR_BLIND_DIR = 5
HR_BLIND_LOGIC = 6     # 0 = Richtungskanal an bedeutet zu, 1 = auf
HR_TOGGLE = 7
# Art je Kanal des Schaltmoduls (Optionen: {"3": "light", ...}), Standard Schalter
CONF_CHANNEL_TYPES = "channel_types"
TYPE_SWITCH = "switch"
TYPE_LIGHT = "light"
CHANNEL_TYPES = [TYPE_SWITCH, TYPE_LIGHT]
HR_FORCE = 8           # Dauer ein, Bit n = Kanal n+1 (ab HBW-MB-Sw v1.10)
FW_FORCE_SW = 0x0110
HR_TIMER = 20          # HR20..20+N-1: Timer in s
IR_INFO = 0            # IR0..6: Version, Kanäle, HBW-Adresse, Laufzeit, CRC, Speicherzähler
IR_INFO_COUNT = 7
IR_INFO_COUNT_BL = 6   # HBW-MB-Bl hat kein IR6
IR_DIAG = 30           # IR30..35 ab HBW-MB-Sw v1.08 / HBW-MB-Bl v1.05
IR_DIAG_COUNT = 6

# Rollladen n (1..4 beim HBW-MB-Bl, nur 1 auf dem Schaltmodul): Register ab 10·n
HR_BLIND_CMD = 0       # +0 schreiben: 0 zu, 1 auf, 2 Stopp; lesen: Status
HR_BLIND_POS = 1       # +1 schreiben: Position 0..100 anfahren
HR_BLIND_PAR = 2       # +2..+8: Fahrzeiten und Kennlinie (gespeichert)
BLIND_PAR_COUNT = 7
# IR10..: je Wert ein Block mit 4 Einträgen (Rollladen 1..4): Position,
# Status, bekannt, Einlernschritt, Zwischenfahrten. Das Schaltmodul hat nur
# Rollladen 1, die Abstände sind gleich (IR10, 14, 18, 22, 26).
IR_BLIND = 10
BLIND_STRIDE = 4
BLIND_VALUES = 5
BLIND_CLOSED, BLIND_OPEN, BLIND_OPENING, BLIND_CLOSING = 0, 1, 2, 3
SCAN_INTERVAL_MOVING = timedelta(seconds=1)   # nur noch während einer Einlernfahrt
# Rollladenfahrt: HA rechnet die Position selbst (blindcalc) und fragt das
# Modul erst bei der berechneten Ankunft wieder ab.
BLIND_ARRIVAL_MARGIN = 0.5   # s nach der berechneten Ankunft nachfragen
BLIND_MIN_CHECK = 1.0        # s frühestens bis zur nächsten Nachfrage
BLIND_START_WAIT = 3.0       # s nach einem Fahrbefehl auf den Anlauf warten (Relaispausen)
BLIND_TICK = 1.0             # s: Anzeige während der Fahrt fortschreiben (ohne Bus)

FW_DIAG_SW = 0x0108
FW_DIAG_BL = 0x0105
# Busstatistik IR36..38 (gültige Rahmen, Anfragen an das Modul, gestörte Rahmen)
FW_BUS_SW = 0x0111
FW_BUS_BL = 0x0107
FW_BUS_S0 = 0x0103
IR_DIAG_COUNT_BUS = 9   # IR30..38
BUS_RATE_WINDOW = 3600  # s: Fehlerquote über die letzte Stunde

RESET_CAUSES = ["unknown", "power_on", "external", "brownout", "watchdog", "bootloader"]
RESET_POWER_ON, RESET_BROWNOUT, RESET_WATCHDOG = 1, 3, 4

# Notbetrieb (ab HBW-MB-Sw v1.12 / HBW-MB-Bl v1.08): Wartezeit HR9, Rollladen
# HR10n+9, Schaltmodul Kanäle ein HR40 / aus HR41, Auslösungen IR39
FW_FAIL_SW = 0x0112
FW_FAIL_BL = 0x0108
HR_FAIL_MIN = 9
HR_FAIL_ON = 40
HR_FAIL_OFF = 41
FAIL_BLIND = 9          # HR10n+9
IR_DIAG_COUNT_FAIL = 10   # IR30..39
FAIL_MAX_MIN = 1440
FAIL_NOTHING, FAIL_ON, FAIL_OFF = "nothing", "on", "off"
FAIL_CHANNEL_OPTIONS = [FAIL_NOTHING, FAIL_ON, FAIL_OFF]
FAIL_OPEN, FAIL_CLOSE = "open", "close"
FAIL_BLIND_OPTIONS = [FAIL_NOTHING, FAIL_OPEN, FAIL_CLOSE]   # Registerwert 0, 1, 2

SERVICE_TURN_ON_FOR = "turn_on_for"
ATTR_SECONDS = "seconds"
SERVICE_SET_METER_READING = "set_meter_reading"
ATTR_VALUE = "value"

# Ab HBW-MB-Sw v1.13 / HBW-MB-Bl v1.09: Einschaltverhalten je Kanal (HR42/43),
# Schalten nach Maske (HR44/45), Schaltspiele (IR40..), Relais-Test (HR10n = 13)
FW_EXTRA_SW = 0x0113
FW_EXTRA_BL = 0x0109
HR_PWR_ON = 42         # Bit n: Kanal n+1 nach dem Einschalten an
HR_PWR_OFF = 43        # Bit n: Kanal n+1 nach dem Einschalten aus
HR_SET_ON = 44         # HR44 = Kanäle einschalten, HR45 = ausschalten (ein Telegramm)
IR_RELAYS = 40         # Schaltspiele je Relais seit dem Start des Moduls
RELAY_READ_EVERY = 12  # Abfragen: Schaltspiele nur jede Minute lesen
BLIND_CMD_TEST = 13    # Relais-Test (Laststromkreis aus)
RELAY_TEST_SECONDS = 3.0   # Dauer eines Tests (rund 2,5 s) mit Reserve
BATCH_WINDOW = 0.03    # s: Schaltbefehle an dasselbe Modul sammeln
PWR_LAST, PWR_OFF, PWR_ON = "last", "off", "on"
PWR_OPTIONS = [PWR_LAST, PWR_OFF, PWR_ON]

# Sperre je Rollladen (nur in HA): hebt sich nach dieser Zeit selbst auf
LOCK_DURATION = timedelta(hours=4)

# Geschätzter Verbrauch je Kanal (Optionen: {"3": 12.0, ...} in W)
CONF_CHANNEL_POWER = "channel_power"
CHANNEL_POWER_MAX = 3680

# Neustarts der Module: so lange sammeln, ab so vielen Einschalt-Neustarts
# ist es ein Stromausfall im Verteiler (eine Meldung statt vieler)
RESTART_WINDOW = timedelta(seconds=90)
POWER_FAIL_MODULES = 3
