"""CRC-Fehler in HA zurücksetzen: je Modul und am Bus für alle Module."""

from datetime import timedelta

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hbw_modbus.const import CONF_DEVICE_ADDRESS, CONF_KIND, DOMAIN, KIND_BUS

from .fake_gateway import FakeSwModule


async def _entry(hass: HomeAssistant, gateway, uid: str, data: dict, title: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title=title, unique_id=uid,
        data={CONF_HOST: "127.0.0.1", CONF_PORT: gateway.port, **data},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _poll(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _press(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


def _crc(hass: HomeAssistant, unit: int) -> str:
    return hass.states.get(f"sensor.hbwmb_a{unit:02d}_crc_fehler").state


async def test_reset_per_module(hass: HomeAssistant, gateway) -> None:
    gateway.modules.clear()
    gateway.modules[3] = mod = FakeSwModule(firmware=0x0112, crc=17)
    entry = await _entry(hass, gateway, f"127.0.0.1:{gateway.port}:3", {CONF_DEVICE_ADDRESS: 3}, "HBWMB_A03")
    assert _crc(hass, 3) == "17"

    await _press(hass, "button.hbwmb_a03_crc_fehler_zurucksetzen")
    state = hass.states.get("sensor.hbwmb_a03_crc_fehler")
    assert state.state == "0"
    assert state.attributes["since"] is not None and state.attributes["since_module_start"] == 17
    assert mod.writes == []                       # kein Busverkehr zum Modul

    mod.crc = 20
    await _poll(hass)
    assert _crc(hass, 3) == "3"

    # Nullpunkt übersteht einen Neustart von HA
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _crc(hass, 3) == "3"

    # Modul neu gestartet: zählt wieder ab 0, auch wenn es schnell über 17 kommt
    mod.diag[2] += 1
    mod.crc = 25
    await _poll(hass)
    assert _crc(hass, 3) == "25"


async def test_reset_all_on_bus(hass: HomeAssistant, gateway) -> None:
    gateway.modules.clear()
    gateway.modules[3] = a = FakeSwModule(firmware=0x0112, crc=5)
    gateway.modules[4] = b = FakeSwModule(firmware=0x0112, stored_id=4, crc=9)
    await _entry(hass, gateway, f"bus:127.0.0.1:{gateway.port}", {CONF_KIND: KIND_BUS}, "HBW-Bus")
    await _entry(hass, gateway, f"127.0.0.1:{gateway.port}:3", {CONF_DEVICE_ADDRESS: 3}, "HBWMB_A03")
    await _entry(hass, gateway, f"127.0.0.1:{gateway.port}:4", {CONF_DEVICE_ADDRESS: 4}, "HBWMB_A04")
    assert (_crc(hass, 3), _crc(hass, 4)) == ("5", "9")
    await _press(hass, "button.hbw_bus_crc_fehler_aller_module_zurucksetzen")
    assert (_crc(hass, 3), _crc(hass, 4)) == ("0", "0")
    a.crc, b.crc = 6, 9
    await _poll(hass)
    assert (_crc(hass, 3), _crc(hass, 4)) == ("1", "0")
