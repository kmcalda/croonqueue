import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.embeddable import EmbeddableChecker
from app.main import create_app
from app.models import DirectMedia, DirectStreamsResponse, PublicResolveResponse
from app.search import FakeSearchProvider


class FakeEmbeddableChecker:
    def __init__(self, value: bool | None):
        self.value = value
        self.calls: list[str] = []
        self.closed = False

    async def check(self, video_id: str) -> bool | None:
        self.calls.append(video_id)
        return self.value

    async def close(self) -> None:
        self.closed = True


class FakeDirectResolver:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls: list[str] = []

    def resolve(self, video_id: str) -> DirectStreamsResponse:
        self.calls.append(video_id)
        if self.fail:
            raise RuntimeError("direct blocked")
        return DirectStreamsResponse(
            video_id=video_id,
            title="Prefetched",
            duration_ms=120000,
            video=DirectMedia(url="https://media.test/v.mp4", mime_type="video/mp4"),
            audio=DirectMedia(url="https://media.test/a.m4a", mime_type="audio/mp4"),
        )


class FakePublicResolver:
    def __init__(self):
        self.calls: list[str] = []

    async def resolve(
        self,
        video_id: str,
        *,
        max_height: int = 1080,
        allow_muxed: bool = True,
        force: bool = False,
    ) -> PublicResolveResponse:
        self.calls.append(video_id)
        return PublicResolveResponse(
            video_id=video_id,
            title="Public",
            duration_ms=120000,
            video=DirectMedia(url="https://media.test/v.mp4", mime_type="video/mp4"),
            audio=DirectMedia(url="https://media.test/a.m4a", mime_type="audio/mp4"),
            provider="invidious",
            instance="https://inv.test",
            height=max_height,
            muxed=False,
        )

    async def close(self) -> None:
        pass


def _make_app(tmp_path, *, checker, public_resolver=None):
    return create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        public_resolver=public_resolver,
        embeddable_checker=checker,
    )


def _create_and_queue(client: TestClient) -> tuple[dict, dict, list[dict], str]:
    created = client.post("/api/rooms").json()
    code = created["code"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()
    token = joined["token"]
    results = client.get(
        f"/api/rooms/{code}/search?q=test", headers={"X-Guest-Token": token}
    ).json()["results"]
    added = client.post(
        f"/api/rooms/{code}/queue",
        json={"video_id": results[0]["video_id"]},
        headers={"X-Guest-Token": token},
    )
    assert added.status_code == 200
    return created, joined, results, token


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, True),
        (401, False),
        (403, False),
        (404, False),
        (500, None),
        (429, None),
    ],
)
def test_embeddable_checker_classifies_oembed_status(monkeypatch, status, expected):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, request=request, json={} if status == 200 else None)

    checker = EmbeddableChecker()
    checker._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        first = asyncio.run(checker.check("dQw4w9WgXcQ"))
        second = asyncio.run(checker.check("dQw4w9WgXcQ"))
        assert first is expected
        assert second is expected
        assert calls == 1  # cached, including transient unknown short-term cache
    finally:
        asyncio.run(checker.close())


def test_embeddable_endpoint_auth_and_updates_room_snapshot(tmp_path):
    checker = FakeEmbeddableChecker(False)
    app = _make_app(tmp_path, checker=checker)
    with TestClient(app) as client:
        created, _joined, results, _token = _create_and_queue(client)
        code = created["code"]
        video_id = results[0]["video_id"]

        assert (
            client.get(f"/api/rooms/{code}/embeddable/{video_id}").status_code == 401
        )
        assert (
            client.get(
                f"/api/rooms/{code}/embeddable/bad-id",
                headers={"X-TV-Token": created["tv_token"]},
            ).status_code
            == 400
        )
        ok = client.get(
            f"/api/rooms/{code}/embeddable/{video_id}",
            headers={"X-TV-Token": created["tv_token"]},
        )
        assert ok.status_code == 200
        assert ok.json() == {"video_id": video_id, "embeddable": False}
        assert checker.calls == [video_id]

        room = client.get(f"/api/rooms/{code}").json()
        assert room["now_playing"]["embeddable"] is False
    assert checker.closed is True


def test_prefetch_endpoint_auth_and_warms_direct_resolver(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBACK_MODE", "auto")
    monkeypatch.setenv("BROWSER_RESOLVER", "1")
    monkeypatch.setenv("PUBLIC_RELAY", "1")
    checker = FakeEmbeddableChecker(False)
    direct = FakeDirectResolver()
    public = FakePublicResolver()
    app = _make_app(tmp_path, checker=checker, public_resolver=public)
    app.state.resolver = direct
    with TestClient(app) as client:
        created, _joined, results, _token = _create_and_queue(client)
        code = created["code"]
        headers = {"X-TV-Token": created["tv_token"]}
        video_id = results[0]["video_id"]

        assert client.post(f"/api/rooms/{code}/prefetch/{video_id}").status_code == 401
        assert (
            client.post(f"/api/rooms/{code}/prefetch/bad-id", headers=headers).status_code
            == 400
        )
        queued = client.post(f"/api/rooms/{code}/prefetch/{video_id}", headers=headers)
        assert queued.status_code == 202
        assert checker.calls == [video_id]
        assert direct.calls == [video_id]
        assert public.calls == []
        room = client.get(f"/api/rooms/{code}").json()
        assert room["now_playing"]["embeddable"] is False


def test_prefetch_endpoint_skips_resolvers_for_embeddable_and_uses_relay_fallback(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PLAYBACK_MODE", "auto")
    checker = FakeEmbeddableChecker(True)
    direct = FakeDirectResolver()
    public = FakePublicResolver()
    app = _make_app(tmp_path, checker=checker, public_resolver=public)
    app.state.resolver = direct
    with TestClient(app) as client:
        created, _joined, results, _token = _create_and_queue(client)
        code = created["code"]
        headers = {"X-TV-Token": created["tv_token"]}
        video_id = results[0]["video_id"]
        off = client.post(
            f"/api/rooms/{code}/host/command",
            json={"command": "set_ad_free", "ad_free": False},
            headers={"X-Host-Pin": created["host_pin"]},
        )
        assert off.status_code == 200
        assert (
            client.post(f"/api/rooms/{code}/prefetch/{video_id}", headers=headers).status_code
            == 202
        )
        assert direct.calls == []
        assert public.calls == []

    # Non-embeddable + direct failure falls back to warming the public relay.
    monkeypatch.setenv("PLAYBACK_MODE", "auto")
    checker = FakeEmbeddableChecker(False)
    direct = FakeDirectResolver(fail=True)
    public = FakePublicResolver()
    app = _make_app(tmp_path, checker=checker, public_resolver=public)
    app.state.resolver = direct
    with TestClient(app) as client:
        created, _joined, results, _token = _create_and_queue(client)
        code = created["code"]
        headers = {"X-TV-Token": created["tv_token"]}
        video_id = results[0]["video_id"]
        assert (
            client.post(f"/api/rooms/{code}/prefetch/{video_id}", headers=headers).status_code
            == 202
        )
        assert direct.calls == [video_id]
        assert public.calls == [video_id]

    # Default ad-free preference warms resolvers even for embeddable videos.
    monkeypatch.setenv("PLAYBACK_MODE", "auto")
    checker = FakeEmbeddableChecker(True)
    direct = FakeDirectResolver()
    public = FakePublicResolver()
    app = _make_app(tmp_path, checker=checker, public_resolver=public)
    app.state.resolver = direct
    with TestClient(app) as client:
        created, _joined, results, _token = _create_and_queue(client)
        code = created["code"]
        headers = {"X-TV-Token": created["tv_token"]}
        video_id = results[0]["video_id"]
        assert created["room"]["settings"]["ad_free"] is True
        assert (
            client.post(f"/api/rooms/{code}/prefetch/{video_id}", headers=headers).status_code
            == 202
        )
        assert direct.calls == [video_id]
        assert public.calls == []
