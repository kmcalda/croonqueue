import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import Hub, WsClient, create_app
from app.room_service import RoomService
from app.search import FakeSearchProvider


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (tmp_path / "200.html").write_text("<html>SPA</html>", encoding="utf-8")
    (tmp_path / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    (tmp_path / "service-worker.js").write_text(
        "self.addEventListener('fetch', function () {});", encoding="utf-8"
    )
    app_dir = tmp_path / "_app"
    app_dir.mkdir()
    (app_dir / "app.js").write_text("console.log('ok')", encoding="utf-8")
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "test.woff2").write_bytes(b"wOF2test")
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as test_client:
        yield test_client


def create_and_join(client: TestClient):
    created = client.post("/api/rooms")
    assert created.status_code == 200
    body = created.json()
    code = body["code"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"})
    assert joined.status_code == 200
    return body, joined.json()


def test_health_and_room_lifecycle(client: TestClient):
    assert client.get("/health").json() == {"status": "ok"}
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    token = joined["token"]
    assert created["room"]["code"] == code
    assert joined["room"]["code"] == code
    assert joined["room"]["guest_count"] == 1
    assert len(code) == 6
    assert len(pin) == 6

    # Missing guest token is rejected.
    assert client.get(f"/api/rooms/{code}/search?q=test").status_code == 401

    # Search and add a song.
    search = client.get(
        f"/api/rooms/{code}/search?q=test", headers={"X-Guest-Token": token}
    )
    assert search.status_code == 200
    results = search.json()["results"]
    assert len(results) == 15
    assert search.json()["next_cursor"]

    added = client.post(
        f"/api/rooms/{code}/queue",
        json={"video_id": results[0]["video_id"]},
        headers={"X-Guest-Token": token},
    )
    assert added.status_code == 200
    room = added.json()
    assert room["now_playing"]["video_id"] == results[0]["video_id"]
    assert room["phase"] == "INTRO"
    assert room["guest_is_singing"] is True
    assert room["can_skip"] is True

    # Host auth and state.
    assert client.get(f"/api/rooms/{code}/host/state").status_code == 401
    assert (
        client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": "000000"}
        ).status_code
        == 401
    )
    state = client.get(f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin})
    assert state.status_code == 200
    host_body = state.json()
    assert host_body["host_pin"] == pin
    assert host_body["join_url"].endswith(f"/join/{code}")
    assert host_body["room"]["now_playing"]["can_remove"] is True

    host_search = client.get(
        f"/api/rooms/{code}/host/search?q=duet", headers={"X-Host-Pin": pin}
    )
    assert host_search.status_code == 200
    video_id = host_search.json()["results"][0]["video_id"]
    host_add = client.post(
        f"/api/rooms/{code}/host/queue",
        json={"video_id": video_id},
        headers={"X-Host-Pin": pin},
    )
    assert host_add.status_code == 200
    assert host_add.json()["queue"][-1]["added_by"] == "Host"
    assert host_add.json()["queue"][-1]["can_remove"] is True

    lock = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_lock", "locked": True},
        headers={"X-Host-Pin": pin},
    )
    assert lock.status_code == 200
    assert lock.json()["settings"]["joins_locked"] is True
    locked_join = client.post(f"/api/rooms/{code}/join", json={"name": "Bob"})
    assert locked_join.status_code == 403

    assert created["room"]["muted"] is False
    missing_mute = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_muted"},
        headers={"X-Host-Pin": pin},
    )
    assert missing_mute.status_code == 400
    mute = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_muted", "muted": True},
        headers={"X-Host-Pin": pin},
    )
    assert mute.status_code == 200
    assert mute.json()["muted"] is True
    unmute = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_muted", "muted": False},
        headers={"X-Host-Pin": pin},
    )
    assert unmute.status_code == 200
    assert unmute.json()["muted"] is False

    # TV state requires the TV token.
    assert client.get(f"/api/rooms/{code}/tv/state").status_code == 401
    tv_state = client.get(
        f"/api/rooms/{code}/tv/state",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert tv_state.status_code == 200
    assert tv_state.json()["host_pin"] == pin

    # QR endpoint returns SVG.
    qr = client.get(f"/api/rooms/{code}/qr.svg")
    assert qr.status_code == 200
    assert qr.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in qr.text

    # Guest leave and rejoin.
    leave = client.delete(
        f"/api/rooms/{code}/guest", headers={"X-Guest-Token": token}
    )
    assert leave.status_code == 204
    assert (
        client.get(
            f"/api/rooms/{code}/search?q=test", headers={"X-Guest-Token": token}
        ).status_code
        == 401
    )


def test_search_modes(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    token = joined["token"]

    lyrics = client.get(
        f"/api/rooms/{code}/search?q=tattoo&mode=lyrics",
        headers={"X-Guest-Token": token},
    )
    assert lyrics.status_code == 200
    lyrics_body = lyrics.json()
    assert lyrics_body["results"]
    assert all("Lyrics" in item["title"] for item in lyrics_body["results"])
    assert all(item["channel"] == "Fake Lyrics" for item in lyrics_body["results"])
    cursor = lyrics_body["next_cursor"]
    assert cursor

    # Cursor is bound to the mode that created it.
    mismatch = client.get(
        f"/api/rooms/{code}/search?mode=karaoke&cursor={cursor}",
        headers={"X-Guest-Token": token},
    )
    assert mismatch.status_code == 410

    karaoke = client.get(
        f"/api/rooms/{code}/search?q=tattoo&mode=karaoke",
        headers={"X-Guest-Token": token},
    )
    assert karaoke.status_code == 200
    assert all("Karaoke" in item["title"] for item in karaoke.json()["results"])

    mv = client.get(
        f"/api/rooms/{code}/search?q=tattoo&mode=music_video",
        headers={"X-Guest-Token": token},
    )
    assert mv.status_code == 200
    assert all("Official Music Video" in item["title"] for item in mv.json()["results"])

    host_lyrics = client.get(
        f"/api/rooms/{code}/host/search?q=tattoo&mode=lyrics",
        headers={"X-Host-Pin": pin},
    )
    assert host_lyrics.status_code == 200
    assert all("Lyrics" in item["title"] for item in host_lyrics.json()["results"])

    invalid = client.get(
        f"/api/rooms/{code}/search?q=tattoo&mode=invalid",
        headers={"X-Guest-Token": token},
    )
    assert invalid.status_code == 400


def test_close_room_auth(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    tv_token = created["tv_token"]

    assert client.delete(f"/api/rooms/{code}").status_code == 401
    assert (
        client.delete(f"/api/rooms/{code}", headers={"X-TV-Token": "wrong"}).status_code
        == 401
    )
    assert (
        client.delete(f"/api/rooms/{code}", headers={"X-Host-Pin": "wrong"}).status_code
        == 401
    )

    closed = client.delete(f"/api/rooms/{code}", headers={"X-TV-Token": tv_token})
    assert closed.status_code == 204

    assert client.get(f"/api/rooms/{code}").status_code == 404
    assert (
        client.get(
            f"/api/rooms/{code}/search?q=test",
            headers={"X-Guest-Token": joined["token"]},
        ).status_code
        == 404
    )

    # Host PIN can also close a room.
    host_created, host_joined = create_and_join(client)
    host_code = host_created["code"]
    host_pin = host_created["host_pin"]
    assert (
        client.delete(
            f"/api/rooms/{host_code}", headers={"X-Host-Pin": host_pin}
        ).status_code
        == 204
    )
    assert client.get(f"/api/rooms/{host_code}").status_code == 404
    assert (
        client.get(
            f"/api/rooms/{host_code}/search?q=test",
            headers={"X-Guest-Token": host_joined["token"]},
        ).status_code
        == 404
    )


def test_hub_close_room_does_not_wait_for_socket_close_timeouts():
    class SlowCloseWebSocket:
        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

        async def close(self, code: int | None = None, reason: str | None = None) -> None:
            await asyncio.sleep(0.5)

    service = RoomService(FakeSearchProvider())
    hub = Hub(service)
    room = service.create_room()
    slow = SlowCloseWebSocket()
    hub.add(
        room.code,
        WsClient(websocket=slow, role="tv", token=room.tv_token),  # type: ignore[arg-type]
    )

    async def scenario() -> None:
        service.close_room(room.code)
        start = asyncio.get_running_loop().time()
        hub.close_room(room.code)
        elapsed = asyncio.get_running_loop().time() - start
        assert elapsed < 0.05
        assert room.code not in hub.connections
        await asyncio.sleep(0.02)
        assert slow.sent == [{"type": "room_closed", "reason": "Room ended"}]

    asyncio.run(scenario())


def test_close_room_closes_connected_sockets(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    with (
        client.websocket_connect(
            f"/ws/rooms/{code}?role=tv&token={created['tv_token']}"
        ) as tv,
        client.websocket_connect(f"/ws/rooms/{code}?role=host&token={pin}") as host,
    ):
        closed = client.delete(
            f"/api/rooms/{code}", headers={"X-TV-Token": created["tv_token"]}
        )
        assert closed.status_code == 204
        assert client.get(f"/api/rooms/{code}").status_code == 404
        for ws in (tv, host):
            saw_room_closed = False
            with pytest.raises(WebSocketDisconnect) as exc:
                for _ in range(30):
                    message = ws.receive_json()
                    if message.get("type") == "room_closed":
                        assert message["reason"] == "Room ended"
                        saw_room_closed = True
            assert saw_room_closed
            assert exc.value.code == 4404


def test_tv_pause_endpoint(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    tv_token = created["tv_token"]
    guest_token = joined["token"]

    assert (
        client.post(f"/api/rooms/{code}/tv/pause").status_code == 401
    )
    assert (
        client.post(
            f"/api/rooms/{code}/tv/pause", headers={"X-TV-Token": "wrong"}
        ).status_code
        == 401
    )

    search = client.get(
        f"/api/rooms/{code}/search?q=test", headers={"X-Guest-Token": guest_token}
    )
    video_id = search.json()["results"][0]["video_id"]
    assert (
        client.post(
            f"/api/rooms/{code}/queue",
            json={"video_id": video_id},
            headers={"X-Guest-Token": guest_token},
        ).status_code
        == 200
    )
    # Enter PLAYBACK from INTRO.
    assert (
        client.post(
            f"/api/rooms/{code}/host/command",
            json={"command": "continue"},
            headers={"X-Host-Pin": pin},
        ).status_code
        == 200
    )

    paused = client.post(
        f"/api/rooms/{code}/tv/pause", headers={"X-TV-Token": tv_token}
    )
    assert paused.status_code == 204
    snapshot = client.get(
        f"/api/rooms/{code}", headers={"X-Guest-Token": guest_token}
    ).json()
    assert snapshot["phase"] == "PLAYBACK"
    assert snapshot["playback"] == "PAUSED"

    # Idempotent when already paused.
    again = client.post(
        f"/api/rooms/{code}/tv/pause", headers={"X-TV-Token": tv_token}
    )
    assert again.status_code == 204


def test_host_guest_list_and_kick(client: TestClient):
    created = client.post("/api/rooms").json()
    code = created["code"]
    pin = created["host_pin"]
    alice = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()
    bob = client.post(f"/api/rooms/{code}/join", json={"name": "Bob"}).json()

    state = client.get(f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin})
    assert state.status_code == 200
    guests = state.json()["room"]["guests"]
    assert [(g["name"], g["queued"], g["singing"]) for g in guests] == [
        ("Alice", 0, False),
        ("Bob", 0, False),
    ]
    # Guests must not receive the host-only guest list.
    guest_view = client.get(
        f"/api/rooms/{code}", headers={"X-Guest-Token": alice["token"]}
    ).json()
    assert guest_view["guests"] is None

    # Queue a song for Alice, then kick her: session and song are removed.
    search = client.get(
        f"/api/rooms/{code}/search?q=test",
        headers={"X-Guest-Token": alice["token"]},
    )
    video_id = search.json()["results"][0]["video_id"]
    added = client.post(
        f"/api/rooms/{code}/queue",
        json={"video_id": video_id},
        headers={"X-Guest-Token": alice["token"]},
    )
    assert added.status_code == 200
    alice_id = next(g["id"] for g in guests if g["name"] == "Alice")
    assert (
        client.delete(
            f"/api/rooms/{code}/host/guests/{alice_id}", headers={"X-Host-Pin": "bad"}
        ).status_code
        == 401
    )
    kicked = client.delete(
        f"/api/rooms/{code}/host/guests/{alice_id}", headers={"X-Host-Pin": pin}
    )
    assert kicked.status_code == 200
    room = kicked.json()
    assert room["guest_count"] == 1
    assert [g["name"] for g in room["guests"]] == ["Bob"]
    assert room["queue"] == []
    assert room["now_playing"] is None
    assert room["phase"] == "IDLE"
    assert (
        client.get(
            f"/api/rooms/{code}/search?q=test",
            headers={"X-Guest-Token": alice["token"]},
        ).status_code
        == 401
    )


def test_suggest_endpoints(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    token = joined["token"]

    assert client.get(f"/api/rooms/{code}/suggest?q=tattoo").status_code == 401
    guest = client.get(
        f"/api/rooms/{code}/suggest?q=tattoo", headers={"X-Guest-Token": token}
    )
    assert guest.status_code == 200
    assert guest.json()["suggestions"][0] == "tattoo karaoke"

    short = client.get(
        f"/api/rooms/{code}/suggest?q=t", headers={"X-Guest-Token": token}
    )
    assert short.status_code == 200
    assert short.json()["suggestions"] == []

    assert client.get(f"/api/rooms/{code}/host/suggest?q=tattoo").status_code == 401
    host = client.get(
        f"/api/rooms/{code}/host/suggest?q=tattoo", headers={"X-Host-Pin": pin}
    )
    assert host.status_code == 200
    assert "tattoo karaoke" in host.json()["suggestions"]


def test_unknown_room_and_static_fallback(client: TestClient):
    assert client.get("/api/rooms/ZZZZZZ").status_code == 404
    assert client.post("/api/rooms/ZZZZZZ/join", json={"name": "A"}).status_code == 404
    page = client.get("/join/ABC123")
    assert page.status_code == 200
    assert "SPA" in page.text
    assert page.headers["cache-control"] == "no-cache"
    asset = client.get("/_app/app.js")
    assert asset.status_code == 200
    assert "console.log" in asset.text
    assert asset.headers["cache-control"] == "no-cache"
    font = client.get("/fonts/test.woff2")
    assert font.status_code == 200
    assert font.headers["content-type"] == "font/woff2"
    assert font.headers["cache-control"] == "public, max-age=31536000, immutable"
    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.headers["cache-control"] == "no-cache"
    worker = client.get("/service-worker.js")
    assert worker.status_code == 200
    assert "javascript" in worker.headers["content-type"]
    assert worker.headers["cache-control"] == "no-cache"
    assert client.get("/_app/missing.js").status_code == 404
    assert client.get("/api/not-a-route").status_code == 404


def test_websocket_snapshots_and_auth(client: TestClient):
    created, joined = create_and_join(client)
    code = created["code"]
    pin = created["host_pin"]
    token = joined["token"]

    with client.websocket_connect(
        f"/ws/rooms/{code}?role=guest&token=bad-token"
    ) as ws:
        message = ws.receive_json()
        assert message["type"] == "error"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401

    with client.websocket_connect(
        f"/ws/rooms/{code}?role=guest&token={token}"
    ) as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot"
        assert first["room"]["guest_count"] == 1

        response = client.post(
            f"/api/rooms/{code}/host/command",
            json={"command": "set_lock", "locked": True},
            headers={"X-Host-Pin": pin},
        )
        assert response.status_code == 200

        found = False
        for _ in range(5):
            message = ws.receive_json()
            if message.get("type") == "snapshot" and message["room"]["settings"]["joins_locked"]:
                found = True
                break
        assert found

    # Host socket authenticates with the PIN.
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=host&token={pin}"
    ) as ws:
        message = ws.receive_json()
        assert message["type"] == "snapshot"
        assert message["room"]["code"] == code


def _next_activity(ws, limit: int = 30) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == "activity":
            return message["activity"]
    raise AssertionError("No activity message received")


def _read_until_snapshot(ws, predicate, limit: int = 30):
    seen: list[dict] = []
    for _ in range(limit):
        message = ws.receive_json()
        seen.append(message)
        if message.get("type") == "snapshot" and predicate(message["room"]):
            return seen
    raise AssertionError("Expected snapshot not received")


def test_websocket_activity_notifications(client: TestClient):
    created = client.post("/api/rooms").json()
    code = created["code"]
    pin = created["host_pin"]
    tv_token = created["tv_token"]
    alice = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()
    alice_token = alice["token"]

    with (
        client.websocket_connect(f"/ws/rooms/{code}?role=tv&token={tv_token}") as tv,
        client.websocket_connect(f"/ws/rooms/{code}?role=host&token={pin}") as host,
        client.websocket_connect(
            f"/ws/rooms/{code}?role=guest&token={alice_token}"
        ) as guest,
    ):
        # Guest joins -> TV and host are notified; other guests are not.
        bob = client.post(f"/api/rooms/{code}/join", json={"name": "Bob"})
        assert bob.status_code == 200

        tv_join = _next_activity(tv)
        host_join = _next_activity(host)
        for event in (tv_join, host_join):
            assert event["id"]
            assert event["kind"] == "guest_joined"
            assert event["actor"] == "Bob"
            assert event["message"] == "Bob joined the room"

        guest_seen = _read_until_snapshot(guest, lambda r: r["guest_count"] == 2)
        assert all(message.get("type") != "activity" for message in guest_seen)

        # Guest adds a song -> TV and host are notified; guest socket is not.
        search = client.get(
            f"/api/rooms/{code}/search?q=test",
            headers={"X-Guest-Token": alice_token},
        )
        assert search.status_code == 200
        result = search.json()["results"][0]
        added = client.post(
            f"/api/rooms/{code}/queue",
            json={"video_id": result["video_id"]},
            headers={"X-Guest-Token": alice_token},
        )
        assert added.status_code == 200

        tv_add = _next_activity(tv)
        host_add = _next_activity(host)
        for event in (tv_add, host_add):
            assert event["kind"] == "song_added"
            assert event["actor"] == "Alice"
            assert event["title"] == result["title"]
            assert result["title"] in event["message"]

        guest_seen = _read_until_snapshot(
            guest,
            lambda r: (r.get("now_playing") or {}).get("video_id") == result["video_id"]
            or any(item["video_id"] == result["video_id"] for item in r["queue"]),
        )
        assert all(message.get("type") != "activity" for message in guest_seen)

        # Rejected duplicate add emits no activity.
        duplicate = client.post(
            f"/api/rooms/{code}/queue",
            json={"video_id": result["video_id"]},
            headers={"X-Guest-Token": alice_token},
        )
        assert duplicate.status_code == 409
        client.post(
            f"/api/rooms/{code}/host/command",
            json={"command": "set_lock", "locked": True},
            headers={"X-Host-Pin": pin},
        )
        seen = _read_until_snapshot(tv, lambda r: r["settings"]["joins_locked"])
        assert all(message.get("type") != "activity" for message in seen)

        # Host adds a song -> TV is notified; host panel does not get its own event.
        host_added = client.post(
            f"/api/rooms/{code}/host/queue",
            json={"video_id": result["video_id"]},
            headers={"X-Host-Pin": pin},
        )
        assert host_added.status_code == 200
        tv_host_add = _next_activity(tv)
        assert tv_host_add["kind"] == "song_added"
        assert tv_host_add["actor"] == "Host"
        assert tv_host_add["title"] == result["title"]
        assert tv_host_add["message"] == f"Host added “{result['title']}”"

        client.post(
            f"/api/rooms/{code}/host/command",
            json={"command": "set_lock", "locked": False},
            headers={"X-Host-Pin": pin},
        )
        host_seen = _read_until_snapshot(host, lambda r: not r["settings"]["joins_locked"])
        assert all(message.get("type") != "activity" for message in host_seen)

def test_strict_join_approval_deny_and_auto_admit(client: TestClient):
    created = client.post("/api/rooms").json()
    code = created["code"]
    pin = created["host_pin"]

    enabled = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_strict_join", "strict_join": True},
        headers={"X-Host-Pin": pin},
    )
    assert enabled.status_code == 200
    assert enabled.json()["settings"]["strict_join"] is True

    pending = client.post(f"/api/rooms/{code}/join", json={"name": "Bob"})
    assert pending.status_code == 200
    pending_body = pending.json()
    assert pending_body["status"] == "pending"
    assert "token" not in pending_body
    request_id = pending_body["request_id"]

    host_state = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
    ).json()
    assert host_state["room"]["guest_count"] == 0
    assert host_state["room"]["join_requests"] == [{"id": request_id, "name": "Bob"}]

    poll = client.get(f"/api/rooms/{code}/join-requests/{request_id}").json()
    assert poll["status"] == "pending"

    assert (
        client.post(f"/api/rooms/{code}/join-requests/{request_id}/approve").status_code
        == 401
    )
    approved = client.post(
        f"/api/rooms/{code}/join-requests/{request_id}/approve",
        headers={"X-Host-Pin": pin},
    )
    assert approved.status_code == 200
    assert approved.json()["guest_count"] == 1
    assert approved.json()["join_requests"] == []

    poll = client.get(f"/api/rooms/{code}/join-requests/{request_id}").json()
    assert poll["status"] == "approved"
    bob_token = poll["token"]
    assert bob_token
    room = client.get(
        f"/api/rooms/{code}", headers={"X-Guest-Token": bob_token}
    ).json()
    assert room["guest_name"] == "Bob"

    # Turning strict join off auto-admits still-pending requests.
    carol = client.post(f"/api/rooms/{code}/join", json={"name": "Carol"}).json()
    assert carol["status"] == "pending"
    disabled = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_strict_join", "strict_join": False},
        headers={"X-Host-Pin": pin},
    )
    assert disabled.status_code == 200
    assert disabled.json()["guest_count"] == 2
    carol_status = client.get(
        f"/api/rooms/{code}/join-requests/{carol['request_id']}"
    ).json()
    assert carol_status["status"] == "approved"
    assert carol_status["token"]

    # Deny flow.
    client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_strict_join", "strict_join": True},
        headers={"X-Host-Pin": pin},
    )
    dave = client.post(f"/api/rooms/{code}/join", json={"name": "Dave"}).json()
    denied = client.post(
        f"/api/rooms/{code}/join-requests/{dave['request_id']}/deny",
        headers={"X-Host-Pin": pin},
    )
    assert denied.status_code == 200
    assert denied.json()["join_requests"] == []
    dave_status = client.get(
        f"/api/rooms/{code}/join-requests/{dave['request_id']}"
    ).json()
    assert dave_status["status"] == "denied"
