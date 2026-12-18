from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Mapping
from typing import Any, Protocol

logger = logging.getLogger("croonqueue.room_idle")

DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS = 7200.0
ROOM_IDLE_TIMEOUT_ENV = "ROOM_IDLE_TIMEOUT_SECONDS"


class _RoomStore(Protocol):
    rooms: dict[str, Any]

    def close_room(self, code: str) -> Any: ...


class _ConnectionHub(Protocol):
    connections: Mapping[str, Any]


def idle_room_timeout_seconds() -> float:
    """Read ROOM_IDLE_TIMEOUT_SECONDS, falling back to two hours."""
    raw = os.environ.get(ROOM_IDLE_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        logger.warning(
            "Invalid %s=%r; using %.0fs",
            ROOM_IDLE_TIMEOUT_ENV,
            raw,
            DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS,
        )
        return DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS
    if not math.isfinite(value) or value < 0:
        logger.warning(
            "Invalid %s=%r; using %.0fs",
            ROOM_IDLE_TIMEOUT_ENV,
            raw,
            DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS,
        )
        return DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS
    return value


class IdleRoomSweeper:
    """Remove rooms that have had no connected WebSocket clients for too long."""

    def __init__(
        self,
        service: _RoomStore,
        hub: _ConnectionHub,
        *,
        timeout_seconds: float,
        clock=time.monotonic,
    ) -> None:
        self.service = service
        self.hub = hub
        self.timeout_seconds = timeout_seconds
        self._clock = clock
        # Track the Room object too so a reused code starts with a fresh timer.
        self._empty_since: dict[str, tuple[object, float]] = {}

    def on_connections_changed(self, code: str, count: int) -> None:
        if self.timeout_seconds <= 0:
            return
        if count <= 0:
            room = self.service.rooms.get(code)
            if room is not None:
                self._empty_since[code] = (room, self._clock())
            else:
                self._empty_since.pop(code, None)
        else:
            self._empty_since.pop(code, None)

    def sweep(self, now: float | None = None) -> list[str]:
        if self.timeout_seconds <= 0:
            return []
        now = self._clock() if now is None else now
        active_codes = set(self.hub.connections)
        rooms = self.service.rooms

        for code, (tracked_room, _since) in list(self._empty_since.items()):
            room = rooms.get(code)
            if room is not tracked_room or code in active_codes:
                self._empty_since.pop(code, None)

        removed: list[str] = []
        for code, room in list(rooms.items()):
            if code in active_codes:
                continue
            tracked = self._empty_since.get(code)
            if tracked is None or tracked[0] is not room:
                empty_since = now
                self._empty_since[code] = (room, empty_since)
            else:
                empty_since = tracked[1]
            if now - empty_since < self.timeout_seconds:
                continue
            self.service.close_room(code)
            self._empty_since.pop(code, None)
            removed.append(code)

        if removed:
            logger.info(
                "Removed %d idle room(s) with no connected clients for %.0fs: %s",
                len(removed),
                self.timeout_seconds,
                ", ".join(sorted(removed)),
            )
        return removed
