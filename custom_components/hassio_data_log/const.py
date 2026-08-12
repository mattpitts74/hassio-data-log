"""Constants for Hassio Data Log."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "hassio_data_log"

CONF_LOGGER_URL = "logger_url"
CONF_SENSORS = "sensors"
CONF_SENSOR_ID = "id"
CONF_ENTITY_ID = "entity_id"
CONF_INTERVAL = "interval"
CONF_FRIENDLY_NAME = "friendly_name"
CONF_SENSOR_KEY = "sensor_key"

SERVICE_LOG_EVENT = "log_event"
SERVICE_LOG_NOW = "log_now"
ATTR_EVENT_TYPE = "event_type"
ATTR_MESSAGE = "message"
ATTR_DATA = "data"

UNAVAILABLE_STATES = {"unknown", "unavailable", "none", ""}
INTERVALS: dict[str, timedelta] = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "60m": timedelta(minutes=60),
}
INTERVAL_LABELS = {
    "1m": "Every 1 minute",
    "5m": "Every 5 minutes",
    "15m": "Every 15 minutes",
    "30m": "Every 30 minutes",
    "60m": "Every 60 minutes",
}

PLATFORMS: list[Platform] = [Platform.SENSOR]
QUEUE_STORE_VERSION = 1
QUEUE_STORE_KEY = f"{DOMAIN}.queue"
MAX_QUEUE_SIZE = 500
QUEUE_RETRY_INTERVAL = timedelta(minutes=5)
SIGNAL_STATUS_UPDATED = f"{DOMAIN}_status_updated"
