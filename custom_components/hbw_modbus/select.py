"""Einstellungen am Kanal- bzw. Rollladengerät: Typ des Kanals (Schalter
oder Licht), was der Notbetrieb bei einem Ausfall von HA tut, das
Einschaltverhalten nach einem Stromausfall; am Schaltmodul die Kanäle eines
Rollladens."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HbwConfigEntry
from .channel import channel_type, free_channels
from .client import ModbusError
from .const import (
    CHANNEL_TYPES,
    CONF_CHANNEL_TYPES,
    FAIL_BLIND_OPTIONS,
    FAIL_CHANNEL_OPTIONS,
    FAIL_NOTHING,
    FAIL_OFF,
    FAIL_ON,
    HR_BLIND_ACT,
    HR_BLIND_DIR,
    HR_BLIND_LOGIC,
    KIND_SWITCH,
    PWR_OPTIONS,
)
from .coordinator import HbwCoordinator
from .entity import HbwEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HbwConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    entities: list[SelectEntity] = [HbwChannelType(coordinator, ch) for ch in free_channels(coordinator)]
    if coordinator.info.has_fail:
        entities += [HbwFailChannel(coordinator, ch) for ch in free_channels(coordinator)]
        entities += [HbwFailBlind(coordinator, n) for n in range(1, coordinator.blind_count + 1)]
    if coordinator.info.kind == KIND_SWITCH:
        entities += [HbwBlindChannel(coordinator, reg) for reg in (HR_BLIND_ACT, HR_BLIND_DIR, HR_BLIND_LOGIC)]
        if coordinator.info.has_extra:
            entities += [HbwPowerOn(coordinator, ch) for ch in free_channels(coordinator)]
    async_add_entities(entities)


class HbwChannelType(HbwEntity, SelectEntity):
    """Schalter oder Licht. Eine Änderung lädt den Eintrag neu; die
    Entität behält ihren Namen, nur die Art (switch./light.) wechselt."""

    _attr_translation_key = "channel_type"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = CHANNEL_TYPES

    def __init__(self, coordinator: HbwCoordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_type", channel)
        self.channel = channel

    @property
    def current_option(self) -> str:
        assert self.coordinator.config_entry is not None
        return channel_type(self.coordinator.config_entry, self.channel)

    async def async_select_option(self, option: str) -> None:
        entry = self.coordinator.config_entry
        assert entry is not None
        types = dict(entry.options.get(CONF_CHANNEL_TYPES, {}))
        types[str(self.channel)] = option
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_CHANNEL_TYPES: types}
        )


class HbwFailChannel(HbwEntity, SelectEntity):
    """Notbetrieb: Kanal bei Ausfall von HA einschalten, ausschalten oder
    lassen (HR40/HR41, im Modul gespeichert)."""

    _attr_translation_key = "fail_channel"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = FAIL_CHANNEL_OPTIONS

    def __init__(self, coordinator: HbwCoordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_fail", channel)
        self.channel = channel

    @property
    def current_option(self) -> str | None:
        d = self.coordinator.data
        if d.fail_min is None:
            return None
        bit = 1 << (self.channel - 1)
        return FAIL_ON if d.fail_on & bit else FAIL_OFF if d.fail_off & bit else FAIL_NOTHING

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.async_set_fail_channel(self.channel, option)
        except ModbusError as err:
            raise HomeAssistantError(f"Kanal {self.channel}: {err}") from err


class HbwFailBlind(HbwEntity, SelectEntity):
    """Notbetrieb: Rollladen bei Ausfall von HA auffahren, zufahren oder
    stehen lassen (HR10n+9, im Modul gespeichert)."""

    _attr_translation_key = "fail_blind"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = FAIL_BLIND_OPTIONS

    def __init__(self, coordinator: HbwCoordinator, blind: int) -> None:
        super().__init__(coordinator, f"blind{blind}_fail", blind=blind)
        self.blind = blind

    @property
    def current_option(self) -> str | None:
        values = self.coordinator.data.fail_blind
        if len(values) < self.blind or values[self.blind - 1] > 2:
            return None
        return FAIL_BLIND_OPTIONS[values[self.blind - 1]]

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.async_set_fail_blind(self.blind, FAIL_BLIND_OPTIONS.index(option))
        except ModbusError as err:
            raise HomeAssistantError(f"Rollladen: {err}") from err


BLIND_LOGIC_OPTIONS = ["close", "open"]   # HR6: 0 = Richtungskanal an bedeutet zu


class HbwBlindChannel(HbwEntity, SelectEntity):
    """Rollladen auf zwei Kanälen des Schaltmoduls: Motor-Kanal (HR4),
    Richtungs-Kanal (HR5), Bedeutung des Richtungskanals (HR6). Nur im
    Stillstand änderbar; ändern sich die Kanäle, lädt der Eintrag neu und aus
    den zwei Kanalgeräten wird das Rollladengerät oder umgekehrt."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HbwCoordinator, register: int) -> None:
        key = {HR_BLIND_ACT: "blind_act", HR_BLIND_DIR: "blind_dir", HR_BLIND_LOGIC: "blind_logic"}[register]
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self.register = register
        if register == HR_BLIND_LOGIC:
            self._attr_options = BLIND_LOGIC_OPTIONS
        else:
            self._attr_options = ["none", *(str(ch) for ch in range(1, coordinator.info.channels + 1))]

    @property
    def current_option(self) -> str | None:
        config = self.coordinator.data.config
        if not config:
            return None
        v = config[self.register]
        if self.register == HR_BLIND_LOGIC:
            return BLIND_LOGIC_OPTIONS[v] if v < 2 else None
        return "none" if v == 0 else str(v) if v <= self.coordinator.info.channels else None

    async def async_select_option(self, option: str) -> None:
        if self.register == HR_BLIND_LOGIC:
            value = BLIND_LOGIC_OPTIONS.index(option)
        else:
            value = 0 if option == "none" else int(option)
        try:
            await self.coordinator.async_set_blind_config(self.register, value)
        except ModbusError as err:
            raise HomeAssistantError(f"Rollladen-Kanäle (erst stoppen?): {err}") from err


class HbwPowerOn(HbwEntity, SelectEntity):
    """Einschaltverhalten nach einem Stromausfall: letzter Zustand, aus oder
    an (HR42/43, ab HBW-MB-Sw v1.13). Nach einem Neustart ohne Reset
    (Watchdog, Firmware-Update) bleibt der Zustand ohnehin."""

    _attr_translation_key = "power_on"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = PWR_OPTIONS

    def __init__(self, coordinator: HbwCoordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_power_on", channel)
        self.channel = channel

    @property
    def current_option(self) -> str | None:
        return self.coordinator.power_on_mode(self.channel)

    async def async_select_option(self, option: str) -> None:
        free = sum(1 << (ch - 1) for ch in free_channels(self.coordinator))
        try:
            await self.coordinator.async_set_power_on(self.channel, option, free)
        except ModbusError as err:
            raise HomeAssistantError(f"Kanal {self.channel}: {err}") from err
