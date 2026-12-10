"""Firmware-Update je Modul über den Bus (siehe firmware.py)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import HbwConfigEntry
from .coordinator import HbwCoordinator, firmware_str
from .entity import HbwEntity
from .firmware import SIGNAL_FIRMWARE, FirmwareError, async_flash, async_load, available


async def async_setup_entry(
    hass: HomeAssistant, entry: HbwConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    await async_load(hass)
    async_add_entities([HbwFirmwareUpdate(entry.runtime_data.coordinator)])


class HbwFirmwareUpdate(HbwEntity, UpdateEntity):
    """Installiert die am Bus-Gerät hochgeladene Firmware für diese Modulart.
    Fortschritt in Prozent; bricht es ab, wartet das Modul im Bootloader und
    „Installieren“ setzt neu an."""

    _attr_translation_key = "firmware"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    def __init__(self, coordinator: HbwCoordinator) -> None:
        super().__init__(coordinator, "firmware")
        self._attr_in_progress = False
        self._attr_update_percentage = None

    @property
    def available(self) -> bool:
        return True   # auch ein Modul, das im Bootloader wartet, lässt sich aktualisieren

    @property
    def _fw(self):
        return available(self.hass, self.coordinator.info.kind, self.coordinator.info.channels)

    @property
    def installed_version(self) -> str:
        return firmware_str(self.coordinator.info.firmware)

    @property
    def latest_version(self) -> str:
        fw = self._fw
        return firmware_str(fw.version) if fw else self.installed_version

    @property
    def release_summary(self) -> str | None:
        fw = self._fw
        if fw is None:
            return None
        when = dt_util.as_local(dt_util.parse_datetime(fw.uploaded)).strftime("%d.%m.%Y %H:%M")
        return f"{fw.label}, hochgeladen am {when}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_FIRMWARE, self._firmware_changed))

    @callback
    def _firmware_changed(self) -> None:
        self.async_write_ha_state()

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        fw = self._fw
        if fw is None:
            raise FirmwareError("Keine Firmware für diese Modulart hochgeladen (Bus-Gerät → Konfigurieren)")
        self._attr_in_progress = True
        self._attr_update_percentage = 0
        self.async_write_ha_state()

        def progress(pct: int) -> None:
            self._attr_update_percentage = pct
            self.async_write_ha_state()

        try:
            await async_flash(self.coordinator, fw, progress)
        finally:
            self._attr_in_progress = False
            self._attr_update_percentage = None
            self.async_write_ha_state()
