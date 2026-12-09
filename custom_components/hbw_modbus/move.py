"""Gateway umziehen: neue IP-Adresse oder neuer Port für alle Einträge daran.

Die IDs der Einträge, Geräte und Entitäten enthalten die Adresse des
Gateways („192.168.1.42:502:3_crc_errors“). Beim Umzug werden sie in den
Registern von HA mitgeändert; die Entitäts-IDs, Namen, Bereiche und damit
Dashboards und Automationen bleiben, wie sie sind. Gespeichertes je Modul
(Zählerstände, Sicherung, CRC-Nullpunkt) hängt an der entry_id und bleibt
ebenfalls.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import CONF_KIND, DEFAULT_PORT, DOMAIN, KIND_BUS
from .discovery import bus_unique_id

_LOGGER = logging.getLogger(__name__)


def bus_title(host: str, port: int) -> str:
    return f"HBW-Bus {host}" if port == DEFAULT_PORT else f"HBW-Bus {host}:{port}"


def gateway_entries(hass: HomeAssistant, host: str, port: int) -> list[ConfigEntry]:
    """Alle Einträge an diesem Gateway: Bus, Module und ignorierte Module."""
    prefix = f"{host}:{port}:"
    bus_uid = bus_unique_id(host, port)
    return [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if (e.data.get(CONF_HOST) == host and e.data.get(CONF_PORT) == port)
        or (e.unique_id or "").startswith(prefix)
        or e.unique_id == bus_uid
    ]


def _new_uid(uid: str, old: tuple[str, int], new: tuple[str, int]) -> str:
    if uid == bus_unique_id(*old):
        return bus_unique_id(*new)
    prefix = f"{old[0]}:{old[1]}:"
    if uid.startswith(prefix):
        return f"{new[0]}:{new[1]}:{uid[len(prefix):]}"
    return uid


async def async_move_gateway(hass: HomeAssistant, old: tuple[str, int], new: tuple[str, int]) -> int:
    """Alle Einträge von old nach new umziehen. Rückgabe: Anzahl der Einträge."""
    entries = gateway_entries(hass, *old)
    loaded = [e for e in entries if e.state is ConfigEntryState.LOADED]
    for entry in loaded:   # erst alle entladen: die gemeinsame Verbindung schließt
        await hass.config_entries.async_unload(entry.entry_id)

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for entry in entries:
        old_uid = entry.unique_id
        new_uid = _new_uid(old_uid, old, new) if old_uid else old_uid
        if old_uid and new_uid != old_uid:
            for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
                if ent.unique_id.startswith(old_uid):
                    ent_reg.async_update_entity(
                        ent.entity_id, new_unique_id=new_uid + ent.unique_id[len(old_uid):]
                    )
            for dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
                ids = {
                    (d, new_uid + v[len(old_uid):]) if d == DOMAIN and v.startswith(old_uid) else (d, v)
                    for d, v in dev.identifiers
                }
                if ids != dev.identifiers:
                    dev_reg.async_update_device(dev.id, new_identifiers=ids)
        changes: dict = {"unique_id": new_uid}
        if CONF_HOST in entry.data:
            changes["data"] = {**entry.data, CONF_HOST: new[0], CONF_PORT: new[1]}
        if entry.data.get(CONF_KIND) == KIND_BUS and entry.title == bus_title(*old):
            changes["title"] = bus_title(*new)
        hass.config_entries.async_update_entry(entry, **changes)

    for entry in loaded:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    _LOGGER.info(
        "Gateway %s:%s nach %s:%s umgezogen (%d Einträge)", *old, *new, len(entries)
    )
    return len(entries)
