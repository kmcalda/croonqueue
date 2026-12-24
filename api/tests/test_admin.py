from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.admin import AdminAuth
from app.main import _host_invite_url, create_app
from app.search import FakeSearchProvider


@pytest.fixture()
def admin_client(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (tmp_path / "200.html").write_text("<html>SPA</html>", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("SUPER_ADMIN_GITHUB_LOGIN", "kmcalda")
    monkeypatch.setenv("SUPER_ADMIN_GITHUB_ID", "12345")
    monkeypatch.setenv("SUPER_ADMIN_SESSION_SECRET", "test-session-secret-" * 4)
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as client:
        yield client


def _start_login(client: TestClient) -> str:
    start = client.get("/api/admin/auth/github/start", follow_redirects=False)
    assert start.status_code == 302
    location = start.headers["location"]
    assert location.startswith("https://github.com/login/oauth/authorize?")
    query = parse_qs(urlparse(location).query)
    assert query["client_id"] == ["client-id"]
    assert query["redirect_uri"] == ["http://testserver/api/admin/auth/github/callback"]
    return query["state"][0]


def _login_as_kmcalda(client: TestClient, monkeypatch) -> None:
    async def fake_fetch_user(self, code, redirect_uri):
        assert code == "oauth-code"
        assert redirect_uri.endswith("/api/admin/auth/github/callback")
        return {"login": "kmcalda", "id": 12345}

    monkeypatch.setattr(AdminAuth, "fetch_github_user", fake_fetch_user)
    state = _start_login(client)
    callback = client.get(
        f"/api/admin/auth/github/callback?code=oauth-code&state={state}",
        follow_redirects=False,
    )
    assert callback.status_code == 302
    assert callback.headers["location"] == "/admin"


def test_admin_github_oauth_gate(admin_client: TestClient, monkeypatch):
    client = admin_client
    me = client.get("/api/admin/me").json()
    assert me == {
        "enabled": True,
        "authenticated": False,
        "login": None,
        "github_id": None,
    }
    assert client.get("/api/admin/overview").status_code == 401
    assert client.get("/api/admin/rooms/ABC123").status_code == 401
    assert (
        client.post(
            "/api/admin/rooms/ABC123/host-login", json={"enabled": False}
        ).status_code
        == 401
    )

    state = _start_login(client)
    bad_state = client.get(
        "/api/admin/auth/github/callback?code=oauth-code&state=wrong",
        follow_redirects=False,
    )
    assert bad_state.status_code == 400

    async def fake_other_user(self, code, redirect_uri):
        return {"login": "someone-else", "id": 999}

    monkeypatch.setattr(AdminAuth, "fetch_github_user", fake_other_user)
    state = _start_login(client)
    forbidden = client.get(
        f"/api/admin/auth/github/callback?code=oauth-code&state={state}",
        follow_redirects=False,
    )
    assert forbidden.status_code == 302
    assert forbidden.headers["location"] == "/admin?error=forbidden"
    assert client.get("/api/admin/overview").status_code == 401

    _login_as_kmcalda(client, monkeypatch)
    me = client.get("/api/admin/me").json()
    assert me == {
        "enabled": True,
        "authenticated": True,
        "login": "kmcalda",
        "github_id": "12345",
    }
    overview = client.get("/api/admin/overview")
    assert overview.status_code == 200
    assert overview.json()["admin"] == {"login": "kmcalda", "github_id": "12345"}

    client.cookies.set("croonqueue_admin", "tampered.session")
    assert client.get("/api/admin/overview").status_code == 401


def test_admin_overview_room_detail_and_actions(admin_client: TestClient, monkeypatch):
    client = admin_client
    _login_as_kmcalda(client, monkeypatch)

    created = client.post("/api/rooms").json()
    code = created["code"]
    pin = created["host_pin"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()

    overview = client.get("/api/admin/overview").json()
    assert overview["totals"]["rooms"] == 1
    assert overview["totals"]["guests"] == 1
    summary = overview["rooms"][0]
    assert summary["code"] == code
    assert summary["guest_count"] == 1
    assert summary["queue_count"] == 0
    assert summary["phase"] == "IDLE"

    detail = client.get(f"/api/admin/rooms/{code}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["host_pin"] == pin
    assert detail_body["join_url"].endswith(f"/join/{code}")
    assert detail_body["host_url"].endswith(f"/host/{code}#pin={pin}")
    assert [
        provider["id"] for provider in detail_body["ai_dj_capabilities"]["providers"]
    ] == ["device", "gemini", "cloudflare", "edge", "fish"]
    assert detail_body["ai_dj_capabilities"]["genders"] == ["female", "male"]
    assert detail_body["ai_dj_capabilities"]["languages"] == ["taglish", "english"]
    assert joined["room"]["guest_name"] == "Alice"
    assert len(detail_body["guests"]) == 1
    guest = detail_body["guests"][0]
    assert guest["id"]
    assert guest["name"] == "Alice"
    assert guest["queued"] == 0
    assert guest["singing"] is False
    assert guest["connected"] is False

    muted = client.post(
        f"/api/admin/rooms/{code}/command",
        json={"command": "set_muted", "muted": True},
    )
    assert muted.status_code == 200
    assert muted.json()["room"]["muted"] is True

    guest_id = guest["id"]
    kicked = client.delete(f"/api/admin/rooms/{code}/guests/{guest_id}")
    assert kicked.status_code == 200
    assert kicked.json()["guests"] == []

    ended = client.delete(f"/api/admin/rooms/{code}")
    assert ended.status_code == 204
    assert client.get(f"/api/admin/rooms/{code}").status_code == 404
    assert client.get("/api/admin/overview").json()["totals"]["rooms"] == 0


def test_admin_host_invite_url(monkeypatch):
    class FakeURL:
        scheme = "http"
        netloc = "internal:8000"

    class FakeRequest:
        headers = {
            "x-forwarded-proto": "https",
            "x-forwarded-host": "party.example",
        }
        url = FakeURL()

    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert (
        _host_invite_url(FakeRequest(), "ABC123", "012345")
        == "https://party.example/host/ABC123#pin=012345"
    )

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://karaoke.example/")
    assert (
        _host_invite_url(FakeRequest(), "ABC123", "012345")
        == "https://karaoke.example/host/ABC123#pin=012345"
    )


def test_admin_host_invite_qr(admin_client: TestClient, monkeypatch):
    client = admin_client
    created = client.post("/api/rooms").json()
    code = created["code"]

    assert client.get(f"/api/admin/rooms/{code}/host-qr.svg").status_code == 401
    _login_as_kmcalda(client, monkeypatch)
    qr = client.get(f"/api/admin/rooms/{code}/host-qr.svg")
    assert qr.status_code == 200
    assert qr.headers["content-type"].startswith("image/svg+xml")
    assert qr.headers["cache-control"] == "no-store"
    assert b"<svg" in qr.content

    kicked = client.delete(f"/api/admin/rooms/{code}/host")
    assert kicked.status_code == 200
    assert kicked.json()["host_pin"] != created["host_pin"]
    rotated_detail = client.get(f"/api/admin/rooms/{code}").json()
    assert rotated_detail["host_url"].endswith(f"/host/{code}#pin={rotated_detail['host_pin']}")
    rotated = client.get(f"/api/admin/rooms/{code}/host-qr.svg")
    assert rotated.status_code == 200
    assert rotated.content != qr.content

    assert client.get("/api/admin/rooms/NOPE00/host-qr.svg").status_code == 404


def test_single_host_connection_and_admin_kick_host(admin_client: TestClient, monkeypatch):
    client = admin_client
    _login_as_kmcalda(client, monkeypatch)
    created = client.post("/api/rooms").json()
    code = created["code"]
    old_pin = created["host_pin"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()

    with client.websocket_connect(
        f"/ws/rooms/{code}?role=host&token={old_pin}"
    ) as host_ws:
        first = host_ws.receive_json()
        assert first["type"] == "snapshot"
        assert first["room"]["host_connected"] is True
        assert first["room"]["host_pin"] == old_pin

        with client.websocket_connect(
            f"/ws/rooms/{code}?role=host&token={old_pin}"
        ) as second_host:
            error_message = second_host.receive_json()
            assert error_message == {
                "type": "error",
                "error": "Host panel is already active on another device",
            }
            with pytest.raises(WebSocketDisconnect) as exc:
                second_host.receive_json()
            assert exc.value.code == 4409

        overview = client.get("/api/admin/overview").json()
        assert overview["rooms"][0]["host_connections"] == 1
        assert overview["rooms"][0]["host_connected"] is True

        kicked = client.delete(f"/api/admin/rooms/{code}/host")
        assert kicked.status_code == 200
        kicked_body = kicked.json()
        new_pin = kicked_body["host_pin"]
        assert new_pin != old_pin
        assert kicked_body["connections"]["host"] == 0
        assert kicked_body["host_connected"] is False
        assert kicked_body["room"]["host_pin"] == new_pin

        saw_error = False
        with pytest.raises(WebSocketDisconnect) as exc:
            for _ in range(5):
                message = host_ws.receive_json()
                if message.get("type") == "error":
                    assert "revoked" in str(message.get("error", "")).lower()
                    saw_error = True
        assert saw_error
        assert exc.value.code == 4401

    assert (
        client.get(f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": old_pin}).status_code
        == 401
    )
    new_state = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": new_pin}
    )
    assert new_state.status_code == 200
    assert new_state.json()["host_pin"] == new_pin

    tv_state = client.get(
        f"/api/rooms/{code}/tv/state",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert tv_state.status_code == 200
    assert tv_state.json()["host_pin"] == new_pin
    assert tv_state.json()["room"]["host_pin"] == new_pin
    assert tv_state.json()["host_connected"] is False

    guest_snapshot = client.get(
        f"/api/rooms/{code}", headers={"X-Guest-Token": joined["token"]}
    ).json()
    assert guest_snapshot["host_pin"] is None


def test_admin_disabled_without_oauth_config(tmp_path, monkeypatch):
    for key in (
        "GITHUB_OAUTH_CLIENT_ID",
        "GITHUB_OAUTH_CLIENT_SECRET",
        "SUPER_ADMIN_SESSION_SECRET",
    ):
        monkeypatch.delenv(key, raising=False)
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as client:
        me = client.get("/api/admin/me").json()
        assert me["enabled"] is False
        assert me["authenticated"] is False
        assert (
            client.get("/api/admin/auth/github/start", follow_redirects=False).status_code
            == 503
        )
        assert client.get("/api/admin/overview").status_code == 503

def test_admin_block_host_login_disconnects_and_restores(
    admin_client: TestClient, monkeypatch
):
    client = admin_client
    _login_as_kmcalda(client, monkeypatch)
    created = client.post("/api/rooms").json()
    code = created["code"]
    old_pin = created["host_pin"]
    tv_token = created["tv_token"]
    assert created["room"]["host_login_enabled"] is True

    with client.websocket_connect(
        f"/ws/rooms/{code}?role=host&token={old_pin}"
    ) as host_ws:
        first = host_ws.receive_json()
        assert first["type"] == "snapshot"
        assert first["room"]["host_login_enabled"] is True
        assert first["room"]["host_pin"] == old_pin

        blocked = client.post(
            f"/api/admin/rooms/{code}/host-login", json={"enabled": False}
        )
        assert blocked.status_code == 200
        body = blocked.json()
        new_pin = body["host_pin"]
        assert new_pin != old_pin
        assert body["room"]["host_login_enabled"] is False
        assert body["room"]["host_pin"] is None
        assert body["host_connected"] is False
        assert body["connections"]["host"] == 0
        assert body["host_url"].endswith(f"/host/{code}#pin={new_pin}")

        saw_error = False
        with pytest.raises(WebSocketDisconnect) as exc:
            for _ in range(5):
                message = host_ws.receive_json()
                if message.get("type") == "error":
                    assert "disabled" in str(message.get("error", "")).lower()
                    saw_error = True
        assert saw_error
        assert exc.value.code == 4403

    summary = client.get("/api/admin/overview").json()["rooms"][0]
    assert summary["host_login_enabled"] is False
    for candidate in (old_pin, new_pin):
        state = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": candidate}
        )
        assert state.status_code == 403
        assert "disabled" in state.json()["error"].lower()
    command = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_muted", "muted": True},
        headers={"X-Host-Pin": new_pin},
    )
    assert command.status_code == 403

    tv_muted = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_muted", "muted": False},
        headers={"X-TV-Token": tv_token},
    )
    assert tv_muted.status_code == 200
    assert tv_muted.json()["muted"] is False
    tv_forbidden = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_lock", "locked": True},
        headers={"X-TV-Token": tv_token},
    )
    assert tv_forbidden.status_code == 403
    assert "host access" in tv_forbidden.json()["error"].lower()

    with client.websocket_connect(
        f"/ws/rooms/{code}?role=host&token={new_pin}"
    ) as blocked_ws:
        error_message = blocked_ws.receive_json()
        assert error_message["type"] == "error"
        assert "disabled" in error_message["error"].lower()
        with pytest.raises(WebSocketDisconnect) as exc:
            blocked_ws.receive_json()
        assert exc.value.code == 4403

    assert client.get(f"/api/admin/rooms/{code}/host-qr.svg").status_code == 409

    tv_state = client.get(
        f"/api/rooms/{code}/tv/state", headers={"X-TV-Token": tv_token}
    )
    assert tv_state.status_code == 200
    tv_body = tv_state.json()
    assert tv_body["host_pin"] is None
    assert tv_body["room"]["host_pin"] is None
    assert tv_body["room"]["host_login_enabled"] is False

    admin_muted = client.post(
        f"/api/admin/rooms/{code}/command",
        json={"command": "set_muted", "muted": True},
    )
    assert admin_muted.status_code == 200
    assert admin_muted.json()["room"]["muted"] is True

    enabled = client.post(
        f"/api/admin/rooms/{code}/host-login", json={"enabled": True}
    )
    assert enabled.status_code == 200
    enabled_body = enabled.json()
    assert enabled_body["room"]["host_login_enabled"] is True
    assert enabled_body["room"]["host_pin"] == new_pin
    assert enabled_body["host_pin"] == new_pin

    assert (
        client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": old_pin}
        ).status_code
        == 401
    )
    state = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": new_pin}
    )
    assert state.status_code == 200
    assert state.json()["host_pin"] == new_pin
    assert state.json()["room"]["host_pin"] == new_pin
    assert client.get(f"/api/admin/rooms/{code}/host-qr.svg").status_code == 200
    tv_restored = client.get(
        f"/api/rooms/{code}/tv/state", headers={"X-TV-Token": tv_token}
    ).json()
    assert tv_restored["host_pin"] == new_pin
    assert tv_restored["room"]["host_pin"] == new_pin


def test_admin_join_approval_controls(admin_client: TestClient, monkeypatch):
    client = admin_client
    _login_as_kmcalda(client, monkeypatch)
    created = client.post("/api/rooms").json()
    code = created["code"]
    toggled = client.post(
        f"/api/admin/rooms/{code}/command",
        json={"command": "set_strict_join", "strict_join": True},
    )
    assert toggled.status_code == 200
    assert toggled.json()["room"]["settings"]["strict_join"] is True

    pending = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()
    assert pending["status"] == "pending"
    request_id = pending["request_id"]
    detail = client.get(f"/api/admin/rooms/{code}").json()
    assert detail["room"]["join_requests"] == [{"id": request_id, "name": "Alice"}]

    approved = client.post(
        f"/api/admin/rooms/{code}/join-requests/{request_id}/approve"
    )
    assert approved.status_code == 200
    assert [guest["name"] for guest in approved.json()["guests"]] == ["Alice"]
    assert approved.json()["room"]["join_requests"] == []

    bob = client.post(f"/api/rooms/{code}/join", json={"name": "Bob"}).json()
    denied = client.post(
        f"/api/admin/rooms/{code}/join-requests/{bob['request_id']}/deny"
    )
    assert denied.status_code == 200
    assert denied.json()["room"]["join_requests"] == []
    bob_status = client.get(
        f"/api/rooms/{code}/join-requests/{bob['request_id']}"
    ).json()
    assert bob_status["status"] == "denied"


def test_admin_ai_dj_toggle(admin_client: TestClient, monkeypatch):
    client = admin_client
    _login_as_kmcalda(client, monkeypatch)
    created = client.post("/api/rooms").json()
    code = created["code"]
    detail = client.get(f"/api/admin/rooms/{code}").json()
    assert detail["room"]["settings"]["ai_dj_enabled"] is False
    assert "ai_dj_available" in detail

    enabled = client.post(
        f"/api/admin/rooms/{code}/command",
        json={"command": "set_ai_dj", "ai_dj_enabled": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["room"]["settings"]["ai_dj_enabled"] is True

    disabled = client.post(
        f"/api/admin/rooms/{code}/command",
        json={"command": "set_ai_dj", "ai_dj_enabled": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["room"]["settings"]["ai_dj_enabled"] is False
