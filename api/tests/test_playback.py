import os

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import DirectMedia, DirectStreamsResponse
from app.playback import (
    PlaybackResolveError,
    PlaybackResolver,
    select_direct_streams,
)
from app.search import FakeSearchProvider


def test_select_direct_streams_prefers_browser_friendly_formats():
    info = {
        "title": "Karaoke Test",
        "duration": 185.5,
        "formats": [
            {
                "format_id": "137",
                "url": "https://example.test/video-1080.mp4",
                "ext": "mp4",
                "vcodec": "avc1.640028",
                "acodec": "none",
                "height": 1080,
                "tbr": 4000,
            },
            {
                "format_id": "136",
                "url": "https://example.test/video-720.mp4",
                "ext": "mp4",
                "vcodec": "avc1.4D401F",
                "acodec": "none",
                "height": 720,
                "tbr": 2000,
                "protocol": "https",
            },
            {
                "format_id": "232",
                "url": "https://manifest.example.test/hls_playlist/index.m3u8",
                "ext": "mp4",
                "vcodec": "avc1.4D401F",
                "acodec": "none",
                "height": 720,
                "tbr": 4000,
                "protocol": "m3u8_native",
            },
            {
                "format_id": "247",
                "url": "https://example.test/video-720.webm",
                "ext": "webm",
                "vcodec": "vp9",
                "acodec": "none",
                "height": 720,
                "tbr": 2500,
            },
            {
                "format_id": "251",
                "url": "https://example.test/audio.webm",
                "ext": "webm",
                "acodec": "opus",
                "vcodec": "none",
                "abr": 160,
            },
            {
                "format_id": "140",
                "url": "https://example.test/audio.m4a",
                "ext": "m4a",
                "acodec": "mp4a.40.2",
                "vcodec": "none",
                "abr": 128,
            },
            {
                "format_id": "18",
                "url": "https://example.test/combined.mp4",
                "ext": "mp4",
                "vcodec": "avc1",
                "acodec": "mp4a.40.2",
                "height": 360,
            },
        ],
    }
    result = select_direct_streams("aaaaaaaaaaa", info)
    assert result.video_id == "aaaaaaaaaaa"
    assert result.title == "Karaoke Test"
    assert result.duration_ms == 185500
    assert result.video.url == "https://example.test/video-1080.mp4"
    assert result.audio.url == "https://example.test/audio.m4a"
    assert result.video.mime_type == "video/mp4"
    assert result.audio.mime_type == "audio/m4a"


def test_select_direct_streams_requires_both_tracks():
    with pytest.raises(PlaybackResolveError):
        select_direct_streams("aaaaaaaaaaa", {"formats": []})


class FakeResolver:
    def __init__(self, fail: bool = False):
        self.fail = fail

    def resolve(self, video_id: str) -> DirectStreamsResponse:
        if self.fail:
            raise PlaybackResolveError("blocked")
        return DirectStreamsResponse(
            video_id=video_id,
            title="Resolved",
            duration_ms=123000,
            video=DirectMedia(url="https://example.test/v.mp4", mime_type="video/mp4"),
            audio=DirectMedia(url="https://example.test/a.m4a", mime_type="audio/mp4"),
        )


@pytest.fixture()
def client(tmp_path):
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as test_client:
        yield test_client, app


def create_room(client: TestClient):
    response = client.post("/api/rooms")
    assert response.status_code == 200
    return response.json()


def test_resolve_endpoint_auth_success_and_failure(client, monkeypatch):
    test_client, app = client
    monkeypatch.setenv("PLAYBACK_MODE", "auto")
    created = create_room(test_client)
    code = created["code"]
    video_id = "dQw4w9WgXcQ"

    assert test_client.get(f"/api/rooms/{code}/resolve/{video_id}").status_code == 401
    assert (
        test_client.get(
            f"/api/rooms/{code}/resolve/bad-id",
            headers={"X-TV-Token": created["tv_token"]},
        ).status_code
        == 400
    )

    app.state.resolver = FakeResolver()
    ok = test_client.get(
        f"/api/rooms/{code}/resolve/{video_id}",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["video_id"] == video_id
    assert body["video"]["url"] == "https://example.test/v.mp4"
    assert body["audio"]["url"] == "https://example.test/a.m4a"

    app.state.resolver = FakeResolver(fail=True)
    failed = test_client.get(
        f"/api/rooms/{code}/resolve/{video_id}",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert failed.status_code == 502
    assert failed.json()["error"] == "Direct playback unavailable"


def test_iframe_mode_disables_direct_playback(client, monkeypatch):
    test_client, _app = client
    monkeypatch.setenv("PLAYBACK_MODE", "iframe")
    monkeypatch.setenv("BROWSER_RESOLVER", "1")
    created = create_room(test_client)
    code = created["code"]
    state = test_client.get(
        f"/api/rooms/{code}/tv/state",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert state.status_code == 200
    assert state.json()["direct_playback"] is False
    assert state.json()["browser_resolver"] is True
    blocked = test_client.get(
        f"/api/rooms/{code}/resolve/dQw4w9WgXcQ",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert blocked.status_code == 503
    monkeypatch.setenv("BROWSER_RESOLVER", "0")
    state_disabled = test_client.get(
        f"/api/rooms/{code}/tv/state",
        headers={"X-TV-Token": created["tv_token"]},
    )
    assert state_disabled.json()["browser_resolver"] is False


@pytest.mark.skipif(
    os.environ.get("CROONQUEUE_LIVE_TEST") != "1",
    reason="Set CROONQUEUE_LIVE_TEST=1 to run live yt-dlp extraction",
)
def test_live_direct_resolve_smoke():
    result = PlaybackResolver().resolve("9Lxm0iSnKNc")
    assert result.video.url.startswith("https://")
    assert result.audio.url.startswith("https://")
    assert result.duration_ms > 0
