"""Diagnosewerte eines Moduls, Zählerstand und Leistung beim Zählermodul."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import time
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import HbwConfigEntry, is_bus
from .discovery import STATUSES, HbwBus
from .client import GATEWAY_STATES, ModbusError
from .channel import free_channels
from .number import channel_power
from .const import (
    HR_BLIND_ACT,
    HR_BLIND_DIR,
    KIND_BLIND,
    KIND_SWITCH,
    CONF_MIN_POWER,
    CONF_PULSES_PER_KWH,
    DEFAULT_MIN_POWER,
    DEFAULT_PULSES_PER_KWH,
    DOMAIN,
    KIND_S0,
    NO_PULSE,
    RESET_CAUSES,
)
from .coordinator import HbwCoordinator, ModuleData, firmware_str
from .entity import HbwEntity


@dataclass(frozen=True, kw_only=True)
class HbwSensorDescription(SensorEntityDescription):
    value_fn: Callable[[ModuleData], int | float | str | None]
    needs_diag: bool = False
    needs_bus: bool = False
    needs_fail: bool = False
    attrs_fn: Callable[[ModuleData], dict[str, Any]] | None = None


def _uptime(d: ModuleData) -> str:
    """Laufzeit als „12 d 3 h 15 min“ (die Oberfläche von HA zeigt lange
    Zeitdauern nur als Stunden). Ändert sich nur einmal pro Minute."""
    sec = ((d.diag[4] << 16) | d.diag[5]) if d.diag is not None else d.info[4] * 60   # alt: nur Minuten
    return format_uptime(sec)


def format_uptime(sec: int) -> str:
    days, rest = divmod(sec // 60, 1440)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h {minutes} min"
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _reset_cause(d: ModuleData) -> str | None:
    assert d.diag is not None
    return RESET_CAUSES[d.diag[0]] if d.diag[0] < len(RESET_CAUSES) else "unknown"


DIAG_SENSORS: tuple[HbwSensorDescription, ...] = (
    HbwSensorDescription(
        key="uptime",
        translation_key="uptime",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_uptime,
    ),
    HbwSensorDescription(
        key="crc_errors",
        translation_key="crc_errors",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.crc_errors if d.crc_errors is not None else d.info[5],
        attrs_fn=lambda d: {"since": d.crc_since, "since_module_start": d.info[5]},
    ),
    HbwSensorDescription(
        key="reset_cause",
        translation_key="reset_cause",
        device_class=SensorDeviceClass.ENUM,
        options=RESET_CAUSES,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_diag=True,
        value_fn=_reset_cause,
    ),
    HbwSensorDescription(
        key="watchdog_restarts",
        translation_key="watchdog_restarts",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_diag=True,
        value_fn=lambda d: d.diag[1] if d.diag else None,
    ),
    HbwSensorDescription(
        key="boot_count",
        translation_key="boot_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_diag=True,
        value_fn=lambda d: d.diag[2] if d.diag else None,
    ),
    HbwSensorDescription(
        key="bus_error_rate",
        translation_key="bus_error_rate",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_bus=True,
        value_fn=lambda d: d.bus_error_rate,
    ),
    HbwSensorDescription(
        key="lost_requests",
        translation_key="lost_requests",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_bus=True,
        value_fn=lambda d: d.lost_requests,
    ),
    HbwSensorDescription(
        key="lost_responses",
        translation_key="lost_responses",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_bus=True,
        value_fn=lambda d: d.lost_responses,
    ),
    HbwSensorDescription(
        key="fail_count",
        translation_key="fail_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_fail=True,
        value_fn=lambda d: d.fail_count,
    ),
    HbwSensorDescription(
        key="supply_voltage",
        translation_key="supply_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.MILLIVOLT,
        suggested_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        needs_diag=True,
        value_fn=lambda d: (d.diag[3] or None) if d.diag else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: HbwConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if is_bus(entry):
        async_add_entities([HbwSearchStatus(entry.runtime_data), HbwGatewayStatus(entry.runtime_data)])
        return
    coordinator = entry.runtime_data.coordinator
    entities: list[SensorEntity] = [
        HbwSensor(coordinator, desc)
        for desc in DIAG_SENSORS
        if (coordinator.info.has_diag or not desc.needs_diag)
        and (coordinator.info.has_bus_stats or not desc.needs_bus)
        and (coordinator.info.has_fail or not desc.needs_fail)
    ]
    entities.append(HbwBackupSensor(coordinator))
    if coordinator.info.has_extra:
        entities += relay_sensors(coordinator)
    if coordinator.info.kind == KIND_SWITCH:
        for ch in free_channels(coordinator):
            watts = channel_power(entry, ch)
            if watts > 0:
                entities += [HbwEstPower(coordinator, ch, watts), HbwEstEnergy(coordinator, ch, watts)]
    entities += [HbwTeachSensor(coordinator, n) for n in range(1, coordinator.blind_count + 1)]
    if coordinator.info.kind == KIND_S0:
        ppk = int(entry.options.get(CONF_PULSES_PER_KWH, DEFAULT_PULSES_PER_KWH))
        min_power = int(entry.options.get(CONF_MIN_POWER, DEFAULT_MIN_POWER))
        for ch in range(1, coordinator.info.channels + 1):
            entities.append(HbwEnergySensor(coordinator, ch, ppk))
            entities.append(HbwPowerSensor(coordinator, ch, ppk, min_power))
    async_add_entities(entities)


class HbwSensor(HbwEntity, SensorEntity):
    entity_description: HbwSensorDescription

    def __init__(self, coordinator: HbwCoordinator, description: HbwSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | float | str | None:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator.data) if fn else None


def relay_sensors(c: HbwCoordinator) -> list[SensorEntity]:
    """Schaltspiele: je Kanal am Kanalgerät, Motor und Richtung am Rollladengerät."""
    out: list[SensorEntity] = []
    if c.info.kind == KIND_SWITCH:
        out += [HbwRelaySensor(c, ch - 1, "relay_count", channel=ch) for ch in free_channels(c)]
        config = c.data.config
        if c.blind_count and config:
            out.append(HbwRelaySensor(c, config[HR_BLIND_ACT] - 1, "relay_count_motor", blind=1))
            out.append(HbwRelaySensor(c, config[HR_BLIND_DIR] - 1, "relay_count_direction", blind=1))
    elif c.info.kind == KIND_BLIND:
        for n in range(1, c.blind_count + 1):
            out.append(HbwRelaySensor(c, 2 * (n - 1), "relay_count_motor", blind=n))
            out.append(HbwRelaySensor(c, 2 * (n - 1) + 1, "relay_count_direction", blind=n))
    return out


class HbwRelaySensor(HbwEntity, SensorEntity):
    """Schaltspiele eines Relais, in HA dauerhaft aufsummiert. Das Modul zählt
    ab seinem Start (IR40..), HA liest einmal pro Minute."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, c: HbwCoordinator, index: int, key: str, channel: int | None = None, blind: int = 0) -> None:
        super().__init__(c, f"relay_{index}", channel, blind)
        self._attr_translation_key = key
        self.index = index

    @property
    def native_value(self) -> int | None:
        relays = self.coordinator.data.relays
        return relays[self.index] if len(relays) > self.index else None


class HbwEstPower(HbwEntity, SensorEntity):
    """Geschätzte Leistung: eingetragene Leistung, wenn der Kanal an ist."""

    _attr_translation_key = "est_power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    def __init__(self, c: HbwCoordinator, channel: int, watts: float) -> None:
        super().__init__(c, f"channel_{channel}_est_power", channel)
        self.bit = 1 << (channel - 1)
        self.watts = watts

    @property
    def native_value(self) -> float:
        return self.watts if self.coordinator.data.outputs & self.bit else 0.0


class HbwEstEnergy(HbwEntity, RestoreSensor):
    """Geschätzte Energie: Einschaltzeit × eingetragene Leistung, fortlaufend
    (fürs Energie-Dashboard). Zählt nur, solange HA das Modul erreicht."""

    _attr_translation_key = "est_energy"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 3

    def __init__(self, c: HbwCoordinator, channel: int, watts: float) -> None:
        super().__init__(c, f"channel_{channel}_est_energy", channel)
        self.bit = 1 << (channel - 1)
        self.watts = watts
        self._kwh = 0.0
        self._last: float | None = None
        self._on = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and last.native_value is not None:
            try:
                self._kwh = float(last.native_value)
            except (TypeError, ValueError):
                pass
        self._on = bool(self.coordinator.data.outputs & self.bit)
        self._last = time.monotonic()

    def _handle_coordinator_update(self) -> None:
        now = time.monotonic()
        if self._last is not None and self._on:
            self._kwh += self.watts * (now - self._last) / 3_600_000
        ok = self.coordinator.last_update_success
        self._on = ok and bool(self.coordinator.data.outputs & self.bit)
        self._last = now if ok else None
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> float:
        return round(self._kwh, 4)


class HbwBackupSensor(HbwEntity, SensorEntity):
    """Stand der Sicherung für den Modultausch (backup.py): wann sich zuletzt
    eine Einstellung im Modul geändert hat. Unbekannt, solange noch keine
    vollständige Sicherung vorliegt."""

    _attr_translation_key = "backup"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: HbwCoordinator) -> None:
        super().__init__(coordinator, "backup")

    @property
    def native_value(self) -> datetime | None:
        backup = self.coordinator.backup
        return dt_util.parse_datetime(backup.get("changed", "")) if backup else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        backup = self.coordinator.backup
        if not backup:
            return {}
        return {
            "registers": len(backup.get("registers", {})),
            "firmware": firmware_str(int(backup.get("firmware", 0))),
        }


class HbwEnergySensor(HbwEntity, SensorEntity):
    """Zählerstand eines Eingangs in kWh (für das Energie-Dashboard)."""

    _attr_translation_key = "energy"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 3

    def __init__(self, coordinator: HbwCoordinator, channel: int, pulses_per_kwh: int) -> None:
        super().__init__(coordinator, f"energy_{channel}", channel)
        self.channel = channel
        self.ppk = pulses_per_kwh

    @property
    def native_value(self) -> float | None:
        counts = self.coordinator.data.counts
        return counts[self.channel - 1] / self.ppk if len(counts) >= self.channel else None

    @property
    def extra_state_attributes(self) -> dict[str, int]:
        counts = self.coordinator.data.counts
        return {"pulses": counts[self.channel - 1]} if len(counts) >= self.channel else {}

    async def async_set_meter_reading(self, value: float) -> None:
        """Zählerstand in kWh setzen, z. B. auf den Stand des echten Zählers."""
        try:
            await self.coordinator.async_set_count(self.channel, round(value * self.ppk))
        except ModbusError as err:
            raise HomeAssistantError(f"Eingang {self.channel}: {err}") from err


class HbwPowerSensor(HbwEntity, SensorEntity):
    """Aktuelle Leistung aus dem Impulsabstand. Kommen keine Impulse mehr,
    sinkt sie mit der Zeit seit dem letzten Impuls ab (höchstens 1 Impuls
    seitdem). Unter der Mindestleistung zeigt sie 0 W."""

    _attr_translation_key = "power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: HbwCoordinator, channel: int, pulses_per_kwh: int, min_power: int) -> None:
        super().__init__(coordinator, f"power_{channel}", channel)
        self.channel = channel
        self.ppk = pulses_per_kwh
        self.min_power = min_power

    @property
    def native_value(self) -> float | None:
        d = self.coordinator.data
        if len(d.since) < self.channel:
            return None
        since = d.since[self.channel - 1]
        if since == NO_PULSE:
            return 0.0   # seit dem Start noch kein Impuls
        ms = max(d.intervals[self.channel - 1], since)
        if ms <= 0:
            return None
        watts = 3_600_000_000 / (self.ppk * ms)
        return 0.0 if watts < self.min_power else watts


class HbwSearchStatus(SensorEntity):
    """Rückmeldung der Suche am Bus-Gerät: läuft (mit Fortschritt), nichts
    gefunden, neues Modul gefunden. Ergebnis und Zeitpunkt als Attribute."""

    _attr_has_entity_name = True
    _attr_translation_key = "search_status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES
    _attr_should_poll = False

    def __init__(self, bus: HbwBus) -> None:
        self._bus = bus
        self._attr_unique_id = f"{bus.entry.unique_id}_search_status"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, bus.entry.unique_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._bus.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str:
        return self._bus.status

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        return {
            "progress": self._bus.progress,
            "result": self._bus.result,
            "last_search": self._bus.last_search.isoformat() if self._bus.last_search else None,
        }


class HbwGatewayStatus(SensorEntity):
    """Zustand des Gateways am Bus-Gerät: verbunden, nicht erreichbar oder
    Bus stumm (Gateway erreichbar, aber kein Modul antwortet). Abgeleitet aus
    den normalen Abfragen der Module, ohne eigene Anfragen."""

    _attr_has_entity_name = True
    _attr_translation_key = "gateway"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = GATEWAY_STATES
    _attr_should_poll = False

    def __init__(self, bus: HbwBus) -> None:
        self._client = bus.client
        self._attr_unique_id = f"{bus.entry.unique_id}_gateway"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, bus.entry.unique_id)})

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._client.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str | None:
        return self._client.gateway_status

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        since = self._client.gateway_since
        return {"since": dt_util.utc_from_timestamp(since).isoformat() if since else None}


# Einlernschritt der Firmware (IR22..) -> Zustand des Sensors „Einlernen“
TEACH_STEPS = ["off", "closing", "wait_lift", "wait_mid", "wait_top", "wait_bottom"]
TEACH_STATES = [*TEACH_STEPS, "done"]


class HbwTeachSensor(HbwEntity, SensorEntity):
    """Einlernfahrt eines Rollladens: was gerade passiert und welcher Marker
    als Nächstes kommt. „Fertig“, bis eine neue Einlernfahrt beginnt."""

    _attr_translation_key = "teach"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = TEACH_STATES

    def __init__(self, coordinator: HbwCoordinator, blind: int) -> None:
        super().__init__(coordinator, f"blind{blind}_teach", blind=blind)
        self.blind = blind

    @property
    def native_value(self) -> str | None:
        blinds = self.coordinator.data.blinds
        if len(blinds) < self.blind:
            return None
        step = blinds[self.blind - 1]["teach"]
        if step == 0 and self.blind in self.coordinator.teach_done:
            return "done"
        return TEACH_STEPS[step] if step < len(TEACH_STEPS) else None
