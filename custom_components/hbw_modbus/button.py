"""Knöpfe: am Bus-Gerät nach neuen Modulen suchen und alle CRC-Fehler
zurücksetzen, am Modul dessen CRC-Fehler, am Rollladen einlernen."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .client import ModbusError
from .const import DOMAIN
from .coordinator import HbwCoordinator
from .firmware import FirmwareError, async_flash, async_load, available
from .discovery import HbwBus
from .entity import HbwEntity

# Einlernfahrt: Befehle an HR10n
TEACH_BUTTONS = (("teach_start", 10), ("teach_marker", 11), ("teach_abort", 12))


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    if isinstance(runtime, HbwBus):
        async_add_entities(
            [
                HbwSearchButton(runtime, "search_new", False),
                HbwSearchButton(runtime, "scan_bus", True),
                HbwCrcResetAllButton(runtime),
                HbwUpdateAllButton(runtime),
            ]
        )
        return
    c = runtime.coordinator
    entities: list[ButtonEntity] = [HbwCrcResetButton(c)]
    entities += [HbwTeachButton(c, n, key, cmd) for n in range(1, c.blind_count + 1) for key, cmd in TEACH_BUTTONS]
    if c.info.has_extra and c.blind_count:
        entities += [HbwRelayTestButton(c, n) for n in range(1, c.blind_count + 1)]
        if c.blind_count > 1:
            entities.append(HbwRelayTestButton(c, 0))
    async_add_entities(entities)


def bus_coordinators(hass: HomeAssistant, host: str, port: int) -> list[HbwCoordinator]:
    """Geladene Module an diesem Gateway."""
    found = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        runtime = getattr(entry, "runtime_data", None)
        c = getattr(runtime, "coordinator", None)
        if isinstance(c, HbwCoordinator) and c.client.host == host and c.client.port == port:
            found.append(c)
    return found


class HbwCrcResetButton(HbwEntity, ButtonEntity):
    """CRC-Fehler dieses Moduls in HA auf 0 setzen (ohne Busverkehr)."""

    _attr_translation_key = "crc_reset"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HbwCoordinator) -> None:
        super().__init__(coordinator, "crc_reset")

    async def async_press(self) -> None:
        self.coordinator.async_reset_crc()


class HbwCrcResetAllButton(ButtonEntity):
    """Am Bus-Gerät: CRC-Fehler aller Module an diesem Gateway auf 0 setzen."""

    _attr_has_entity_name = True
    _attr_translation_key = "crc_reset_all"

    def __init__(self, bus: HbwBus) -> None:
        self._bus = bus
        self._attr_unique_id = f"{bus.entry.unique_id}_crc_reset_all"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, bus.entry.unique_id)})

    async def async_press(self) -> None:
        for c in bus_coordinators(self.hass, self._bus.host, self._bus.port):
            c.async_reset_crc()


class HbwSearchButton(ButtonEntity):
    """search_new: nur ID 247 fragen; scan_bus: alle nicht eingerichteten IDs."""

    _attr_has_entity_name = True

    def __init__(self, bus: HbwBus, key: str, full: bool) -> None:
        self._bus = bus
        self._full = full
        self._attr_translation_key = key
        self._attr_unique_id = f"{bus.entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, bus.entry.unique_id)})

    async def async_press(self) -> None:
        self._bus.start(self._full)


class HbwTeachButton(HbwEntity, ButtonEntity):
    """Einlernfahrt am Rollladengerät: starten, Marker setzen, abbrechen.
    Was als Nächstes zu tun ist, zeigt der Sensor „Einlernen“."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HbwCoordinator, blind: int, key: str, command: int) -> None:
        super().__init__(coordinator, f"blind{blind}_{key}", blind=blind)
        self._attr_translation_key = key
        self.blind = blind
        self.command = command

    async def async_press(self) -> None:
        try:
            await self.coordinator.async_blind_command(self.blind, self.command)
        except ModbusError as err:
            raise HomeAssistantError(f"Rollladen: {err}") from err


class HbwRelayTestButton(HbwEntity, ButtonEntity):
    """Relais-Test bei abgeschaltetem Laststromkreis: Richtungs- und
    Motorrelais einmal durchschalten (ab Sw v1.13 / Bl v1.09). blind = 0:
    alle Rollläden des Moduls nacheinander (Knopf am Modulgerät)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HbwCoordinator, blind: int) -> None:
        if blind:
            super().__init__(coordinator, f"blind{blind}_relay_test", blind=blind)
            self._attr_translation_key = "relay_test"
        else:
            super().__init__(coordinator, "relay_test_all")
            self._attr_translation_key = "relay_test_all"
        self.blind = blind

    async def async_press(self) -> None:
        c = self.coordinator
        blinds = [self.blind] if self.blind else list(range(1, c.blind_count + 1))
        try:
            await c.async_relay_test(blinds)
        except ModbusError as err:
            raise HomeAssistantError(f"Relais-Test: {err} (fährt ein Rollladen?)") from err


class HbwUpdateAllButton(ButtonEntity):
    """Am Bus-Gerät: alle Module, für die eine neuere Firmware hochgeladen
    ist, nacheinander aktualisieren."""

    _attr_has_entity_name = True
    _attr_translation_key = "update_all"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, bus: HbwBus) -> None:
        self._bus = bus
        self._attr_unique_id = f"{bus.entry.unique_id}_update_all"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, bus.entry.unique_id)})

    async def async_press(self) -> None:
        await async_load(self.hass)
        failed: list[str] = []
        for c in bus_coordinators(self.hass, self._bus.host, self._bus.port):
            fw = available(self.hass, c.info.kind, c.info.channels)
            if fw is None or fw.version <= c.info.firmware:
                continue
            try:
                await async_flash(c, fw)
            except (FirmwareError, ModbusError) as err:
                failed.append(f"{c.config_entry.title if c.config_entry else c.name}: {err}")
        if failed:
            raise HomeAssistantError("; ".join(failed))
