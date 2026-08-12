"""Status entity for Hassio Data Log."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HassioDataLogRuntime
from .const import DOMAIN, SIGNAL_STATUS_UPDATED


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the delivery-status sensor."""
    runtime: HassioDataLogRuntime = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([HassioDataLogStatusSensor(runtime)])


class HassioDataLogStatusSensor(SensorEntity):
    """Show delivery state and diagnostics in Home Assistant."""

    _attr_has_entity_name = True
    _attr_translation_key = "delivery_status"
    _attr_icon = "mdi:database-sync-outline"

    def __init__(self, runtime: HassioDataLogRuntime) -> None:
        self._runtime = runtime
        self._attr_unique_id = f"{runtime.entry.entry_id}_delivery_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, runtime.entry.entry_id)},
            name="Hassio Data Log",
            manufacturer="Hassio Data Log",
            model="Logger integration",
            configuration_url=runtime.entry.data["logger_url"],
        )

    @property
    def native_value(self) -> str:
        if self._runtime.reachable is True:
            return "Connected"
        if self._runtime.reachable is False:
            return "Retrying"
        return "Starting"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._runtime.status

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_STATUS_UPDATED}_{self._runtime.entry.entry_id}",
                self.async_write_ha_state,
            )
        )
