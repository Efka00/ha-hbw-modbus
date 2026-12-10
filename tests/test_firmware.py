"""Firmware-Update über den Bus: hochladen am Bus-Gerät, installieren je Modul
oder für alle (Bootloader im nachgebauten Gateway)."""

from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.hbw_modbus.const import CONF_DEVICE_ADDRESS, CONF_KIND, DOMAIN, KIND_BUS

from .fake_gateway import FakeBlModule, FakeSwModule

HOST = "127.0.0.1"


@pytest.fixture(autouse=True)
def own_config_dir(hass: HomeAssistant, tmp_path: Path) -> None:
    """Hochgeladene Dateien je Test in einem eigenen Ordner (sonst teilen sich
    alle Tests den Konfigurationsordner der Testumgebung)."""
    hass.config.config_dir = str(tmp_path / "config")


def hex_file(fw_id: bytes, size: int = 6000) -> str:
    """Intel-HEX einer erfundenen Firmware mit Kennung."""
    image = bytes((i * 7) & 0xFF for i in range(size))
    image = image[:3000] + fw_id + b"\x00" + image[3000 + len(fw_id) + 1:]
    lines = []
    for a in range(0, len(image), 16):
        chunk = image[a:a + 16]
        rec = bytes([len(chunk), a >> 8, a & 0xFF, 0]) + chunk
        lines.append(":" + (rec + bytes([-sum(rec) & 0xFF])).hex().upper())
    return "\n".join([*lines, ":00000001FF"]) + "\n"


async def _entry(hass: HomeAssistant, gateway, uid: str, data: dict, title: str) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title=title, unique_id=uid, data={CONF_HOST: HOST, CONF_PORT: gateway.port, **data})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _setup(hass: HomeAssistant, gateway, **mods) -> MockConfigEntry:
    gateway.modules.clear()
    for unit, mod in mods.items():
        gateway.modules[int(unit[1:])] = mod
    bus = await _entry(hass, gateway, f"bus:{HOST}:{gateway.port}", {CONF_KIND: KIND_BUS}, "HBW-Bus")
    for unit in mods:
        u = int(unit[1:])
        await _entry(hass, gateway, f"{HOST}:{gateway.port}:{u}", {CONF_DEVICE_ADDRESS: u}, f"HBWMB_A{u:02d}")
    return bus


async def _upload(hass: HomeAssistant, bus: MockConfigEntry, text: str, tmp_path: Path):
    path = tmp_path / "upload.hex"
    path.write_text(text)

    @contextmanager
    def fake_upload(_hass, _file_id):
        yield path

    result = await hass.config_entries.options.async_init(bus.entry_id)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "firmware"
    with patch("custom_components.hbw_modbus.config_flow.process_uploaded_file", fake_upload):
        return await hass.config_entries.options.async_configure(result["flow_id"], {"firmware_file": "01234567-89ab-cdef-0123-456789abcdef"})


async def _install(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call("update", "install", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_upload_and_install(hass: HomeAssistant, gateway, tmp_path) -> None:
    a03 = FakeSwModule(firmware=0x0113, outputs=0b101)
    bus = await _setup(hass, gateway, a03=a03)
    upd = "update.hbwmb_a03_firmware"
    assert hass.states.get(upd).state == "off"          # noch keine Datei

    result = await _upload(hass, bus, "kaputt\n", tmp_path)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "invalid_firmware"}
    result = await _upload(hass, bus, hex_file(b"keine Kennung"), tmp_path)
    assert result["errors"] == {"base": "invalid_firmware"}

    result = await _upload(hass, bus, hex_file(b"HBWMBFW:Sw:12:0x0114"), tmp_path)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "firmware_saved"
    assert result["description_placeholders"]["modules"] == "HBWMB_A03"
    assert Path(hass.config.path(DOMAIN, "firmware", "HBW-MB-Sw-12.hex")).is_file()
    state = hass.states.get(upd)
    assert state.state == "on" and state.attributes["installed_version"] == "1.13"
    assert state.attributes["latest_version"] == "1.14"

    await _install(hass, upd)
    assert a03.firmware == 0x0114 and not a03.in_boot
    assert a03.outputs == 0b101                         # Relais unverändert
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(upd)
    assert state.state == "off" and state.attributes["installed_version"] == "1.14"


async def test_refused(hass: HomeAssistant, gateway, tmp_path) -> None:
    a03 = FakeSwModule(firmware=0x0113, bootloader=False)
    bus = await _setup(hass, gateway, a03=a03)
    await _upload(hass, bus, hex_file(b"HBWMBFW:Sw:12:0x0114"), tmp_path)
    with pytest.raises(HomeAssistantError, match="ISP"):
        await _install(hass, "update.hbwmb_a03_firmware")
    a03.bootloader, a03.busy = True, True
    with pytest.raises(HomeAssistantError, match="Rollladen"):
        await _install(hass, "update.hbwmb_a03_firmware")
    assert a03.firmware == 0x0113 and not a03.in_boot

    # Rollladen-Firmware passt nicht zum Schaltmodul: keine Anzeige
    await _upload(hass, bus, hex_file(b"HBWMBFW:Bl:4:0x0110"), tmp_path)
    assert hass.states.get("update.hbwmb_a03_firmware").attributes["latest_version"] == "1.14"


async def test_interrupted_and_resumed(hass: HomeAssistant, gateway, tmp_path) -> None:
    a03 = FakeSwModule(firmware=0x0113)
    bus = await _setup(hass, gateway, a03=a03)
    await _upload(hass, bus, hex_file(b"HBWMBFW:Sw:12:0x0114"), tmp_path)
    a03.fail_page = 7

    def fail_always(pdu, orig=a03.boot_handle):   # Seite 7 bleibt immer ohne Antwort
        if pdu[0] == 16 and pdu[1:3] == b"\xb1\x00" and pdu[6:8] == b"\x00\x07":
            return None
        return orig(pdu)

    a03.boot_handle = fail_always
    with pytest.raises(HomeAssistantError, match="Bootloader"):
        await _install(hass, "update.hbwmb_a03_firmware")
    assert a03.in_boot and a03.firmware == 0x0113    # wartet im Bootloader
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("switch.hbwmb_a03_kanal_1").state == "unavailable"

    del a03.boot_handle                              # Störung weg: noch einmal installieren
    await _install(hass, "update.hbwmb_a03_firmware")
    assert a03.firmware == 0x0114 and not a03.in_boot


async def test_update_all(hass: HomeAssistant, gateway, tmp_path) -> None:
    a03 = FakeSwModule(firmware=0x0113)
    a04 = FakeSwModule(firmware=0x0113, stored_id=4)
    a05 = FakeBlModule(firmware=0x0109, stored_id=5)
    bus = await _setup(hass, gateway, a03=a03, a04=a04, a05=a05)
    await _upload(hass, bus, hex_file(b"HBWMBFW:Sw:12:0x0114"), tmp_path)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.hbw_bus_alle_module_aktualisieren"}, blocking=True
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (a03.firmware, a04.firmware, a05.firmware) == (0x0114, 0x0114, 0x0109)
