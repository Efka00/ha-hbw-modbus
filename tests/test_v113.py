"""Funktionen ab HBW-MB-Sw v1.13 / HBW-MB-Bl v1.09 und neue Einstellungen:
Sammelbefehle, Einschaltverhalten je Kanal, Invertierung, Rollladen-Kanäle,
Schaltspiele, Relais-Test, Sperre, geschätzter Verbrauch, Neustart-Meldungen."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.hbw_modbus import coordinator as coord_mod
from custom_components.hbw_modbus import sensor as sensor_mod
from custom_components.hbw_modbus.const import CONF_DEVICE_ADDRESS, DOMAIN

from .fake_gateway import FakeBlModule, FakeModule, FakeSwModule


async def _module(hass: HomeAssistant, gateway, unit: int, mod: FakeModule, title: str, clear: bool = True) -> MockConfigEntry:
    if clear:
        gateway.modules.clear()
    gateway.modules[unit] = mod
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=f"127.0.0.1:{gateway.port}:{unit}",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: gateway.port, CONF_DEVICE_ADDRESS: unit},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll(hass: HomeAssistant, seconds: float = 6) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _call(hass: HomeAssistant, domain: str, service: str, data: dict) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def test_batched_switching(hass: HomeAssistant, gateway) -> None:
    mod = FakeSwModule(firmware=0x0113, outputs=0b1111)
    await _module(hass, gateway, 3, mod, "HBWMB_A03")
    mod.writes.clear()
    ids = [f"switch.hbwmb_a03_kanal_{ch}" for ch in (1, 2, 4)]
    await _call(hass, "switch", "turn_off", {"entity_id": ids})
    assert mod.writes == [(16, 44, 0), (16, 45, 0b1011)]   # ein Telegramm
    assert mod.outputs == 0b0100
    assert [_state(hass, e) for e in ids] == ["off", "off", "off"]
    assert _state(hass, "switch.hbwmb_a03_kanal_3") == "on"
    mod.writes.clear()
    await _call(hass, "switch", "turn_on", {"entity_id": "switch.hbwmb_a03_kanal_1"})
    assert mod.writes == [(16, 44, 0b0001), (16, 45, 0)] and mod.outputs == 0b0101


async def test_old_firmware_switches_by_coil(hass: HomeAssistant, gateway) -> None:
    mod = FakeSwModule(firmware=0x0112)
    await _module(hass, gateway, 3, mod, "HBWMB_A03")
    mod.writes.clear()
    await _call(hass, "switch", "turn_on", {"entity_id": "switch.hbwmb_a03_kanal_2"})
    assert mod.writes == [(5, 1, 0xFF00)]
    assert hass.states.get("select.hbwmb_a03_kanal_2_nach_stromausfall") is None
    assert hass.states.get("sensor.hbwmb_a03_kanal_2_schaltspiele") is None


async def test_power_on_behaviour(hass: HomeAssistant, gateway) -> None:
    mod = FakeSwModule(firmware=0x0113, power_on=0, pwr_on=0b0001)
    entry = await _module(hass, gateway, 3, mod, "HBWMB_A03")
    sel = "select.hbwmb_a03_kanal_{}_nach_stromausfall"
    assert _state(hass, sel.format(1)) == "on"
    assert _state(hass, sel.format(2)) == "off"          # HR3 = alle aus
    await _call(hass, "select", "select_option", {"entity_id": sel.format(2), "option": "last"})
    # Kanal 2 behält den letzten Zustand, alle anderen bleiben aus: erst HR43, dann HR3
    free = (1 << 12) - 1
    assert (mod.pwr_on, mod.pwr_off, mod.power_on) == (0b0001, free & ~0b0011, 1)
    assert [_state(hass, sel.format(ch)) for ch in (1, 2, 3)] == ["on", "last", "off"]
    await _call(hass, "select", "select_option", {"entity_id": sel.format(3), "option": "on"})
    assert mod.pwr_on == 0b0101 and not mod.pwr_off & 0b0100
    regs = entry.runtime_data.coordinator.backup["registers"]
    assert (regs["42"], regs["43"]) == (mod.pwr_on, mod.pwr_off)   # gehört zur Sicherung


async def test_invert_and_blind_channels(hass: HomeAssistant, gateway) -> None:
    mod = FakeSwModule(firmware=0x0112, invert=0b0100)
    await _module(hass, gateway, 3, mod, "HBWMB_A03")
    assert _state(hass, "switch.hbwmb_a03_kanal_3_invertiert") == "on"
    await _call(hass, "switch", "turn_on", {"entity_id": "switch.hbwmb_a03_kanal_1_invertiert"})
    assert mod.invert == 0b0101
    await _call(hass, "switch", "turn_off", {"entity_id": "switch.hbwmb_a03_kanal_3_invertiert"})
    assert mod.invert == 0b0001

    assert _state(hass, "select.hbwmb_a03_rollladen_motor_kanal") == "none"
    await _call(hass, "select", "select_option", {"entity_id": "select.hbwmb_a03_rollladen_richtungs_kanal", "option": "1"})
    await _call(hass, "select", "select_option", {"entity_id": "select.hbwmb_a03_rollladen_motor_kanal", "option": "2"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (mod.blind_act, mod.blind_dir) == (2, 1)
    await _poll(hass)   # Eintrag lädt neu: aus Kanal 1 und 2 wird der Rollladen
    assert hass.states.get("cover.hbwmb_a03_rollladen") is not None
    assert hass.states.get("switch.hbwmb_a03_kanal_1") is None
    await _call(hass, "select", "select_option", {"entity_id": "select.hbwmb_a03_rollladen_richtungskanal_an", "option": "open"})
    assert mod.blind_up == 1


async def test_relay_counts_and_restart(hass: HomeAssistant, gateway) -> None:
    mod = FakeBlModule(firmware=0x0109)
    mod.relays[:8] = [10, 20, 30, 40, 50, 60, 70, 80]
    entry = await _module(hass, gateway, 5, mod, "HBWMB_A05")
    assert _state(hass, "sensor.hbwmb_a05_rollladen_2_schaltspiele_motor") == "30"
    assert _state(hass, "sensor.hbwmb_a05_rollladen_2_schaltspiele_richtung") == "40"
    mod.relays[2] = 33
    await _poll(hass, 6)
    assert _state(hass, "sensor.hbwmb_a05_rollladen_2_schaltspiele_motor") == "30"   # nur jede Minute gelesen
    for _ in range(11):
        await _poll(hass, 6)
    assert _state(hass, "sensor.hbwmb_a05_rollladen_2_schaltspiele_motor") == "33"
    # Modul startet neu: zählt ab 0, HA summiert weiter
    mod.diag[2] += 1
    mod.relays[2] = 4
    await hass.config_entries.async_reload(entry.entry_id)   # Summe übersteht auch das Neuladen
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _state(hass, "sensor.hbwmb_a05_rollladen_2_schaltspiele_motor") == "37"


async def test_relay_test_and_lock(hass: HomeAssistant, gateway, monkeypatch) -> None:
    monkeypatch.setattr(coord_mod, "RELAY_TEST_SECONDS", 0)
    mod = FakeBlModule(firmware=0x0109)
    entry = await _module(hass, gateway, 5, mod, "HBWMB_A05")
    await _call(hass, "button", "press", {"entity_id": "button.hbwmb_a05_rollladen_3_relais_test"})
    assert [b.tests for b in mod.blinds] == [0, 0, 1, 0]
    await _call(hass, "button", "press", {"entity_id": "button.hbwmb_a05_relais_test_aller_rollladen"})
    assert [b.tests for b in mod.blinds] == [1, 1, 2, 1]

    # Sperre: Fahren still ignoriert, Stopp geht, Einlernen und Test abgelehnt
    lock = "switch.hbwmb_a05_rollladen_1_gesperrt"
    await _call(hass, "switch", "turn_on", {"entity_id": lock})
    assert _state(hass, lock) == "on" and hass.states.get(lock).attributes["until"]
    mod.writes.clear()
    await _call(hass, "cover", "close_cover", {"entity_id": "cover.hbwmb_a05_rollladen_1"})
    await _call(hass, "cover", "set_cover_position", {"entity_id": "cover.hbwmb_a05_rollladen_1", "position": 40})
    assert mod.writes == []
    await _call(hass, "cover", "stop_cover", {"entity_id": "cover.hbwmb_a05_rollladen_1"})
    assert mod.writes == [(6, 10, 2)]
    with pytest.raises(HomeAssistantError):
        await _call(hass, "button", "press", {"entity_id": "button.hbwmb_a05_rollladen_1_einlernfahrt_starten"})
    with pytest.raises(HomeAssistantError):
        await _call(hass, "button", "press", {"entity_id": "button.hbwmb_a05_rollladen_1_relais_test"})
    await _call(hass, "button", "press", {"entity_id": "button.hbwmb_a05_relais_test_aller_rollladen"})
    assert [b.tests for b in mod.blinds] == [1, 2, 3, 2]   # gesperrter Rollladen 1 übersprungen
    await _call(hass, "cover", "close_cover", {"entity_id": "cover.hbwmb_a05_rollladen_2"})
    assert mod.blinds[1].position == 0                     # die anderen fahren

    # übersteht ein Neuladen, hebt sich nach 4 h selbst auf
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, lock) == "on"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=4, seconds=5))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _state(hass, lock) == "off"
    await _call(hass, "cover", "close_cover", {"entity_id": "cover.hbwmb_a05_rollladen_1"})
    assert mod.blinds[0].position == 0


async def test_estimated_energy(hass: HomeAssistant, gateway, monkeypatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(sensor_mod, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    mod = FakeSwModule(firmware=0x0112)
    entry = await _module(hass, gateway, 3, mod, "HBWMB_A03")
    assert hass.states.get("sensor.hbwmb_a03_kanal_1_leistung_geschatzt") is None
    await _call(hass, "number", "set_value", {"entity_id": "number.hbwmb_a03_kanal_1_leistung_bei_ein", "value": 12})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))   # Neuladen nach der Änderung
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["channel_power"] == {"1": 12.0}
    power, energy = "sensor.hbwmb_a03_kanal_1_leistung_geschatzt", "sensor.hbwmb_a03_kanal_1_energie_geschatzt"
    assert _state(hass, power) == "0.0"
    await _call(hass, "switch", "turn_on", {"entity_id": "switch.hbwmb_a03_kanal_1"})
    assert _state(hass, power) == "12.0"
    clock[0] += 1800   # eine halbe Stunde an
    await _call(hass, "switch", "turn_off", {"entity_id": "switch.hbwmb_a03_kanal_1"})
    assert float(_state(hass, energy)) == pytest.approx(0.006)
    clock[0] += 3600   # aus: zählt nicht
    await _poll(hass)
    assert float(_state(hass, energy)) == pytest.approx(0.006)


async def test_restart_messages(hass: HomeAssistant, gateway) -> None:
    events = async_capture_events(hass, f"{DOMAIN}_alarm")
    mods = {u: FakeSwModule(firmware=0x0112, stored_id=u) for u in (3, 4, 6, 7)}
    for k, (u, m) in enumerate(mods.items()):
        await _module(hass, gateway, u, m, f"HBWMB_A{u:02d}", clear=k == 0)
    await _poll(hass)
    assert events == []                      # erster Stand: nur merken

    for u in (3, 4, 6):                      # drei Module eingeschaltet: Stromausfall
        mods[u].diag[0], mods[u].diag[2], mods[u].diag[5] = 1, mods[u].diag[2] + 1, 30
    mods[7].diag[0], mods[7].diag[2] = 4, mods[7].diag[2] + 1   # eines durch den Watchdog
    await _poll(hass)
    assert events == []                      # wird erst gesammelt
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=100))
    await hass.async_block_till_done(wait_background_tasks=True)
    kinds = sorted(e.data["kind"] for e in events)
    assert kinds == ["power", "restart"]
    power = next(e for e in events if e.data["kind"] == "power")
    assert "Stromausfall im Verteiler: 3 Module" in power.data["message"]
    assert "HBWMB_A03, HBWMB_A04, HBWMB_A06" in power.data["message"]
    assert "Watchdog" in next(e for e in events if e.data["kind"] == "restart").data["message"]

    events.clear()                           # Reset-Taste/USB und Firmware-Update: gewollt, keine Meldung
    mods[3].diag[0], mods[3].diag[2] = 2, mods[3].diag[2] + 1
    mods[4].diag[0], mods[4].diag[2] = 5, mods[4].diag[2] + 1
    await _poll(hass)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=100))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert events == []
    assert _state(hass, "sensor.hbwmb_a04_neustart_grund") == "bootloader"
