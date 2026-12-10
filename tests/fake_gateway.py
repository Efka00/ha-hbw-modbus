"""Nachgebautes Gateway mit HBW-MB-Modulen als Modbus-TCP-Server.

Verhält sich wie die Firmware, soweit die Integration sie nutzt:

* Schaltmodul (HBW-MB-Sw): Coils, HR0..7 (HR8 „Dauer ein“ ab v1.10),
  HR20.. Timer, ein Rollladen auf zwei Kanälen (HR4/5, HR10..18, IR10..29).
* Rollladenmodul (HBW-MB-Bl): HR10n..10n+8 und IR10..29 für 1..4 Rollläden,
  kein HR1 (daran erkennt die Integration die Art), kein IR6.
* Beide: IR0..5 (Sw auch IR6), IR30..35 Diagnose (Sw ab v1.08, Bl ab v1.05),
  IR36..38 Busstatistik (Sw ab v1.11, Bl ab v1.07), kein IR7, Ausnahme 2 für
  unbekannte Register.
* Ab Sw v1.13 / Bl v1.09: HR42/43 Einschaltverhalten, HR44/45 Schalten nach
  Maske, IR40.. Schaltspiele, HR10n = 13 Relais-Test.
* Bus-Bootloader (HBW-MB-Boot): HR B300 = 1 springt hinein, dann nur noch
  B000 (Info), B100 (Seite), B200 (fertig, CRC), B300; die neue Version kommt
  aus der Kennung im geschriebenen Flash.
* HR0 schreiben vergibt eine neue ID: Das Modul antwortet noch unter der
  alten und hört danach auf die neue (wie unter der Service-ID 247).

Und wie der Waveshare: Auf Wunsch geht vor jeder Antwort eine fremde Antwort
mit anderer Transaktions-ID an den Client.
"""

from __future__ import annotations

import asyncio
import re
import struct
from dataclasses import dataclass, field


@dataclass
class FakeBlind:
    position: int = 100           # %, 0 = zu
    status: int = 1               # 0 zu, 1 offen, 2 öffnet, 3 schließt
    known: int = 1
    teach: int = 0
    moves: int = 0
    par: list[int] = field(default_factory=lambda: [2000, 1900, 0, 0, 0, 10, 0])   # HR10n+2..8
    fail: int = 0                 # HR10n+9 Notbetrieb: 0 nichts, 1 auf, 2 zu
    tests: int = 0                # Relais-Tests (HR10n = 13)

    def command(self, v: int) -> bool:
        if v == 13:
            self.tests += 1
            return True
        if v == 0:
            self.position, self.status = 0, 0
        elif v == 1:
            self.position, self.status = 100, 1
        elif v not in (2, 3, 10, 11, 12):
            return False
        return True

    def goto(self, v: int) -> bool:
        if v > 100:
            return False
        self.position, self.status = v, 1 if v else 0
        return True


@dataclass
class FakeModule:
    """Gemeinsames beider Modularten."""

    channels: int = 12
    firmware: int = 0x0107
    stored_id: int = 3            # HR0
    hbw_address: int = 0x42000055
    diag: list[int] = field(default_factory=lambda: [4, 1, 7, 4980, 0, 3725])   # IR30..35
    blinds: list[FakeBlind] = field(default_factory=list)
    writes: list[tuple[int, int, int]] = field(default_factory=list)
    # Busstatistik IR36..38, zählt das Gateway mit
    frames: int = 0
    own: int = 0
    broken: int = 0
    new_id: int | None = None     # nach HR0 schreiben: ab der nächsten Anfrage gültig
    fail_min: int = 30            # HR9 Notbetrieb
    fail_count: int = 0           # IR39
    crc: int = 0                  # IR5 CRC-Fehler seit dem Start
    relays: list[int] = field(default_factory=lambda: [0] * 16)   # IR40.. Schaltspiele
    bootloader: bool = True       # Bus-Bootloader vorhanden (ISP-umgerüstet)
    busy: bool = False            # Rollladen fährt: Sprung in den Bootloader abgelehnt
    in_boot: bool = False
    enter_boot: bool = False      # nach der Antwort in den Bootloader
    flash: bytearray = field(default_factory=lambda: bytearray(b"\xff" * 0x7780))
    pages_written: int = 0
    fail_page: int | None = None  # diese Seite bleibt ohne Antwort (Abbruch testen)

    diag_from = 0x0108
    bus_from = 0x0111
    fail_from = 0x0112
    extra_from = 0x0113
    info_count = 7

    @property
    def has_fail(self) -> bool:
        return self.firmware >= self.fail_from

    @property
    def has_extra(self) -> bool:
        return self.firmware >= self.extra_from

    @property
    def relay_count(self) -> int:
        return self.channels

    def ir(self, a: int) -> int | None:
        info = [self.firmware, self.channels, self.hbw_address >> 16, self.hbw_address & 0xFFFF, 12, self.crc, 5]
        if a < self.info_count:
            return info[a]
        if 10 <= a < 30 and self.blinds:
            block, i = divmod(a - 10, 4)
            if i >= len(self.blinds):
                return 0
            b = self.blinds[i]
            return [b.position, b.status, b.known, b.teach, b.moves][block]
        if self.firmware >= self.diag_from and 30 <= a <= 35:
            return self.diag[a - 30]
        if self.firmware >= self.bus_from and 36 <= a <= 38:
            return [self.frames, self.own, self.broken][a - 36] & 0xFFFF
        if self.has_fail and a == 39:
            return self.fail_count
        if self.has_extra and 40 <= a < 40 + self.relay_count:
            return self.relays[a - 40] & 0xFFFF
        return None

    def blind_hr(self, a: int) -> int | None:
        n, r = divmod(a, 10)
        if not 1 <= n <= len(self.blinds) or r > (9 if self.has_fail else 8):
            return None
        b = self.blinds[n - 1]
        return b.status if r == 0 else b.position if r == 1 else b.fail if r == 9 else b.par[r - 2]

    def write_blind_hr(self, a: int, v: int) -> bool:
        n, r = divmod(a, 10)
        if not 1 <= n <= len(self.blinds) or r > (9 if self.has_fail else 8):
            return False
        b = self.blinds[n - 1]
        if r == 0:
            return b.command(v)
        if r == 1:
            return b.goto(v)
        if r == 9:
            if v > 2:
                return False
            b.fail = v
            return True
        b.par[r - 2] = v
        return True

    def hr(self, a: int) -> int | None:
        if a == 0:
            return self.stored_id
        if a == 9 and self.has_fail:
            return self.fail_min
        return self.blind_hr(a) if a >= 10 else None

    def write_hr(self, a: int, v: int) -> bool:
        if a == 0:
            if not 1 <= v <= 247:
                return False
            self.stored_id = self.new_id = v
            return True
        if a == 9 and self.has_fail:
            if v > 1440:
                return False
            self.fail_min = v
            return True
        return self.write_blind_hr(a, v) if a >= 10 else False

    # ------------------------------------------------------------ Bootloader

    @staticmethod
    def _crc(data: bytes) -> int:
        crc = 0xFFFF
        for b in data:
            crc ^= b
            for _ in range(8):
                crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
        return crc

    def boot_handle(self, pdu: bytes) -> bytes | None:
        """Telegramm an den Bootloader; None = keine Antwort (wie für HA)."""
        fc = pdu[0]
        a, x = struct.unpack(">HH", pdu[1:5])
        if fc == 3 and a == 0xB000 and x == 8:
            return bytes([3, 16]) + struct.pack(">8H", 0x4842, 0x0100, 128, 239, 0, 0, 0, int(self.pages_written > 0))
        if fc == 6 and a == 0xB300:
            if x == 2:
                self.in_boot = False
            return pdu[:5]
        if fc != 16:
            return None
        values = struct.unpack(f">{x}H", pdu[6:6 + 2 * x])
        if a == 0xB100 and x == 65:
            page = values[0]
            if page == self.fail_page:
                self.fail_page = None
                return None
            self.flash[page * 128:(page + 1) * 128] = struct.pack(">64H", *values[1:])
            self.pages_written += 1
            return pdu[:5]
        if a == 0xB200 and x == 2:
            pages, crc = values
            if self._crc(bytes(self.flash[:pages * 128])) != crc:
                return bytes([16 | 0x80, 4])
            m = re.search(rb"HBWMBFW:(Sw|Bl|S0):(\d+):0x([0-9A-Fa-f]{4})", bytes(self.flash))
            if m:
                self.firmware = int(m.group(3), 16)
            self.in_boot = False
            self.pages_written = 0
            return pdu[:5]
        return None

    def boot_request(self, value: int) -> bytes:
        """HR B300 in der Firmware (ab Sw v1.13 / Bl v1.09 / S0 v1.04)."""
        if value != 1:
            return bytes([6 | 0x80, 3])
        if not (self.has_extra and self.bootloader):
            return bytes([6 | 0x80, 2])
        if self.busy:
            return bytes([6 | 0x80, 6])
        self.enter_boot = True
        return struct.pack(">BHH", 6, 0xB300, 1)

    # Coils gibt es nur beim Schaltmodul
    def read_coils(self, a: int, x: int) -> int | None:
        return None

    def write_coil(self, a: int, on: bool) -> bool:
        return False


@dataclass
class FakeSwModule(FakeModule):
    outputs: int = 0
    invert: int = 0
    blind_act: int = 0
    blind_dir: int = 0
    force: int = 0                # HR8 ab v1.10
    power_on: int = 1             # HR3 Einschaltverhalten
    blind_up: int = 0             # HR6 Richtungskanal an = auf
    timers: dict[int, int] = field(default_factory=dict)
    fail_on: int = 0              # HR40
    fail_off: int = 0             # HR41
    fail_blind: int = 0           # HR19 (auch ohne Rollladen vorhanden)
    pwr_on: int = 0               # HR42 (ab v1.13)
    pwr_off: int = 0              # HR43

    def _set(self, outputs: int) -> None:
        """Ausgänge setzen und Schaltspiele zählen."""
        changed = self.outputs ^ outputs
        for i in range(self.channels):
            if changed >> i & 1:
                self.relays[i] += 1
        self.outputs = outputs

    def __post_init__(self) -> None:
        if self.lock and not self.blinds:
            self.blinds = [FakeBlind()]

    @property
    def lock(self) -> int:
        a, d = self.blind_act, self.blind_dir
        if a and d and a != d and a <= self.channels and d <= self.channels:
            return (1 << (a - 1)) | (1 << (d - 1))
        return 0

    @property
    def has_force(self) -> bool:
        return self.firmware >= 0x0110

    def hr(self, a: int) -> int | None:
        if a <= 7:
            return [self.stored_id, self.invert, self.outputs, self.power_on, self.blind_act, self.blind_dir,
                    self.blind_up, 0][a]
        if a == 8 and self.has_force:
            return self.force
        if self.has_fail and a in (9, 19, 40, 41):
            return {9: self.fail_min, 19: self.fail_blind, 40: self.fail_on, 41: self.fail_off}[a]
        if self.has_extra and a in (42, 43, 44, 45):
            return {42: self.pwr_on, 43: self.pwr_off}.get(a, 0)
        if 20 <= a < 20 + self.channels:
            return self.timers.get(a - 20, 0)
        if 10 <= a < 20 and self.lock:
            return self.blind_hr(a)
        return None

    def _switch(self, ch: int, on: bool) -> None:
        self.timers.pop(ch, None)
        if on:
            self._set(self.outputs | 1 << ch)
        elif not (self.force >> ch) & 1:
            self._set(self.outputs & ~(1 << ch))

    def write_hr(self, a: int, v: int) -> bool:
        if a == 0:
            return super().write_hr(a, v)
        if a in (1, 3):
            if a == 1:
                self.invert = v
            else:
                self.power_on = v
            return True
        if a in (4, 5, 6):
            if a == 6:
                self.blind_up = v
            elif a == 4:
                self.blind_act = v
            else:
                self.blind_dir = v
            if self.lock and not self.blinds:
                self.blinds = [FakeBlind()]
            return True
        if a == 7:
            self._set(self.outputs ^ (v & ~self.lock & ~self.force))
            return True
        if a == 8 and self.has_force:
            self.force = v
            self._set(self.outputs | v)
            return True
        if self.has_extra and a in (42, 43, 44, 45):
            if v >> self.channels:
                return False
            if a == 42:
                self.pwr_on = v
            elif a == 43:
                self.pwr_off = v
            elif a == 44:
                self._set(self.outputs | (v & ~self.lock))
            else:
                self._set(self.outputs & ~(v & ~self.lock & ~self.force))
            for ch in range(self.channels):
                if a >= 44 and v >> ch & 1:
                    self.timers.pop(ch, None)
            return True
        if self.has_fail and a in (9, 19, 40, 41):
            if (a == 9 and v > 1440) or (a == 19 and v > 2) or (a >= 40 and v >> self.channels):
                return False
            if a == 9:
                self.fail_min = v
            elif a == 19:
                self.fail_blind = v
            elif a == 40:
                self.fail_on = v
            else:
                self.fail_off = v
            return True
        if 20 <= a < 20 + self.channels:
            ch = a - 20
            if (self.lock >> ch) & 1:
                return False
            self._switch(ch, bool(v))
            if v:
                self.timers[ch] = v
            return True
        if 10 <= a < 20 and self.lock:
            return self.write_blind_hr(a, v)
        return False

    def read_coils(self, a: int, x: int) -> int | None:
        if a + x > self.channels:
            return None
        return (self.outputs >> a) & ((1 << x) - 1)

    def write_coil(self, a: int, on: bool) -> bool:
        if a >= self.channels or (self.lock >> a) & 1:
            return False
        self._switch(a, on)
        return True


@dataclass
class FakeBlModule(FakeModule):
    channels: int = 4
    firmware: int = 0x0107
    stored_id: int = 5

    diag_from = 0x0105
    bus_from = 0x0107
    fail_from = 0x0108
    extra_from = 0x0109
    info_count = 6

    @property
    def relay_count(self) -> int:
        return 2 * self.channels

    def __post_init__(self) -> None:
        if not self.blinds:
            self.blinds = [FakeBlind() for _ in range(self.channels)]


@dataclass
class FakeS0Module(FakeModule):
    """Zählermodul (HBW-MB-S0): IR7 = 3, Zählerstände IR/HR10.., Impulse IR40..71,
    HR1 Entprellzeit, HR2 Speicherintervall."""

    channels: int = 8
    firmware: int = 0x0103
    stored_id: int = 21
    debounce: int = 10
    interval: int = 10
    counts: list[int] = field(default_factory=lambda: [0] * 8)

    diag_from = 0
    bus_from = 0x0103
    fail_from = 0x10000   # Zähler: kein Notbetrieb
    extra_from = 0x0104   # Bus-Bootloader

    def ir(self, a: int) -> int | None:
        if a == 7:
            return 3
        if 10 <= a < 10 + 2 * self.channels:
            v = self.counts[(a - 10) // 2]
            return v >> 16 if (a - 10) % 2 == 0 else v & 0xFFFF
        if 40 <= a < 40 + 4 * self.channels:
            return 0xFFFF   # noch kein Impuls
        return super().ir(a)

    def hr(self, a: int) -> int | None:
        if a == 0:
            return self.stored_id
        if a == 1:
            return self.debounce
        if a == 2:
            return self.interval
        if 10 <= a < 10 + 2 * self.channels:
            return self.ir(a)
        return None

    def write_hr(self, a: int, v: int) -> bool:
        if a == 0:
            return super().write_hr(a, v)
        if a == 1:
            self.debounce = v
            return True
        if a == 2:
            self.interval = v
            return True
        if 10 <= a < 10 + 2 * self.channels:
            i, low = divmod(a - 10, 2)
            old = self.counts[i]
            self.counts[i] = (old & 0xFFFF0000) | v if low else (v << 16) | (old & 0xFFFF)
            return True
        return False


class FakeGateway:
    def __init__(self) -> None:
        self.modules: dict[int, FakeModule] = {}
        self.inject_foreign = False
        self.server: asyncio.base_events.Server | None = None
        self.port = 0
        self.requests = 0
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self, port: int = 0) -> None:
        """port: nach stop() wieder unter demselben Port starten."""
        self.server = await asyncio.start_server(self._client, "127.0.0.1", port, reuse_address=True)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            for w in list(self._writers):   # sonst wartet wait_closed() auf HA
                w.close()
            await self.server.wait_closed()

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            while True:
                hdr = await reader.readexactly(7)
                tid, _, length, unit = struct.unpack(">HHHB", hdr)
                pdu = await reader.readexactly(length - 1)
                self.requests += 1
                for mod in self.modules.values():
                    mod.frames += 1
                mod = self.modules.get(unit)
                if mod is None:
                    continue   # keine Antwort, Client läuft in den Timeout
                mod.own += 1
                resp = mod.boot_handle(pdu) if mod.in_boot else self._handle(mod, pdu)
                if resp is None:
                    continue   # Bootloader: keine Antwort
                if self.inject_foreign:
                    foreign = struct.pack(">BB", 0x04, 2) + b"\x12\x34"
                    writer.write(struct.pack(">HHHB", (tid + 999) & 0xFFFF, 0, len(foreign) + 1, unit) + foreign)
                writer.write(struct.pack(">HHHB", tid, 0, len(resp) + 1, unit) + resp)
                await writer.drain()
                if mod.enter_boot:
                    mod.enter_boot, mod.in_boot = False, True
                if mod.new_id is not None:   # neue ID gilt nach der Antwort
                    self.modules[mod.new_id] = self.modules.pop(unit)
                    mod.new_id = None
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    @staticmethod
    def _handle(mod: FakeModule, pdu: bytes) -> bytes:
        fc = pdu[0]
        a, x = struct.unpack(">HH", pdu[1:5])
        exc = bytes([fc | 0x80, 2])
        if fc in (3, 4):
            vals = [(mod.hr if fc == 3 else mod.ir)(a + i) for i in range(x)]
            if None in vals:
                return exc
            return bytes([fc, 2 * x]) + struct.pack(f">{x}H", *vals)
        if fc == 1:
            bits = mod.read_coils(a, x)
            if bits is None:
                return exc
            nbytes = (x + 7) // 8
            return bytes([fc, nbytes]) + bits.to_bytes(nbytes, "little")
        if fc == 5:
            mod.writes.append((5, a, x))
            return pdu[:5] if mod.write_coil(a, x == 0xFF00) else exc
        if fc == 6:
            mod.writes.append((6, a, x))
            if a == 0xB300:
                return mod.boot_request(x)
            return pdu[:5] if mod.write_hr(a, x) else exc
        if fc == 16:
            n = pdu[5] // 2
            vals = struct.unpack(f">{n}H", pdu[6 : 6 + 2 * n])
            for i, v in enumerate(vals):
                mod.writes.append((16, a + i, v))
                if not mod.write_hr(a + i, v):
                    return exc
            return pdu[:5]
        return bytes([fc | 0x80, 1])
