"""Hassio Data Log custom integration."""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, timezone
from typing import Any, Callable

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .client import HassioDataLogClient
from .const import (
    ATTR_DATA,
    ATTR_EVENT_TYPE,
    ATTR_MESSAGE,
    CONF_ENTITY_ID,
    CONF_FRIENDLY_NAME,
    CONF_INTERVAL,
    CONF_LOGGER_URL,
    CONF_SENSORS,
    CONF_SENSOR_ID,
    CONF_SENSOR_KEY,
    DOMAIN,
    INTERVALS,
    MAX_QUEUE_SIZE,
    PLATFORMS,
    QUEUE_STORE_KEY,
    QUEUE_STORE_VERSION,
    SERVICE_LOG_EVENT,
    SERVICE_LOG_NOW,
    SIGNAL_STATUS_UPDATED,
    UNAVAILABLE_STATES,
)

_LOGGER = logging.getLogger(__name__)

SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_EVENT_TYPE): cv.string,
        vol.Optional(ATTR_MESSAGE): cv.string,
        vol.Optional(ATTR_DATA, default={}): dict,
    }
)

LOG_NOW_SERVICE_SCHEMA = vol.Schema({vol.Optional(CONF_ENTITY_ID): cv.entity_id})


class HassioDataLogRuntime:
    """Manage delivery, retry, and status for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.client = HassioDataLogClient(async_get_clientsession(hass), entry.data[CONF_LOGGER_URL])
        self._store = Store[dict[str, Any]](hass, QUEUE_STORE_VERSION, f"{QUEUE_STORE_KEY}.{entry.entry_id}")
        self._queue: list[dict[str, Any]] = []
        self._lock = asyncio.Lock()
        self._unsubscribers: list[Callable[[], None]] = []
        self._delivery_tasks: set[asyncio.Task[None]] = set()
        self.scheduler_started: datetime | None = None
        self.last_scheduled_run: datetime | None = None
        self.last_success: datetime | None = None
        self.last_failure: datetime | None = None
        self.failure_count = 0
        self.last_error: str | None = None
        self.reachable: bool | None = None
        self._source_status: dict[str, dict[str, Any]] = {}

    @property
    def status(self) -> dict[str, Any]:
        return {
            "logger_url": self.entry.data[CONF_LOGGER_URL],
            "reachable": self.reachable,
            "queued_records": len(self._queue),
            "failed_posts": self.failure_count,
            "last_success": self.last_success.isoformat() if self.last_success else None,
            "last_failure": self.last_failure.isoformat() if self.last_failure else None,
            "last_error": self.last_error,
            "configured_sensors": len(self.entry.options.get("sensors", [])),
            "sources_with_issues": sum(
                detail.get("status") in {"Unavailable", "Queued"}
                for detail in self.source_details
            ),
            "active_schedules": len(self._unsubscribers),
            "active_delivery_tasks": len(self._delivery_tasks),
            "scheduler_started": self.scheduler_started.isoformat() if self.scheduler_started else None,
            "last_scheduled_run": self.last_scheduled_run.isoformat() if self.last_scheduled_run else None,
            "configured_source_details": self.source_details,
        }

    @property
    def source_details(self) -> list[dict[str, Any]]:
        """Return compact, useful health information for configured sources."""
        details = []
        for sensor in self.entry.options.get(CONF_SENSORS, []):
            sensor_id = sensor[CONF_SENSOR_ID]
            details.append(
                {
                    "entity_id": sensor[CONF_ENTITY_ID],
                    "sensor_key": sensor.get(CONF_SENSOR_KEY) or sensor_id,
                    "friendly_name": sensor.get(CONF_FRIENDLY_NAME) or sensor[CONF_ENTITY_ID],
                    "interval": sensor.get(CONF_INTERVAL),
                    **self._source_status.get(sensor_id, {"status": "Waiting for first sample"}),
                }
            )
        return details

    async def async_start(self) -> None:
        stored = await self._store.async_load()
        self._queue = list((stored or {}).get("queue", []))[-MAX_QUEUE_SIZE:]
        for sensor in self.entry.options.get("sensors", []):
            interval = INTERVALS.get(sensor.get(CONF_INTERVAL))
            if interval is None:
                continue
            self._unsubscribers.append(
                async_track_time_interval(
                    self.hass,
                    self._make_sensor_schedule_callback(sensor),
                    interval,
                )
            )
            self._async_start_delivery(self.async_log_sensor(sensor))
        self._unsubscribers.append(
            async_track_time_interval(
                self.hass,
                self._async_queue_schedule_callback,
                INTERVALS["5m"],
            )
        )
        self._async_start_delivery(self.async_flush_queue())
        self.scheduler_started = datetime.now(timezone.utc)
        self._notify_status()

    async def async_stop(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        for task in self._delivery_tasks:
            task.cancel()
        if self._delivery_tasks:
            await asyncio.gather(*self._delivery_tasks, return_exceptions=True)
        self._delivery_tasks.clear()
        await self._save_queue()

    def _make_sensor_schedule_callback(self, sensor: dict[str, Any]) -> Callable[[datetime], None]:
        """Create the synchronous callback required by HA's interval helper."""

        @callback
        def _async_log_scheduled_sensor(now: datetime) -> None:
            self.last_scheduled_run = now
            self._notify_status()
            self._async_start_delivery(self.async_log_sensor(sensor))

        return _async_log_scheduled_sensor

    @callback
    def _async_queue_schedule_callback(self, now: datetime) -> None:
        """Schedule a persistent-queue retry from Home Assistant's timer."""
        self._async_start_delivery(self.async_flush_queue())

    @callback
    def _async_start_delivery(self, coroutine) -> None:
        """Start and retain a delivery task until it has completed."""
        task = self.entry.async_create_background_task(
            self.hass, coroutine, f"{DOMAIN}_delivery", eager_start=True
        )
        self._delivery_tasks.add(task)
        task.add_done_callback(self._delivery_tasks.discard)

    async def async_log_sensor(self, sensor: dict[str, Any]) -> None:
        entity_id = sensor[CONF_ENTITY_ID]
        sensor_id = sensor[CONF_SENSOR_ID]
        state = self.hass.states.get(entity_id)
        if state is None or state.state.lower() in UNAVAILABLE_STATES:
            _LOGGER.debug("Skipping unavailable telemetry entity %s", entity_id)
            self._update_source_status(sensor_id, status="Unavailable", last_error="Entity has no usable state")
            return
        attributes = state.attributes
        self._update_source_status(sensor_id, status="Uploading", last_sampled=datetime.now(timezone.utc))
        delivered = await self.async_deliver(
            "/log/telemetry",
            {
                "sensor_key": sensor.get(CONF_SENSOR_KEY) or sensor[CONF_SENSOR_ID],
                "entity_id": entity_id,
                "value": _coerce_state_value(state.state),
                "friendly_name": attributes.get("friendly_name"),
                "unit_of_measurement": attributes.get("unit_of_measurement"),
                "device_class": attributes.get("device_class"),
                "state_class": attributes.get("state_class"),
                "logging_interval_seconds": int(INTERVALS[sensor[CONF_INTERVAL]].total_seconds()),
            },
            source_id=sensor_id,
        )
        if delivered:
            self._update_source_status(sensor_id, status="Uploaded", last_uploaded=datetime.now(timezone.utc), last_error=None)
        else:
            self._update_source_status(sensor_id, status="Queued", last_error=self.last_error)

    async def async_log_event(self, payload: dict[str, Any]) -> None:
        await self.async_deliver("/log/event", payload)

    async def async_deliver(
        self, path: str, payload: dict[str, Any], source_id: str | None = None
    ) -> bool:
        async with self._lock:
            if self._queue and not await self._async_flush_queue_locked():
                await self._async_enqueue(path, payload, source_id)
                return False
            if await self.client.post(path, payload):
                self._record_success()
                return True
            self._record_failure(f"Delivery to {path} failed")
            await self._async_enqueue(path, payload, source_id)
            return False

    async def async_flush_queue(self) -> None:
        async with self._lock:
            await self._async_flush_queue_locked()

    async def _async_flush_queue_locked(self) -> bool:
        while self._queue:
            record = self._queue[0]
            if not await self.client.post(record["path"], record["payload"]):
                self._record_failure(f"Queued delivery to {record['path']} failed")
                if source_id := record.get("source_id"):
                    self._update_source_status(source_id, status="Queued", last_error=self.last_error)
                await self._save_queue()
                return False
            self._queue.pop(0)
            self._record_success()
            if source_id := record.get("source_id"):
                self._update_source_status(
                    source_id, status="Uploaded", last_uploaded=datetime.now(timezone.utc), last_error=None
                )
            await self._save_queue()
        return True

    async def _async_enqueue(self, path: str, payload: dict[str, Any], source_id: str | None = None) -> None:
        record = {"path": path, "payload": payload}
        if source_id:
            record["source_id"] = source_id
        self._queue.append(record)
        if len(self._queue) > MAX_QUEUE_SIZE:
            self._queue = self._queue[-MAX_QUEUE_SIZE:]
            _LOGGER.warning("Hassio Data Log queue reached %s records; oldest records were discarded", MAX_QUEUE_SIZE)
        await self._save_queue()
        self._notify_status()

    async def _save_queue(self) -> None:
        await self._store.async_save({"queue": self._queue})

    def _record_success(self) -> None:
        self.last_success = datetime.now(timezone.utc)
        self.reachable = True
        self.last_error = None
        self._notify_status()

    def _record_failure(self, error: str) -> None:
        self.last_failure = datetime.now(timezone.utc)
        self.failure_count += 1
        self.last_error = error
        self.reachable = False
        self._notify_status()

    def _notify_status(self) -> None:
        async_dispatcher_send(self.hass, f"{SIGNAL_STATUS_UPDATED}_{self.entry.entry_id}")

    def _update_source_status(self, sensor_id: str, **updates: Any) -> None:
        """Update a configured source's transient delivery diagnostics."""
        status = self._source_status.setdefault(sensor_id, {})
        for key, value in updates.items():
            status[key] = value.isoformat() if isinstance(value, datetime) else value
        self._notify_status()


def _coerce_state_value(value: str) -> str | int | float | bool:
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        numeric = float(value)
    except ValueError:
        return value
    return int(numeric) if math.isfinite(numeric) and numeric.is_integer() else numeric if math.isfinite(numeric) else value


def _async_register_event_service(hass: HomeAssistant) -> None:
    async def _get_runtime() -> HassioDataLogRuntime | None:
        runtimes: dict[str, HassioDataLogRuntime] = hass.data[DOMAIN]
        if not runtimes:
            _LOGGER.error("Hassio Data Log is not configured")
            return None
        return next(iter(runtimes.values()))

    async def handle_log_event(call: ServiceCall) -> None:
        runtime = await _get_runtime()
        if runtime is None:
            return
        await runtime.async_log_event(
            {
                "event_type": call.data[ATTR_EVENT_TYPE],
                "message": call.data.get(ATTR_MESSAGE),
                "data": call.data.get(ATTR_DATA) or None,
            }
        )

    async def handle_log_now(call: ServiceCall) -> None:
        runtime = await _get_runtime()
        if runtime is None:
            return
        entity_id = call.data.get(CONF_ENTITY_ID)
        sensors = runtime.entry.options.get(CONF_SENSORS, [])
        selected = [sensor for sensor in sensors if sensor[CONF_ENTITY_ID] == entity_id] if entity_id else sensors
        if entity_id and not selected:
            _LOGGER.warning("%s is not configured for Hassio Data Log", entity_id)
            return
        await asyncio.gather(*(runtime.async_log_sensor(sensor) for sensor in selected))

    if not hass.services.has_service(DOMAIN, SERVICE_LOG_EVENT):
        hass.services.async_register(DOMAIN, SERVICE_LOG_EVENT, handle_log_event, schema=SERVICE_SCHEMA)
    if not hass.services.has_service(DOMAIN, SERVICE_LOG_NOW):
        hass.services.async_register(DOMAIN, SERVICE_LOG_NOW, handle_log_now, schema=LOG_NOW_SERVICE_SCHEMA)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    hass.data.setdefault(DOMAIN, {})
    _async_register_event_service(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    _async_register_event_service(hass)
    runtime = HassioDataLogRuntime(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime
    await runtime.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    runtime: HassioDataLogRuntime = hass.data[DOMAIN].pop(entry.entry_id)
    await runtime.async_stop()
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
