"""Firmware-Update der Module über den Bus (Bootloader HBW-MB-Boot).

Hochladen: am Bus-Gerät „Konfigurieren“ → HEX-Datei auswählen. Die Datei
trägt eine Kennung „HBWMBFW:<Art>:<Kanäle>:<Version>“ (ab Sw v1.13, Bl v1.09,
S0 v1.04); daran erkennt HA, zu welchen Modulen sie passt. Gespeichert wird je
Modulart eine Datei unter <config>/hbw_modbus/firmware/, eine neuere ersetzt
die alte. Die Update-Anzeige jedes passenden Moduls zeigt sie dann an.

Übertragen (je Gateway immer nur ein Modul zugleich):
  1. HR B300 = 1: Die Firmware springt ohne Reset in den Bootloader, die
     Relais bleiben, wie sie sind. Ausnahme 2 = kein Bus-Bootloader,
     Ausnahme 6 = ein Rollladen fährt.
  2. Seiten zu 128 Byte per FC16 an HR B100 (Seite, dann 64 Register).
  3. HR B200 = Seiten, CRC16: Der Bootloader prüft alles und startet die
     neue Firmware. Danach meldet sie sich mit der neuen Version.
Bricht etwas ab, bleibt das Modul im Bootloader (für HA „nicht erreichbar“)
und das Update lässt sich einfach wiederholen.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import logging
from pathlib import Path
import re
import struct
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .client import ModbusError, ModbusExceptionResponse
from .const import DOMAIN, KIND_BLIND, KIND_S0, KIND_SWITCH

if TYPE_CHECKING:
    from .coordinator import HbwCoordinator

_LOGGER = logging.getLogger(__name__)

PAGE = 128
INFO_ADDR = 0x7780          # Firmware höchstens bis hierher (danach Info-Seite, Bootloader)
BL_SIGNATURE = 0x4842
REG_INFO, REG_PAGE, REG_FINISH, REG_CMD = 0xB000, 0xB100, 0xB200, 0xB300
SIGNAL_FIRMWARE = f"{DOMAIN}_firmware"
KINDS = {"Sw": KIND_SWITCH, "Bl": KIND_BLIND, "S0": KIND_S0}
NAMES = {v: k for k, v in KINDS.items()}
_ID = re.compile(rb"HBWMBFW:(Sw|Bl|S0):(\d+):0x([0-9A-Fa-f]{4})")


class FirmwareError(HomeAssistantError):
    """Datei ungültig oder Update fehlgeschlagen."""


@dataclass
class Firmware:
    kind: str
    channels: int
    version: int
    image: bytes      # ganze Seiten, mit 0xFF aufgefüllt
    uploaded: str     # Zeitpunkt des Hochladens (ISO)

    @property
    def pages(self) -> int:
        return len(self.image) // PAGE

    @property
    def crc(self) -> int:
        return crc16(self.image)

    @property
    def label(self) -> str:
        return f"HBW-MB-{NAMES[self.kind]} ({self.channels}), v{self.version >> 8:x}.{self.version & 0xFF:02x}"


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def parse_hex(text: str) -> bytes:
    """Intel-HEX der Firmware als ganze Seiten. FirmwareError, wenn kaputt oder zu groß."""
    mem: dict[int, int] = {}
    base = 0
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            if not line.startswith(":"):
                raise ValueError
            raw = bytes.fromhex(line[1:])
            if sum(raw) & 0xFF or len(raw) != raw[0] + 5:
                raise ValueError
        except ValueError:
            raise FirmwareError(f"Zeile {n}: kein gültiges Intel-HEX") from None
        count, addr, rtype, data = raw[0], raw[1] << 8 | raw[2], raw[3], raw[4:4 + raw[0]]
        if rtype == 0:
            for i, b in enumerate(data):
                mem[base + addr + i] = b
        elif rtype == 1:
            break
        elif rtype == 2:
            base = (data[0] << 8 | data[1]) << 4
        elif rtype == 4:
            base = (data[0] << 8 | data[1]) << 16
    if not mem:
        raise FirmwareError("Die Datei ist leer")
    top = max(mem) + 1
    if top > INFO_ADDR:
        raise FirmwareError(f"Zu groß: {top} Byte, Platz ist für {INFO_ADDR}")
    size = (top + PAGE - 1) // PAGE * PAGE
    return bytes(mem.get(a, 0xFF) for a in range(size))


def identify(image: bytes) -> tuple[str, int, int]:
    """(Art, Kanäle, Version) aus der Kennung in der Firmware."""
    m = _ID.search(image)
    if m is None:
        raise FirmwareError("Keine Kennung in der Datei (erst ab Sw v1.13, Bl v1.09, S0 v1.04)")
    return KINDS[m.group(1).decode()], int(m.group(2)), int(m.group(3), 16)


def firmware_dir(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DOMAIN, "firmware"))


def _file(hass: HomeAssistant, kind: str, channels: int) -> Path:
    return firmware_dir(hass) / f"HBW-MB-{NAMES[kind]}-{channels}.hex"


def _load_all(hass: HomeAssistant) -> dict[tuple[str, int], Firmware]:
    found: dict[tuple[str, int], Firmware] = {}
    folder = firmware_dir(hass)
    if not folder.is_dir():
        return found
    for path in folder.glob("*.hex"):
        try:
            image = parse_hex(path.read_text())
            kind, channels, version = identify(image)
        except (OSError, FirmwareError) as err:
            _LOGGER.warning("%s: %s", path, err)
            continue
        stamp = dt_util.utc_from_timestamp(path.stat().st_mtime).isoformat()
        found[(kind, channels)] = Firmware(kind, channels, version, image, stamp)
    return found


async def async_load(hass: HomeAssistant) -> dict[tuple[str, int], Firmware]:
    """Hochgeladene Firmware (einmal je HA-Start gelesen, danach im Speicher)."""
    key = f"{DOMAIN}_firmware"
    if key not in hass.data:
        hass.data[key] = await hass.async_add_executor_job(_load_all, hass)
    return hass.data[key]


def available(hass: HomeAssistant, kind: str, channels: int) -> Firmware | None:
    return hass.data.get(f"{DOMAIN}_firmware", {}).get((kind, channels))


async def async_store(hass: HomeAssistant, text: str) -> Firmware:
    """Hochgeladene Datei prüfen und je Modulart speichern."""
    image = parse_hex(text)
    kind, channels, version = identify(image)

    def _write() -> None:
        path = _file(hass, kind, channels)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    await hass.async_add_executor_job(_write)
    fw = Firmware(kind, channels, version, image, dt_util.utcnow().isoformat())
    (await async_load(hass))[(kind, channels)] = fw
    async_dispatcher_send(hass, SIGNAL_FIRMWARE)
    return fw


def _lock(coordinator: HbwCoordinator) -> asyncio.Lock:
    """Je Gateway ein Update zur Zeit (ein Bus)."""
    locks: dict[str, asyncio.Lock] = coordinator.hass.data.setdefault(f"{DOMAIN}_flash_locks", {})
    return locks.setdefault(f"{coordinator.client.host}:{coordinator.client.port}", asyncio.Lock())


async def _bootloader_info(coordinator: HbwCoordinator) -> list[int] | None:
    try:
        info = await coordinator.client.read_registers(coordinator.unit, False, REG_INFO, 8)
    except ModbusError:
        return None
    return info if info[0] == BL_SIGNATURE else None


async def async_flash(
    coordinator: HbwCoordinator, fw: Firmware, progress: Callable[[int], None] | None = None
) -> None:
    """Firmware fw in das Modul übertragen und starten. Abfragen des Moduls
    ruhen solange, Meldungen „antwortet nicht“ bleiben aus."""
    c, client, unit = coordinator, coordinator.client, coordinator.unit
    if (fw.kind, fw.channels) != (c.info.kind, c.info.channels):
        raise FirmwareError(f"{fw.label} passt nicht zu diesem Modul")
    async with _lock(c):
        c.firmware_updating = True
        try:
            info = await _bootloader_info(c)   # schon im Bootloader (früheres Update abgebrochen)?
            if info is None:
                try:
                    await client.write_register(unit, REG_CMD, 1)
                except ModbusExceptionResponse as err:
                    if err.code == 6:
                        raise FirmwareError("Ein Rollladen fährt oder lernt gerade ein – später noch einmal") from err
                    raise FirmwareError(
                        "Die Firmware des Moduls kennt keinen Bus-Bootloader – Nano einmalig per ISP umrüsten"
                    ) from err
                except ModbusError as err:
                    raise FirmwareError(f"Modul antwortet nicht: {err}") from err
                for _ in range(20):
                    await asyncio.sleep(0.2)
                    if info := await _bootloader_info(c):
                        break
                else:
                    raise FirmwareError("Der Bootloader meldet sich nicht")
            if fw.pages > info[3]:
                raise FirmwareError(f"{fw.pages} Seiten, der Bootloader hat Platz für {info[3]}")
            _LOGGER.info("%s: Update auf %s, %d Seiten", c.name, fw.label, fw.pages)
            for p in range(fw.pages):
                words = struct.unpack(">64H", fw.image[p * PAGE:(p + 1) * PAGE])
                try:
                    await client.write_registers(unit, REG_PAGE, [p, *words], retry=True)
                except ModbusError as err:
                    raise FirmwareError(
                        f"Seite {p + 1} von {fw.pages}: {err}. Das Modul wartet im Bootloader – erneut installieren."
                    ) from err
                if progress:
                    progress(int(100 * (p + 1) / fw.pages))
            try:
                await client.write_registers(unit, REG_FINISH, [fw.pages, fw.crc])
            except ModbusError as err:
                raise FirmwareError(f"Prüfung fehlgeschlagen: {err}. Erneut installieren.") from err
            for _ in range(50):
                await asyncio.sleep(0.2)
                try:
                    version = (await client.read_registers(unit, True, 0, 1))[0]
                except ModbusError:
                    continue
                if version != fw.version:
                    raise FirmwareError(f"Das Modul meldet v{version >> 8:x}.{version & 0xFF:02x} statt der neuen Version")
                _LOGGER.info("%s läuft mit %s", c.name, fw.label)
                break
            else:
                raise FirmwareError("Die neue Firmware antwortet nicht")
        finally:
            c.firmware_updating = False
    c.module_changed("Firmware-Update")
