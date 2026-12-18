import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import DirectMedia, PublicResolveResponse
from app.public_resolve import (
    PublicResolveError,
    PublicResolver,
    parse_invidious_video,
    parse_piped_video,
)
from app.search import FakeSearchProvider


def invidious_payload(media_prefix: str = "https://media.test") -> dict:
    def fmt(itag: int, kind: str, codec: str, url: str, height: int = 0, bitrate: int = 0):
        if kind == "video":
            return {
                "itag": itag,
                "type": f'video/mp4; codecs="{codec}"',
                "qualityLabel": f"{height}p",
                "height": height,
                "bitrate": bitrate,
                "url": url,
            }
        mime = "audio/webm" if codec == "opus" else "audio/mp4"
        return {
            "itag": itag,
            "type": f'{mime}; codecs="{codec}"',
            "bitrate": bitrate,
            "url": url,
        }

    return {
        "title": "Invidious Song",
        "lengthSeconds": "201",
        "adaptiveFormats": [
            fmt(137, "video", "avc1.640028", f"{media_prefix}/1080.mp4", 1080, 4000),
            fmt(136, "video", "avc1.4D401F", f"{media_prefix}/720.mp4", 720, 2000),
            fmt(135, "video", "avc1.4D4015", f"{media_prefix}/480.mp4", 480, 1000),
            fmt(247, "video", "vp9", f"{media_prefix}/720.webm", 720, 2500),
            fmt(140, "audio", "mp4a.40.2", f"{media_prefix}/audio.m4a", bitrate=130000),
            fmt(251, "audio", "opus", f"{media_prefix}/audio.webm", bitrate=160000),
        ],
    }


def piped_payload(*, with_audio: bool = True) -> dict:
    payload = {
        "title": "Piped Song",
        "duration": 202,
        "videoStreams": [
            {
                "url": "https://video.test/360.mp4",
                "format": "MPEG_4",
                "mimeType": "video/mp4",
                "quality": "360p",
                "videoOnly": False,
                "bitrate": 500,
            },
            {
                "url": "https://video.test/hls.m3u8",
                "format": "HLS",
                "mimeType": "application/x-mpegurl",
                "quality": "720p",
                "videoOnly": False,
            },
            {
                "url": "https://player.odycdn.com/lbry.mp4",
                "format": "MP4",
                "mimeType": "video/mp4",
                "quality": "LBRY",
                "videoOnly": False,
            },
            {
                "videoOnly": True,
                "url": "https://video.test/720-only.mp4",
                "format": "MP4",
                "mimeType": "video/mp4",
                "quality": "720p",
                "videoOnly": True,
                "codec": "avc1",
                "bitrate": 2000,
            },
        ],
        "audioStreams": [
            {
                "url": "https://audio.test/audio.m4a",
                "format": "M4A",
                "mimeType": "audio/mp4",
                "bitrate": 129,
            }
        ]
        if with_audio
        else [],
    }
    return payload


def test_parse_invidious_video_quality_and_cap():
    result = parse_invidious_video(
        invidious_payload(), "aaaaaaaaaaa", "https://inv.test"
    )
    assert result.provider == "invidious"
    assert result.instance == "https://inv.test"
    assert result.height == 1080
    assert result.muxed is False
    assert result.video.url == "https://media.test/1080.mp4"
    assert result.audio.url == "https://media.test/audio.m4a"
    assert result.duration_ms == 201000
    assert result.video.mime_type == "video/mp4"
    assert result.audio.mime_type == "audio/mp4"

    capped = parse_invidious_video(
        invidious_payload(), "aaaaaaaaaaa", "https://inv.test", max_height=480
    )
    assert capped.height == 480
    assert capped.video.url == "https://media.test/480.mp4"


def companion_payload() -> dict:
    payload = invidious_payload()
    for fmt in payload["adaptiveFormats"]:
        fmt["url"] = (
            "https://eu.yt-comp1.test/companion/sabr-segment"
            f"?video_id=aaaaaaaaaaa&itag={fmt['itag']}"
        )
    return payload


def local_proxy_payload(instance: str = "https://inv.test") -> dict:
    payload = invidious_payload()
    for fmt in payload["adaptiveFormats"]:
        fmt["url"] = f"{instance}/videoplayback?itag={fmt['itag']}&local=true"
    return payload


def test_parse_invidious_video_prefers_local_proxy_urls():
    payload = local_proxy_payload()
    payload["adaptiveFormats"][0]["url"] = "https://direct.test/1080.mp4?source=direct"
    payload["adaptiveFormats"][4]["url"] = "https://direct.test/audio.m4a?source=direct"
    result = parse_invidious_video(
        payload,
        "aaaaaaaaaaa",
        "https://inv.test",
        companion_base="https://yt.chocolatemoo53.com",
    )
    assert result.height == 720
    assert result.video.url.startswith("https://inv.test/videoplayback?")
    assert result.audio.url.startswith("https://inv.test/videoplayback?")
    assert "companion" not in result.video.url
    assert "companion" not in result.audio.url


def test_parse_invidious_video_keeps_googlevideo_direct_urls():
    payload = invidious_payload()
    for fmt in payload["adaptiveFormats"]:
        fmt["url"] = (
            f"https://rr1---sn-test.googlevideo.com/videoplayback?itag={fmt['itag']}"
        )
    direct = parse_invidious_video(payload, "aaaaaaaaaaa", "https://inv.test")
    assert direct.video.url.startswith(
        "https://rr1---sn-test.googlevideo.com/videoplayback?"
    )
    wrapped = parse_invidious_video(
        payload,
        "aaaaaaaaaaa",
        "https://inv.test",
        companion_base="https://yt.chocolatemoo53.com",
    )
    assert wrapped.video.url.startswith(
        "https://yt.chocolatemoo53.com/companion/sabr-segment?"
    )
    assert "sabr_url=https%3A%2F%2Frr1---sn-test.googlevideo.com%2Fvideoplayback" in (
        wrapped.video.url
    )


def test_parse_invidious_video_prefers_companion_urls():
    payload = invidious_payload()
    payload["adaptiveFormats"][1]["url"] = (
        "https://eu.yt-comp1.test/companion/sabr-segment?itag=136"
    )
    payload["adaptiveFormats"][4]["url"] = (
        "https://eu.yt-comp1.test/companion/sabr-segment?itag=140"
    )
    result = parse_invidious_video(payload, "aaaaaaaaaaa", "https://inv.test")
    assert result.height == 720
    assert result.video.url.startswith("https://eu.yt-comp1.test/companion/")
    assert result.audio.url.startswith("https://eu.yt-comp1.test/companion/")

    all_companion = parse_invidious_video(
        companion_payload(), "aaaaaaaaaaa", "https://inv.test"
    )
    assert "companion" in all_companion.video.url
    assert "companion" in all_companion.audio.url


def test_parse_invidious_video_builds_companion_urls():
    result = parse_invidious_video(
        invidious_payload(),
        "aaaaaaaaaaa",
        "https://yt.chocolatemoo53.com",
        companion_base="https://yt.chocolatemoo53.com",
    )
    assert result.video.url.startswith(
        "https://yt.chocolatemoo53.com/companion/sabr-segment?"
    )
    assert "itag=137" in result.video.url
    assert "is_audio=0" in result.video.url
    assert "sabr_url=https%3A%2F%2Fmedia.test%2F1080.mp4" in result.video.url
    assert "mime=video%2Fmp4%3B+codecs%3D%22avc1.640028%22" in result.video.url
    assert "itag=140" in result.audio.url
    assert "is_audio=1" in result.audio.url

    # Existing companion URLs are preserved as-is.
    existing = parse_invidious_video(
        companion_payload(),
        "aaaaaaaaaaa",
        "https://yt.chocolatemoo53.com",
        companion_base="https://yt.chocolatemoo53.com",
    )
    assert existing.video.url.startswith("https://eu.yt-comp1.test/companion/")


def test_public_resolver_constructs_companion_urls_from_direct_metadata():
    calls: list[str] = []

    class CompanionResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url:
                if "local=true" in url:
                    raise PublicResolveError("local proxy metadata unavailable")
                return invidious_payload(media_prefix="https://direct.test")
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            return url if "/companion/sabr-segment" in url else None

    resolver = CompanionResolver()
    result = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert result.provider == "invidious"
    assert result.proxied is True
    assert result.height == 1080
    assert result.video.url.startswith(
        "https://yt.chocolatemoo53.com/companion/sabr-segment?"
    )
    assert "sabr_url=https%3A%2F%2Fdirect.test%2F1080.mp4" in result.video.url
    assert any("local=true" in url for url in calls)
    assert any(
        "/api/v1/videos/aaaaaaaaaaa" in url and "local=true" not in url for url in calls
    )


def test_parse_piped_video_adaptive_muxed_and_filters():
    adaptive = parse_piped_video(piped_payload(), "bbbbbbbbbbb", "https://piped.test")
    assert adaptive.provider == "piped"
    assert adaptive.height == 720
    assert adaptive.muxed is False
    assert adaptive.video.url == "https://video.test/720-only.mp4"
    assert adaptive.audio.url == "https://audio.test/audio.m4a"
    assert adaptive.duration_ms == 202000

    muxed = parse_piped_video(
        piped_payload(with_audio=False), "bbbbbbbbbbb", "https://piped.test"
    )
    assert muxed.muxed is True
    assert muxed.height == 360
    assert muxed.video.url == "https://video.test/360.mp4"
    assert muxed.audio.url == "https://video.test/360.mp4"

    with pytest.raises(PublicResolveError):
        parse_piped_video({"error": "SignInConfirmNotBotException"}, "id", "inst")


def test_public_resolver_quality_race_and_force_cache(monkeypatch):
    calls: list[str] = []

    class FakeResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url:
                await asyncio.sleep(0.02)
                return invidious_payload()
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            return url

    def invidious_calls() -> int:
        return sum("/api/v1/videos/" in url for url in calls)

    resolver = FakeResolver()
    first = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert first.provider == "invidious"
    assert first.height == 1080
    first_invidious = invidious_calls()
    assert first_invidious >= 1
    assert any("/streams/" in url for url in calls)

    second = asyncio.run(resolver.resolve("aaaaaaaaaaa", max_height=480))
    assert second.height == 480
    assert invidious_calls() == first_invidious  # raw metadata served from cache

    forced = asyncio.run(resolver.resolve("aaaaaaaaaaa", force=True))
    assert forced.provider == "invidious"
    assert invidious_calls() > first_invidious


def test_public_resolver_falls_back_to_direct_googlevideo_when_proxy_unreachable():
    calls: list[str] = []

    class DirectResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url:
                if "local=true" in url:
                    return invidious_payload(media_prefix="https://dead-proxy.test")
                return invidious_payload(
                    media_prefix="https://rr1---sn-test.googlevideo.com"
                )
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            return url if "googlevideo.com" in url else None

    resolver = DirectResolver()
    result = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert result.provider == "invidious"
    assert result.proxied is False
    assert result.height == 1080
    assert result.video.url.startswith("https://rr1---sn-test.googlevideo.com/")
    assert result.audio.url.startswith("https://rr1---sn-test.googlevideo.com/")
    assert any("local=true" in url for url in calls)
    assert any(
        "/api/v1/videos/aaaaaaaaaaa" in url and "local=true" not in url for url in calls
    )


def test_public_resolver_prefers_invidious_local_proxy():
    calls: list[str] = []

    class ProxyResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url:
                if "local=true" in url:
                    return local_proxy_payload("https://inv-proxy.test")
                return invidious_payload(media_prefix="https://direct.test")
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            return url if "inv-proxy.test/videoplayback" in url else None

    resolver = ProxyResolver()
    result = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert result.provider == "invidious"
    assert result.proxied is True
    assert result.height == 1080
    assert result.video.url.startswith("https://inv-proxy.test/videoplayback?")
    assert result.audio.url.startswith("https://inv-proxy.test/videoplayback?")
    assert any("local=true" in url for url in calls)
    assert not any(
        "/api/v1/videos/aaaaaaaaaaa" in url and "local=true" not in url for url in calls
    )

    # Local proxy metadata is cached across height retries unless force is set.
    local_calls = sum("local=true" in url for url in calls)
    lowered = asyncio.run(resolver.resolve("aaaaaaaaaaa", max_height=480))
    assert lowered.proxied is True
    assert lowered.height == 480
    assert sum("local=true" in url for url in calls) == local_calls

    forced = asyncio.run(resolver.resolve("aaaaaaaaaaa", force=True))
    assert forced.proxied is True
    assert sum("local=true" in url for url in calls) > local_calls


def test_public_resolver_local_proxy_tries_other_instance_when_media_fails():
    calls: list[str] = []

    class FailoverResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url and "local=true" in url:
                if "eu.yt.chocolatemoo53.com" in url:
                    return local_proxy_payload("https://eu.yt.chocolatemoo53.com")
                return local_proxy_payload("https://yt.chocolatemoo53.com")
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            # The EU proxy backend fails validation past the first chunk.
            if "eu.yt.chocolatemoo53.com" in url:
                return None
            if "yt.chocolatemoo53.com/videoplayback" in url:
                return url
            return None

    resolver = FailoverResolver()
    result = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert result.provider == "invidious"
    assert result.proxied is True
    assert result.video.url.startswith(
        "https://yt.chocolatemoo53.com/videoplayback?"
    )
    assert result.audio.url.startswith(
        "https://yt.chocolatemoo53.com/videoplayback?"
    )
    assert any("eu.yt.chocolatemoo53.com/api/v1/videos/" in url for url in calls)
    assert any("yt.chocolatemoo53.com/api/v1/videos/" in url for url in calls)


def test_media_probe_rejects_broken_initial_or_tail_requests():
    import httpx

    total = 3_932_337

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        rng = request.headers.get("range")
        if path == "/open-blocked":
            if rng is None:
                return httpx.Response(403)
            if rng == "bytes=0-1023":
                return httpx.Response(
                    206, headers={"Content-Range": f"bytes 0-1023/{total}"}
                )
            return httpx.Response(206)
        if path == "/tail-blocked":
            if rng is None:
                return httpx.Response(200, headers={"Content-Length": str(total)})
            if rng == "bytes=0-1023":
                return httpx.Response(
                    206, headers={"Content-Range": f"bytes 0-1023/{total}"}
                )
            return httpx.Response(403)
        if path == "/good":
            if rng is None:
                return httpx.Response(200, headers={"Content-Length": str(total)})
            if rng == "bytes=0-1023":
                return httpx.Response(
                    206, headers={"Content-Range": f"bytes 0-1023/{total}"}
                )
            return httpx.Response(206)
        return httpx.Response(404)

    async def run() -> None:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler), follow_redirects=True
        )
        resolver = PublicResolver()
        resolver._client = client
        try:
            assert (
                await resolver._resolve_media_url("https://media.test/open-blocked")
                is None
            )
            assert (
                await resolver._resolve_media_url("https://media.test/tail-blocked")
                is None
            )
            assert (
                await resolver._resolve_media_url("https://media.test/good")
                == "https://media.test/good"
            )
        finally:
            await client.aclose()

    asyncio.run(run())


def test_public_resolver_falls_back_to_companion_when_direct_and_proxy_unreachable():
    calls: list[str] = []

    class CompanionOnlyResolver(PublicResolver):
        async def _fetch_json(self, url: str):
            calls.append(url)
            if "/api/v1/videos/" in url:
                if "local=true" in url:
                    return local_proxy_payload("https://dead-proxy.test")
                return invidious_payload(media_prefix="https://direct.test")
            raise PublicResolveError("piped blocked")

        async def _resolve_media_url(self, url: str) -> str | None:
            return url if "/companion/sabr-segment" in url else None

    resolver = CompanionOnlyResolver()
    result = asyncio.run(resolver.resolve("aaaaaaaaaaa"))
    assert result.provider == "invidious"
    assert result.proxied is True
    assert result.height == 1080
    assert result.video.url.startswith(
        "https://yt.chocolatemoo53.com/companion/sabr-segment?"
    )
    assert any("local=true" in url for url in calls)
    assert any(
        "/api/v1/videos/aaaaaaaaaaa" in url and "local=true" not in url for url in calls
    )


class FakePublicResolver:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls: list[dict] = []
        self.closed = False

    async def resolve(
        self,
        video_id: str,
        *,
        max_height: int = 1080,
        allow_muxed: bool = True,
        force: bool = False,
    ) -> PublicResolveResponse:
        self.calls.append(
            {
                "video_id": video_id,
                "max_height": max_height,
                "allow_muxed": allow_muxed,
                "force": force,
            }
        )
        if self.fail:
            raise PublicResolveError("all public instances failed")
        return PublicResolveResponse(
            video_id=video_id,
            title="Relayed",
            duration_ms=99000,
            video=DirectMedia(url="https://media.test/v.mp4", mime_type="video/mp4"),
            audio=DirectMedia(url="https://media.test/a.m4a", mime_type="audio/mp4"),
            provider="invidious",
            instance="https://inv.test",
            height=max_height,
            muxed=False,
        )

    async def close(self) -> None:
        self.closed = True


def _make_client(tmp_path, fake: FakePublicResolver):
    (tmp_path / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    app = create_app(FakeSearchProvider(), static_dir=tmp_path, public_resolver=fake)
    return app


def test_resolve_public_endpoint_auth_success_and_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("BROWSER_RESOLVER", "1")
    monkeypatch.setenv("PUBLIC_RELAY", "1")
    fake = FakePublicResolver()
    app = _make_client(tmp_path, fake)
    with TestClient(app) as client:
        created = client.post("/api/rooms").json()
        code = created["code"]
        video_id = "kJQP7kiw5Fk"
        headers = {"X-TV-Token": created["tv_token"]}

        state = client.get(f"/api/rooms/{code}/tv/state", headers=headers)
        assert state.status_code == 200
        assert state.json()["public_relay"] is True

        assert (
            client.get(
                f"/api/rooms/{code}/resolve-public/{video_id}"
            ).status_code
            == 401
        )
        assert (
            client.get(
                f"/api/rooms/{code}/resolve-public/bad-id", headers=headers
            ).status_code
            == 400
        )
        ok = client.get(
            f"/api/rooms/{code}/resolve-public/{video_id}?maxHeight=480&force=true",
            headers=headers,
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["video_id"] == video_id
        assert body["provider"] == "invidious"
        assert body["height"] == 480
        assert body["muxed"] is False
        assert body["video"]["url"] == "https://media.test/v.mp4"
        assert fake.calls[-1] == {
            "video_id": video_id,
            "max_height": 480,
            "allow_muxed": True,
            "force": True,
        }

        client.get(
            f"/api/rooms/{code}/resolve-public/{video_id}?maxHeight=50",
            headers=headers,
        )
        assert fake.calls[-1]["max_height"] == 144
        client.get(
            f"/api/rooms/{code}/resolve-public/{video_id}?maxHeight=5000",
            headers=headers,
        )
        assert fake.calls[-1]["max_height"] == 1080

        fake.fail = True
        failed = client.get(
            f"/api/rooms/{code}/resolve-public/{video_id}", headers=headers
        )
        assert failed.status_code == 502
        assert failed.json()["error"] == "Public resolver unavailable"

        monkeypatch.setenv("PUBLIC_RELAY", "0")
        state_disabled = client.get(f"/api/rooms/{code}/tv/state", headers=headers)
        assert state_disabled.json()["public_relay"] is False
        disabled = client.get(
            f"/api/rooms/{code}/resolve-public/{video_id}", headers=headers
        )
        assert disabled.status_code == 503

    assert fake.closed is True
