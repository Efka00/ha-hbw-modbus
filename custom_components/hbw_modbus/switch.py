"""Relaiskanäle eines Schaltmoduls als Schalter, dazu je Kanal „Dauer ein“
und „Invertiert“, je Rollladen die Sperre."""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import HbwConfigEntry
from .channel import HbwChannel, channel_type, free_channels
from .client import ModbusError
from .const import HR_INVERT, LOCK_DURATION, TYPE_SWITCH
from .coordinator import HbwCoordinator
from .entity import HbwEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HbwConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    channels = free_channels(coordinator)
    entities: list[SwitchEntity] = [
        HbwChannelSwitch(coordinator, ch) for ch in channels if channel_type(entry, ch) == TYPE_SWITCH
    ]
    if coordinator.info.has_force:
        entities += [HbwForceSwitch(coordinator, ch) for ch in channels]
    entities += [HbwInvertSwitch(coordinator, ch) for ch in channels]
    entities += [HbwBlindLock(coordinator, n) for n in range(1, coordinator.blind_count + 1)]
    async_add_entities(entities)

_LOGGER = logging.getLogger(__name__)


class HbwChannelSwitch(HbwChannel, SwitchEntity):
    """Kanal mit Typ „Schalter“."""


class HbwForceSwitch(HbwEntity, SwitchEntity):
    """Einstellung am Kanalgerät: „Dauer ein“ (HR8). Für Leuchten mit
    Zigbee-Lampe, die immer Strom brauchen. Das Modul hält den Kanal dann
    selbst eingeschaltet, auch nach einem Neustart, und ignoriert Ausschalten."""

    _attr_translation_key = "always_on"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HbwCoordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_always_on", channel)
        self.channel = channel

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.force_mask & (1 << (self.channel - 1)))

    async def _set(self, on: bool) -> None:
        try:
            await self.coordinator.async_set_force(self.channel, on)
        except ModbusError as err:
            raise HomeAssistantError(f"Kanal {self.channel}: {err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class HbwInvertSwitch(HbwEntity, SwitchEntity):
    """Einstellung am Kanalgerät: „Invertiert“ (HR1). Für Relais, deren
    Ruhekontakt die Last schaltet. Achtung: Das Relais kippt beim Umschalten
    sofort, der angezeigte Zustand des Kanals bleibt."""

    _attr_translation_key = "inverted"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HbwCoordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_inverted", channel)
        self.channel = channel

    @property
    def is_on(self) -> bool | None:
        config = self.coordinator.data.config
        return bool(config[HR_INVERT] & (1 << (self.channel - 1))) if config else None

    async def _set(self, on: bool) -> None:
        try:
            await self.coordinator.async_set_invert(self.channel, on)
        except ModbusError as err:
            raise HomeAssistantError(f"Kanal {self.channel}: {err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)


class HbwBlindLock(HbwEntity, SwitchEntity, RestoreEntity):
    """Sperre am Rollladengerät, z. B. zum Fensterputzen: Fahrbefehle aus HA
    (auch von Automationen) werden still ignoriert, Stopp geht immer. Hebt
    sich nach LOCK_DURATION selbst auf und übersteht einen Neustart von HA.
    Der Notbetrieb im Modul beachtet die Sperre nicht."""

    _attr_translation_key = "blind_lock"

    def __init__(self, coordinator: HbwCoordinator, blind: int) -> None:
        super().__init__(coordinator, f"blind{blind}_lock", blind=blind)
        self.blind = blind
        self._unsub = None

    @property
    def available(self) -> bool:
        return True   # auch sperren, wenn das Modul gerade nicht antwortet

    @property
    def is_on(self) -> bool:
        return self.coordinator.blind_locked(self.blind)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self.coordinator.blind_locks.get(self.blind)
        return {"until": until.isoformat() if until and self.is_on else None}

    def _lock(self, until: datetime) -> None:
        self.coordinator.blind_locks[self.blind] = until
        self._cancel()
        self._unsub = async_track_point_in_utc_time(self.hass, self._expired, until)

    def _cancel(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    async def _expired(self, _now: datetime) -> None:
        self._unsub = None
        self.coordinator.blind_locks.pop(self.blind, None)
        _LOGGER.info("%s Rollladen %d: Sperre nach %s aufgehoben", self.coordinator.name, self.blind, LOCK_DURATION)
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on" and (until := dt_util.parse_datetime(last.attributes.get("until") or "")):
            if until > dt_util.utcnow():
                self._lock(until)
        self.async_on_remove(self._cancel)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._lock(dt_util.utcnow() + LOCK_DURATION)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._cancel()
        self.coordinator.blind_locks.pop(self.blind, None)
        self.async_write_ha_state()
