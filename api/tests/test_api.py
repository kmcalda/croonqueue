import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from app.search import FakeSearchProvider


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (tmp_path / "200.html").write_text("<html>SPA</html>", encoding="utf-8")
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
