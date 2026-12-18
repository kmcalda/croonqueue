import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.main import Hub, WsClient, create_app
from app.room_idle import (
    DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS,
    IdleRoomSweeper,
    idle_room_timeout_seconds,
)
from app.room_service import Room, RoomService
from app.search import FakeSearchProvider


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_sweeper(timeout_seconds: float = 7200.0):
    clock = FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock)
    hub = Hub(service)
    sweeper = IdleRoomSweeper(
        service,
        hub,
        timeout_seconds=timeout_seconds,
        clock=clock,
    )
    hub.set_connection_listener(sweeper.on_connections_changed)
    return service, hub, sweeper, clock


def ws_client(role: str = "tv") -> WsClient:
    return WsClient(websocket=object(), role=role, token=None)  # type: ignore[arg-type]


def test_unused_room_expires_after_timeout():
    service, _hub, sweeper, clock = make_sweeper()
    room = service.create_room()

    assert sweeper.sweep() == []
    clock.advance(7199)
    assert sweeper.sweep() == []
    assert room.code in service.rooms

    clock.advance(1)
    assert sweeper.sweep() == [room.code]
    assert room.code not in service.rooms


def test_connected_client_keeps_room_alive_and_disconnect_starts_timer():
    service, hub, sweeper, clock = make_sweeper()
    room = service.create_room()
    client = ws_client("tv")
    hub.add(room.code, client)

    clock.advance(100_000)
    assert sweeper.sweep() == []
    assert room.code in service.rooms

    hub.remove(room.code, client)
    clock.advance(7199)
    assert sweeper.sweep() == []
    assert room.code in service.rooms

    clock.advance(1)
    assert sweeper.sweep() == [room.code]
    assert room.code not in service.rooms


def test_timer_starts_after_last_client_disconnects():
    service, hub, sweeper, clock = make_sweeper()
    room = service.create_room()
    first = ws_client("host")
    second = ws_client("guest")
    hub.add(room.code, first)
    hub.add(room.code, second)

    clock.advance(10_000)
    hub.remove(room.code, first)
    assert room.code in hub.connections
    clock.advance(5_000)
    hub.remove(room.code, second)
    assert room.code not in hub.connections

    clock.advance(7199)
    assert sweeper.sweep() == []
    assert room.code in service.rooms
    clock.advance(1)
    assert sweeper.sweep() == [room.code]
    assert room.code not in service.rooms


def test_reconnect_before_expiry_resets_timer():
    service, hub, sweeper, clock = make_sweeper()
    room = service.create_room()
    sweeper.sweep()
    clock.advance(6000)

    client = ws_client("guest")
    hub.add(room.code, client)
    clock.advance(10_000)
    assert sweeper.sweep() == []
    assert room.code in service.rooms

    hub.remove(room.code, client)
    clock.advance(7199)
    assert sweeper.sweep() == []
    assert room.code in service.rooms

    clock.advance(1)
    assert sweeper.sweep() == [room.code]
    assert room.code not in service.rooms


def test_only_idle_rooms_are_removed():
    service, hub, sweeper, clock = make_sweeper()
    idle_room = service.create_room()
    active_room = service.create_room()
    hub.add(active_room.code, ws_client("host"))

    assert sweeper.sweep() == []
    clock.advance(7200)
    assert sweeper.sweep() == [idle_room.code]
    assert idle_room.code not in service.rooms
    assert active_room.code in service.rooms


def test_reused_room_code_gets_a_fresh_timer():
    service, _hub, sweeper, clock = make_sweeper()
    room = service.create_room()
    sweeper.sweep()
    clock.advance(7199)

    service.close_room(room.code)
    replacement = Room(code=room.code, host_pin="123456", tv_token="new-tv-token")
    service.rooms[room.code] = replacement
    clock.advance(1)

    assert sweeper.sweep() == []
    assert service.rooms[room.code] is replacement


def test_zero_timeout_disables_expiry():
    service, hub, sweeper, clock = make_sweeper(timeout_seconds=0)
    room = service.create_room()
    client = ws_client("tv")
    hub.add(room.code, client)
    hub.remove(room.code, client)

    sweeper.sweep()
    clock.advance(1_000_000)
    assert sweeper.sweep() == []
    assert room.code in service.rooms


def test_idle_timeout_env_parsing(monkeypatch):
    monkeypatch.delenv("ROOM_IDLE_TIMEOUT_SECONDS", raising=False)
    assert idle_room_timeout_seconds() == DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS

    monkeypatch.setenv("ROOM_IDLE_TIMEOUT_SECONDS", "90")
    assert idle_room_timeout_seconds() == 90.0

    monkeypatch.setenv("ROOM_IDLE_TIMEOUT_SECONDS", "0")
    assert idle_room_timeout_seconds() == 0.0

    monkeypatch.setenv("ROOM_IDLE_TIMEOUT_SECONDS", "not-a-number")
    assert idle_room_timeout_seconds() == DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS

    monkeypatch.setenv("ROOM_IDLE_TIMEOUT_SECONDS", "-5")
    assert idle_room_timeout_seconds() == DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS

    monkeypatch.setenv("ROOM_IDLE_TIMEOUT_SECONDS", "nan")
    assert idle_room_timeout_seconds() == DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS


def test_app_sweeper_expires_room_over_http(tmp_path):
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as client:
        created = client.post("/api/rooms")
        assert created.status_code == 200
        code = created.json()["code"]
        sweeper = app.state.idle_sweeper

        assert client.get(f"/api/rooms/{code}").status_code == 200
        sweeper.sweep()
        sweeper.sweep(now=time.monotonic() + DEFAULT_ROOM_IDLE_TIMEOUT_SECONDS + 1)
        assert client.get(f"/api/rooms/{code}").status_code == 404


def test_close_room_purges_room_search_cursors():
    service = RoomService(FakeSearchProvider(), clock=FakeClock())
    room = service.create_room()
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    guest_page = asyncio.run(service.guest_search(room, guest, "test", None))
    host_page = asyncio.run(service.host_search(room, "test", None))

    assert guest_page.next_cursor in service.search_cursors
    assert host_page.next_cursor in service.search_cursors

    service.close_room(room.code)
    assert guest_page.next_cursor not in service.search_cursors
    assert host_page.next_cursor not in service.search_cursors
