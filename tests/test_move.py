"""Gateway umziehen (Neu konfigurieren) und Stand der Sicherung."""

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hbw_modbus.const import CONF_DEVICE_ADDRESS, CONF_KIND, DOMAIN, KIND_BUS

from .fake_gateway import FakeBlModule, FakeGateway, FakeSwModule

HOST = "127.0.0.1"


async def _entry(hass: HomeAssistant, port: int, uid: str, data: dict, title: str) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title=title, unique_id=uid, data={CONF_HOST: HOST, CONF_PORT: port, **data})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _setup(hass: HomeAssistant, gateway) -> tuple[MockConfigEntry, MockConfigEntry, MockConfigEntry]:
    gateway.modules.clear()
    gateway.modules[3] = FakeSwModule(firmware=0x0112, crc=4)
    gateway.modules[5] = FakeBlModule(firmware=0x0108)
    p = gateway.port
    bus = await _entry(hass, p, f"bus:{HOST}:{p}", {CONF_KIND: KIND_BUS}, f"HBW-Bus {HOST}:{p}")
    a03 = await _entry(hass, p, f"{HOST}:{p}:3", {CONF_DEVICE_ADDRESS: 3}, "HBWMB_A03")
    a05 = await _entry(hass, p, f"{HOST}:{p}:5", {CONF_DEVICE_ADDRESS: 5}, "HBWMB_A05")
    return bus, a03, a05


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, port: int):
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    assert result["description_placeholders"]["modules"] == "2"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: HOST, CONF_PORT: port}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def test_move_keeps_entities(hass: HomeAssistant, gateway) -> None:
    bus, a03, a05 = await _setup(hass, gateway)
    ent_reg = er.async_get(hass)
    entity_ids = {e.entity_id for x in (bus, a03, a05) for e in er.async_entries_for_config_entry(ent_reg, x.entry_id)}
    cover = ent_reg.async_get("cover.hbwmb_a05_rollladen_1")
    backup = a05.runtime_data.coordinator.backup
    assert backup is not None

    new = FakeGateway()
    new.modules = gateway.modules         # dieselben Module, jetzt hinter einem anderen Gateway
    await new.start()
    await gateway.stop()
    try:
        result = await _reconfigure(hass, a03, new.port)
        assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"

        p = new.port
        assert (bus.unique_id, a03.unique_id, a05.unique_id) == (f"bus:{HOST}:{p}", f"{HOST}:{p}:3", f"{HOST}:{p}:5")
        assert all(x.data[CONF_PORT] == p and x.state is ConfigEntryState.LOADED for x in (bus, a03, a05))
        assert bus.title == f"HBW-Bus {HOST}:{p}"
        # gleiche Entitäts-IDs, neue unique_ids; keine doppelten Entitäten
        now = {e.entity_id for x in (bus, a03, a05) for e in er.async_entries_for_config_entry(ent_reg, x.entry_id)}
        assert now == entity_ids
        moved = ent_reg.async_get("cover.hbwmb_a05_rollladen_1")
        suffix = cover.unique_id[len(f"{HOST}:{gateway.port}:5"):]
        assert moved.id == cover.id and moved.unique_id == f"{HOST}:{p}:5{suffix}"
        dev_reg = dr.async_get(hass)
        assert dev_reg.async_get_device_by_identifier((DOMAIN, f"{HOST}:{p}:3"), a03.entry_id) is not None
        assert dev_reg.async_get_device_by_identifier((DOMAIN, f"{HOST}:{gateway.port}:3"), a03.entry_id) is None
        assert dev_reg.async_get_device_by_identifier((DOMAIN, f"{HOST}:{p}:5_blind1"), a05.entry_id) is not None
        # Module antworten unter der neuen Adresse, Gespeichertes ist noch da
        assert hass.states.get("sensor.hbwmb_a03_crc_fehler").state == "4"
        assert hass.states.get("cover.hbwmb_a05_rollladen_1").state != "unavailable"
        assert a05.runtime_data.coordinator.backup == backup
        assert new.requests > 0
    finally:
        await new.stop()


async def test_move_refused(hass: HomeAssistant, gateway) -> None:
    bus, a03, _ = await _setup(hass, gateway)
    old_port = gateway.port

    # gleiche Adresse
    result = await _reconfigure(hass, bus, old_port)
    assert result["reason"] == "reconfigure_unchanged"

    # Gateway da, aber ohne diese Module
    empty = FakeGateway()
    await empty.start()
    try:
        result = await _reconfigure(hass, bus, empty.port)
        assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "no_module"}
    finally:
        await empty.stop()

    # niemand erreichbar (Port nach stop() frei)
    result = await _reconfigure(hass, bus, empty.port)
    assert result["errors"] == {"base": "gateway_unreachable"}

    # nichts geändert
    assert a03.unique_id == f"{HOST}:{old_port}:3" and a03.state is ConfigEntryState.LOADED


async def test_backup_sensor(hass: HomeAssistant, gateway) -> None:
    gateway.modules.clear()
    gateway.modules[3] = FakeSwModule(firmware=0x0112, invert=0b10)
    await _entry(hass, gateway.port, f"{HOST}:{gateway.port}:3", {CONF_DEVICE_ADDRESS: 3}, "HBWMB_A03")
    state = hass.states.get("sensor.hbwmb_a03_sicherung_der_einstellungen")
    assert state is not None and state.state not in ("unknown", "unavailable")
    assert state.attributes["firmware"] == "1.12"
    assert state.attributes["registers"] > 0


async def test_options_only_for_meter(hass: HomeAssistant) -> None:
    """„Konfigurieren“ gibt es beim Zählermodul (Impulse pro kWh) und am
    Bus-Gerät (Firmware hochladen), nicht bei Schalt- und Rollladenmodulen."""
    def entry(kind: str) -> MockConfigEntry:
        e = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST, CONF_PORT: 502, CONF_KIND: kind})
        e.add_to_hass(hass)
        return e

    assert entry("s0").supports_options
    assert not entry("sw").supports_options
    assert not entry("bl").supports_options
    assert entry(KIND_BUS).supports_options
    assert entry(KIND_BUS).supports_reconfigure



def test_uptime_text() -> None:
    from custom_components.hbw_modbus.sensor import format_uptime
    assert format_uptime(59) == "0 min"
    assert format_uptime(3725) == "1 h 2 min"
    assert format_uptime(12 * 86400 + 3 * 3600 + 15 * 60 + 30) == "12 d 3 h 15 min"
