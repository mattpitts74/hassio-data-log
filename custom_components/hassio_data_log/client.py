"""HTTP client for the Hassio Data Log service."""

from __future__ import annotations

import logging
import asyncio
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

_LOGGER = logging.getLogger(__name__)


class HassioDataLogClient:
    """Post telemetry and automation events to a Hassio Data Log instance."""

    def __init__(self, session: ClientSession, base_url: str) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")

    async def post(self, path: str, payload: dict[str, Any]) -> bool:
        for attempt in range(2):
            try:
                async with self._session.post(
                    f"{self._base_url}{path}", json=payload, timeout=ClientTimeout(total=10)
                ) as response:
                    if 200 <= response.status < 300:
                        return True
                    body = await response.text()
                    _LOGGER.warning("Logger rejected %s with HTTP %s: %s", path, response.status, body[:300])
                    if response.status < 500:
                        return False
            except ClientError as err:
                _LOGGER.warning("Could not post %s to Hassio Data Log: %s", path, err)
            if attempt == 0:
                await asyncio.sleep(1)
        return False

    async def async_health(self) -> bool:
        """Return whether the logger health endpoint is reachable and healthy."""
        try:
            async with self._session.get(
                f"{self._base_url}/health", timeout=ClientTimeout(total=10)
            ) as response:
                return response.status == 200
        except ClientError:
            return False

    async def log_telemetry(self, payload: dict[str, Any]) -> bool:
        return await self.post("/log/telemetry", payload)

    async def log_event(self, payload: dict[str, Any]) -> bool:
        return await self.post("/log/event", payload)
