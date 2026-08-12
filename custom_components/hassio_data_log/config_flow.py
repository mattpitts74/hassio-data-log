"""Config and options flows for Hassio Data Log."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector
from homeassistant.util import slugify

from .const import (
    CONF_ENTITY_ID,
    CONF_FRIENDLY_NAME,
    CONF_INTERVAL,
    CONF_LOGGER_URL,
    CONF_SENSORS,
    CONF_SENSOR_ID,
    CONF_SENSOR_KEY,
    DOMAIN,
    INTERVAL_LABELS,
)
from .client import HassioDataLogClient


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure the endpoint used by Hassio Data Log."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            logger_url = user_input[CONF_LOGGER_URL].rstrip("/")
            if self._async_current_entries():
                return self.async_abort(reason="already_configured")
            if not await self._async_validate_logger(logger_url):
                return self.async_show_form(
                    step_id="user",
                    data_schema=self._logger_schema(logger_url),
                    errors={"base": "cannot_connect"},
                )
            return self.async_create_entry(title="Hassio Data Log", data={CONF_LOGGER_URL: logger_url})
        return self.async_show_form(
            step_id="user",
            data_schema=self._logger_schema(),
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None):
        """Change and verify the logger URL for an existing entry."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            logger_url = user_input[CONF_LOGGER_URL].rstrip("/")
            if not await self._async_validate_logger(logger_url):
                return self.async_show_form(
                    step_id="reconfigure",
                    data_schema=self._logger_schema(logger_url),
                    errors={"base": "cannot_connect"},
                )
            return self.async_update_reload_and_abort(
                entry, data_updates={CONF_LOGGER_URL: logger_url}
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._logger_schema(entry.data[CONF_LOGGER_URL]),
        )

    def _logger_schema(self, default: str | None = None) -> vol.Schema:
        marker = vol.Required(CONF_LOGGER_URL, default=default) if default else vol.Required(CONF_LOGGER_URL)
        return vol.Schema({marker: str})

    async def _async_validate_logger(self, logger_url: str) -> bool:
        return await HassioDataLogClient(
            async_get_clientsession(self.hass), logger_url
        ).async_health()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    """Add and remove independently scheduled entities."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        # Keep the primary navigation labels explicit. This makes the menu
        # readable even if Home Assistant is still serving an older cached
        # translation bundle after a manual integration update.
        return self.async_show_menu(
            step_id="init",
            menu_options={
                "add_sensor": "Add a sensor",
                "edit_sensor": "Change a sensor frequency",
                "remove_sensor": "Remove a sensor",
            },
        )

    async def async_step_add_sensor(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            sensors = [dict(sensor) for sensor in self.config_entry.options.get(CONF_SENSORS, [])]
            if any(sensor[CONF_ENTITY_ID] == user_input[CONF_ENTITY_ID] for sensor in sensors):
                return self.async_show_form(
                    step_id="add_sensor",
                    data_schema=self._sensor_schema(),
                    errors={"base": "entity_already_configured"},
                )
            sensors.append(
                {
                    CONF_SENSOR_ID: uuid4().hex,
                    CONF_SENSOR_KEY: self._new_sensor_key(
                        user_input[CONF_ENTITY_ID], sensors
                    ),
                    CONF_ENTITY_ID: user_input[CONF_ENTITY_ID],
                    CONF_INTERVAL: user_input[CONF_INTERVAL],
                    CONF_FRIENDLY_NAME: self._friendly_name(user_input[CONF_ENTITY_ID]),
                }
            )
            return self.async_create_entry(title="", data={CONF_SENSORS: sensors})
        return self.async_show_form(step_id="add_sensor", data_schema=self._sensor_schema())

    async def async_step_remove_sensor(self, user_input: dict[str, Any] | None = None):
        sensors = [dict(sensor) for sensor in self.config_entry.options.get(CONF_SENSORS, [])]
        if not sensors:
            return self.async_abort(reason="no_sensors_configured")
        if user_input is not None:
            sensors = [sensor for sensor in sensors if sensor[CONF_SENSOR_ID] != user_input[CONF_SENSOR_ID]]
            return self.async_create_entry(title="", data={CONF_SENSORS: sensors})
        options = self._sensor_options(sensors)
        return self.async_show_form(
            step_id="remove_sensor",
            data_schema=vol.Schema(
                {vol.Required(CONF_SENSOR_ID): selector.SelectSelector(selector.SelectSelectorConfig(options=options))}
            ),
        )

    async def async_step_edit_sensor(self, user_input: dict[str, Any] | None = None):
        """Select an existing sensor and save its new interval in one step."""
        sensors = [dict(sensor) for sensor in self.config_entry.options.get(CONF_SENSORS, [])]
        if not sensors:
            return self.async_abort(reason="no_sensors_configured")
        if user_input is not None:
            sensor = next(
                (sensor for sensor in sensors if sensor[CONF_SENSOR_ID] == user_input[CONF_SENSOR_ID]), None
            )
            if sensor is None:
                return self.async_abort(reason="sensor_not_found")
            sensor[CONF_INTERVAL] = user_input[CONF_INTERVAL]
            sensor[CONF_FRIENDLY_NAME] = self._friendly_name(sensor[CONF_ENTITY_ID])
            return self.async_create_entry(title="", data={CONF_SENSORS: sensors})
        return self.async_show_form(
            step_id="edit_sensor",
            data_schema=self._edit_sensor_schema(sensors),
        )

    @staticmethod
    def _sensor_schema() -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_ENTITY_ID): selector.EntitySelector(),
                vol.Required(CONF_INTERVAL, default="5m"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=value, label=label)
                            for value, label in INTERVAL_LABELS.items()
                        ]
                    )
                ),
            }
        )

    def _edit_sensor_schema(self, sensors: list[dict[str, Any]]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_SENSOR_ID): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=self._sensor_options(sensors))
                ),
                vol.Required(CONF_INTERVAL, default="5m"): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value=value, label=label)
                            for value, label in INTERVAL_LABELS.items()
                        ]
                    )
                ),
            }
        )

    def _sensor_options(self, sensors: list[dict[str, Any]]) -> list[selector.SelectOptionDict]:
        return [
            selector.SelectOptionDict(
                value=sensor[CONF_SENSOR_ID],
                label=self._sensor_label(sensor),
            )
            for sensor in sensors
        ]

    def _sensor_label(self, sensor: dict[str, Any]) -> str:
        entity_id = sensor[CONF_ENTITY_ID]
        state = self.hass.states.get(entity_id)
        name = state.attributes.get("friendly_name") if state else None
        interval = INTERVAL_LABELS.get(sensor.get(CONF_INTERVAL), "Unknown frequency")
        key = sensor.get(CONF_SENSOR_KEY) or sensor[CONF_SENSOR_ID]
        return f"{name or sensor.get(CONF_FRIENDLY_NAME) or entity_id} — {interval} [{key}]"

    def _friendly_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return str(state.attributes.get("friendly_name") or entity_id) if state else entity_id

    def _new_sensor_key(self, entity_id: str, sensors: list[dict[str, Any]]) -> str:
        """Derive a readable, unique stable key without making users type one."""
        base = slugify(self._friendly_name(entity_id)) or slugify(entity_id) or "sensor"
        used = {sensor.get(CONF_SENSOR_KEY) for sensor in sensors}
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        return candidate
