import asyncio
import base64
import io
import json
import os
import random
import re
import threading
import time
import wave
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai_dj
from app.ai_dj import (
    AiDjService,
    CloudflareTtsError,
    CloudflareTtsSynthesizer,
    EdgeTtsError,
    EdgeTtsSynthesizer,
    FishTtsError,
    FishTtsSynthesizer,
    GeminiTtsError,
    GeminiTtsSynthesizer,
    build_announcement_text,
    build_provider_announcement_text,
    resolve_ai_dj_style,
)
from app.main import create_app
from app.models import DjAnnouncement, HostCommand
from app.room_service import (
    AI_DJ_INTRO_SECONDS,
    AI_DJ_NEXT_SECONDS,
    DJ_GENERATION_WAIT_MAX_SECONDS,
    DJ_HOLD_MAX_SECONDS,
    DJ_WAIT_MAX_SECONDS,
    INTRO_SECONDS,
    NEXT_SECONDS,
    RoomService,
)
from app.search import FakeSearchProvider


class FakeSynthesizer:
    voice = "test-voice"
    default_audio_format = "wav"

    def __init__(self, audio_bytes: bytes = b"RIFFfake-wav-data") -> None:
        self.texts: list[str] = []
        self.calls: list[dict[str, str]] = []
        self.started = threading.Event()
        self.gate: threading.Event | None = None
        self.fail = False
        self.audio_bytes = audio_bytes

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes:
        self.texts.append(text)
        self.calls.append(
            {
                "text": text,
                "phase": phase,
                "language": language,
                "style": style,
                "gender": gender,
            }
        )
        self.started.set()
        if self.gate is not None:
            while not self.gate.is_set():
                await _sleep(0.02)
        if self.fail:
            raise RuntimeError("synthetic TTS failure")
        return self.audio_bytes


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)


def _wait_for(predicate, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for AI DJ state")


def _setup_room(client: TestClient):
    created = client.post("/api/rooms").json()
    code = created["code"]
    pin = created["host_pin"]
    tv_token = created["tv_token"]
    joined = client.post(f"/api/rooms/{code}/join", json={"name": "Alice"}).json()
    return code, pin, tv_token, joined["token"]


def _add_song(client: TestClient, code: str, guest_token: str, query: str = "hello"):
    search = client.get(
        f"/api/rooms/{code}/search?q={query}",
        headers={"X-Guest-Token": guest_token},
    ).json()
    result = search["results"][0]
    added = client.post(
        f"/api/rooms/{code}/queue",
        json={"video_id": result["video_id"]},
        headers={"X-Guest-Token": guest_token},
    )
    assert added.status_code == 200
    return result


def _seed_announcement_cache(app, room) -> str:
    dj = app.state.ai_dj
    provider, language, style, gender = dj._room_settings(room)
    provider_id, synth = dj.resolve_synthesizer(provider, language)
    assert provider_id is not None and synth is not None
    song = room.now_playing
    assert song is not None
    text = build_announcement_text(
        room.phase,
        song.title,
        song.added_by,
        room.score,
        language=language,
        style=style,
        sequence=song.added_order,
    )
    clip_id = dj._clip_id(
        text, room.phase, provider_id, synth, language, style, gender
    )
    dj._store_clip(clip_id, b"RIFFfake-wav-data", "wav")
    return clip_id


def _restart_phase_with_cached_clip(app, room, phase: str = "INTRO"):
    service = app.state.service
    song = room.now_playing
    assert song is not None
    room.now_playing = None
    room.phase = "IDLE"
    room.queue.insert(0, song)
    service._clear_dj(room)
    service._begin_song(room, phase, service._clock())
    return room


def _tv_state(client: TestClient, code: str, tv_token: str) -> dict:
    response = client.get(
        f"/api/rooms/{code}/tv/state",
        headers={"X-TV-Token": tv_token},
    )
    assert response.status_code == 200
    return response.json()


def _set_ai_dj(client: TestClient, code: str, pin: str, enabled: bool) -> dict:
    response = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_ai_dj", "ai_dj_enabled": enabled},
        headers={"X-Host-Pin": pin},
    )
    assert response.status_code == 200
    return response.json()


@pytest.fixture()
def ai_dj_env(tmp_path):
    synth = FakeSynthesizer()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizer=synth,
    )
    with TestClient(app) as client:
        yield client, synth, app


def test_ai_dj_defaults_off_and_generates_countdown_announcement(ai_dj_env):
    client, synth, _app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    host_state = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
    ).json()
    assert host_state["ai_dj_available"] is True
    assert host_state["room"]["settings"]["ai_dj_enabled"] is False
    assert host_state["room"]["settings"]["ai_dj_provider"] == "fish"
    assert host_state["room"]["settings"]["ai_dj_language"] == "taglish"

    missing = client.post(
        f"/api/rooms/{code}/host/command",
        json={"command": "set_ai_dj"},
        headers={"X-Host-Pin": pin},
    )
    assert missing.status_code == 400

    result = _add_song(client, code, guest_token)
    time.sleep(0.4)
    tv_state = _tv_state(client, code, tv_token)
    assert tv_state["room"]["dj_announcement"] is None
    assert synth.texts == []

    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
        ).status_code
        == 200
    )
    snapshot = _set_ai_dj(client, code, pin, True)
    assert snapshot["settings"]["ai_dj_enabled"] is True

    announcement = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    assert announcement["phase"] == "INTRO"
    assert "Alice" in announcement["text"]
    assert result["title"].replace(" #1", "") in announcement["text"] or "hello" in announcement["text"]
    room = _app.state.service.rooms[code]
    resolved_style = resolve_ai_dj_style(room, "INTRO", room.now_playing)
    assert resolved_style in ai_dj.STYLES
    assert synth.calls[-1]["style"] == resolved_style
    expected_synth_text = build_provider_announcement_text(
        "INTRO",
        room.now_playing.title,
        room.now_playing.added_by,
        None,
        language="taglish",
        style=resolved_style,
        sequence=room.now_playing.added_order,
        provider="gemini",
    )
    assert synth.texts == [expected_synth_text]
    assert any(
        tag in expected_synth_text for tag in ai_dj.GEMINI_INLINE_TAG_MAP.values()
    )
    assert "[[" not in announcement["text"]
    assert "<chuckle>" not in announcement["text"]
    assert len(announcement["id"]) == 32

    guest_snapshot = client.get(
        f"/api/rooms/{code}", headers={"X-Guest-Token": guest_token}
    ).json()
    assert guest_snapshot["dj_announcement"] is None
    host_room = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
    ).json()["room"]
    assert host_room["dj_announcement"] is None

    # Audio download needs the TV token and returns the generated WAV bytes.
    clip_url = f"/api/rooms/{code}/dj/{announcement['id']}.wav"
    assert client.get(clip_url).status_code == 401
    assert client.get(clip_url, headers={"X-Guest-Token": guest_token}).status_code == 401
    audio = client.get(clip_url, headers={"X-TV-Token": tv_token})
    assert audio.status_code == 200
    assert audio.headers["content-type"].startswith("audio/wav")
    assert audio.content == b"RIFFfake-wav-data"
    assert (
        client.get(
            f"/api/rooms/{code}/dj/00000000000000000000000000000000.wav",
            headers={"X-TV-Token": tv_token},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/rooms/{code}/dj/not-a-valid-clip.wav",
            headers={"X-TV-Token": tv_token},
        ).status_code
        == 404
    )

    # Turning the master switch off clears the announcement on TV snapshots.
    _set_ai_dj(client, code, pin, False)
    assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None


def test_ai_dj_score_announcement_and_failure_fallback(tmp_path):
    synth = FakeSynthesizer()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizer=synth,
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        result = _add_song(client, code, guest_token)
        first = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert first["phase"] == "INTRO"

        # Enter playback, then let the song end to enter SCORE.
        assert (
            client.post(
                f"/api/rooms/{code}/host/command",
                json={"command": "continue"},
                headers={"X-Host-Pin": pin},
            ).status_code
            == 200
        )
        assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None
        room = app.state.service.rooms[code]
        app.state.service.on_player_ended(room, result["video_id"])
        score_announcement = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert score_announcement["phase"] == "SCORE"
        score_text = score_announcement["text"]
        assert "Alice" not in score_text
        assert "Maya" not in score_text
        assert not re.search(r"\b(points?|stars?)\b", score_text, re.IGNORECASE)
        assert not any(ch.isdigit() for ch in score_text)

        # A failing synthesizer should simply skip the announcement.
        synth.fail = True
        second_search = client.get(
            f"/api/rooms/{code}/host/search?q=second",
            headers={"X-Host-Pin": pin},
        ).json()
        client.post(
            f"/api/rooms/{code}/host/queue",
            json={"video_id": second_search["results"][0]["video_id"]},
            headers={"X-Host-Pin": pin},
        )
        # Score advances to NEXT once the score countdown ticks down; wait or
        # drive it directly.
        room = app.state.service.rooms[code]
        app.state.service._advance(room, app.state.service._clock(), "NEXT")
        room.dirty = True
        time.sleep(0.55)
        assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None


def test_ai_dj_discards_stale_clip_when_disabled(tmp_path):
    synth = FakeSynthesizer()
    synth.gate = threading.Event()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizer=synth,
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)
        assert synth.started.wait(2.0)
        _set_ai_dj(client, code, pin, False)
        synth.gate.set()
        time.sleep(0.4)
        state = _tv_state(client, code, tv_token)
        assert state["room"]["settings"]["ai_dj_enabled"] is False
        assert state["room"]["dj_announcement"] is None


def test_ai_dj_uncached_first_queue_starts_countdown_immediately(ai_dj_env):
    client, synth, app = ai_dj_env
    synth.fail = True
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
    ):
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == AI_DJ_INTRO_SECONDS
        assert room.dj_waiting is False
        assert room.dj_skip_announcement is True
        assert room.countdown_deadline is not None
        assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)
        assert app.state.service.snapshot_for(room).countdown_waiting_for_dj is False
        time.sleep(0.4)
        assert synth.calls == []
        state = _tv_state(client, code, tv_token)["room"]
        assert state["dj_announcement"] is None
        assert state["countdown_waiting_for_dj"] is False


def test_ai_dj_generation_failure_mid_countdown_does_not_block(tmp_path):
    synth = FakeSynthesizer()
    synth.fail = True
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizer=synth,
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        with client.websocket_connect(
            f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
        ):
            _add_song(client, code, guest_token)
            room = app.state.service.rooms[code]
            deadline = room.countdown_deadline
            assert deadline is not None
            _set_ai_dj(client, code, pin, True)
            assert synth.started.wait(2.0)
            time.sleep(0.4)
            assert room.dj_waiting is False
            assert room.dj_announcement is None
            assert room.countdown_deadline == pytest.approx(deadline)
            assert room.settings.ai_dj_enabled is True


def test_ai_dj_edge_rate_limit_uses_short_cooldown_without_disabling(tmp_path):
    synth = FakeSynthesizer(b"\xff\xf3edge-mp3-data")
    synth.gate = threading.Event()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"edge": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        with client.websocket_connect(
            f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
        ):
            _add_song(client, code, guest_token)
            # Enable mid-countdown so the online provider tries to synthesize;
            # later rate limits still enter the Edge cooldown path.
            assert (
                _host_command(
                    client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "edge"}
                ).status_code
                == 200
            )
            _set_ai_dj(client, code, pin, True)
            room = app.state.service.rooms[code]
            assert synth.started.wait(2.0)
            assert room.dj_waiting is False
            assert room.countdown_deadline is not None
            app.state.ai_dj._note_provider_error(
                "edge", EdgeTtsError("429 Too Many Requests", status_code=429)
            )
            assert app.state.ai_dj.provider_quota_blocked("edge") is True
            assert app.state.ai_dj.provider_available("edge") is False
            time.sleep(0.4)
            assert room.settings.ai_dj_enabled is True
            assert room.dj_announcement is None
            app.state.ai_dj._provider_blocked_until["edge"] = time.monotonic() - 1
            assert app.state.ai_dj.provider_available("edge") is True
            synth.gate.set()
            time.sleep(0.3)
            assert room.dj_announcement is None


def test_ai_dj_discards_late_clip_after_wait_timeout(tmp_path):
    synth = FakeSynthesizer()
    synth.gate = threading.Event()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizer=synth,
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)
        assert synth.started.wait(2.0)
        room = app.state.service.rooms[code]
        # Simulate the pre-held wait releasing before synthesis finishes.
        room.dj_waiting = True
        room.dj_wait_started_at = time.monotonic()
        assert app.state.service._release_dj_wait(room) is True
        synth.gate.set()
        time.sleep(0.5)
        state = _tv_state(client, code, tv_token)
        assert state["room"]["dj_announcement"] is None
        assert room.dj_holding is False


def test_build_announcement_text_taglish_and_cleanup():
    line = build_announcement_text(
        "INTRO",
        "Tyla - IS IT (Official Video) (4K Remaster)",
        "Alex",
        None,
        language="taglish",
    )
    assert "Alex" in line
    assert "Tyla - IS IT" in line
    assert "Official Video" not in line

    high = build_announcement_text("SCORE", "Song", "Maya", 95, language="taglish")
    mid = build_announcement_text("SCORE", "Song", "Maya", 70, language="taglish")
    low = build_announcement_text("SCORE", "Song", "Maya", 20, language="taglish")
    for line in (high, mid, low):
        lower = line.lower()
        assert "Maya" not in line
        assert not re.search(r"\b(points?|stars?)\b", lower)
        assert not any(ch.isdigit() for ch in line)
        assert "{" not in line
    assert build_announcement_text("NEXT", "Song", "Maya", None) == (
        build_announcement_text("NEXT", "Song", "Maya", None)
    )


def test_resolve_ai_dj_style_random_is_deterministic_and_varied():
    room = SimpleNamespace(
        code="ROOM1",
        settings=SimpleNamespace(ai_dj_style="random"),
    )
    song = SimpleNamespace(id="song-a")
    resolved = resolve_ai_dj_style(room, "INTRO", song)
    assert resolved in ai_dj.STYLES
    assert resolve_ai_dj_style(room, "INTRO", song) == resolved
    assert resolve_ai_dj_style(room, "INTRO", song, "random") == resolved
    assert resolve_ai_dj_style(room, "INTRO", song, "roast") == "roast"
    assert resolve_ai_dj_style(room, "SCORE", song, "chill") == "chill"

    song_styles = {
        resolve_ai_dj_style(room, "INTRO", SimpleNamespace(id=f"song-{index}"))
        for index in range(24)
    }
    assert len(song_styles) > 1
    assert song_styles <= set(ai_dj.STYLES)

    phase_styles = {
        resolve_ai_dj_style(room, phase, song)
        for phase in ("INTRO", "NEXT", "SCORE")
    }
    assert len(phase_styles) > 1

    base_triplet = tuple(
        resolve_ai_dj_style(room, phase, song)
        for phase in ("INTRO", "NEXT", "SCORE")
    )
    other_triplets = {
        tuple(
            resolve_ai_dj_style(
                SimpleNamespace(
                    code=f"ROOM{index}",
                    settings=SimpleNamespace(ai_dj_style="random"),
                ),
                phase,
                song,
            )
            for phase in ("INTRO", "NEXT", "SCORE")
        )
        for index in range(2, 10)
    }
    assert any(triplet != base_triplet for triplet in other_triplets)


def test_build_announcement_text_random_resolves_before_templates():
    for language in ("english", "taglish"):
        for phase, score in (("INTRO", None), ("NEXT", None), ("SCORE", 80)):
            concrete = {
                build_announcement_text(
                    phase,
                    "Same Song",
                    "Alex",
                    score,
                    language=language,
                    style=style,
                    sequence=3,
                )
                for style in ai_dj.STYLES
            }
            rendered = build_announcement_text(
                phase,
                "Same Song",
                "Alex",
                score,
                language=language,
                style="random",
                sequence=3,
            )
            assert rendered in concrete
            assert rendered == build_announcement_text(
                phase,
                "Same Song",
                "Alex",
                score,
                language=language,
                style="random",
                sequence=3,
            )


def test_ai_dj_availability_requires_gemini_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("AI_DJ_ENABLED", raising=False)
    monkeypatch.setenv("EDGE_TTS_ENABLED", "0")
    assert ai_dj.ai_dj_available() is False
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert ai_dj.ai_dj_available() is True
    assert isinstance(ai_dj.default_synthesizer(), GeminiTtsSynthesizer)
    monkeypatch.setenv("AI_DJ_ENABLED", "0")
    assert ai_dj.ai_dj_available() is False
    assert ai_dj.default_synthesizer() is None


def test_gemini_tts_provider_wraps_pcm_as_wav():
    pcm = b"\x01\x00\xff\x7f"
    encoded = base64.b64encode(pcm).decode("ascii")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("x-goog-api-key")
        captured["json"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/L16;rate=24000;channels=1",
                                        "data": encoded,
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = GeminiTtsSynthesizer(
                api_key="test-key",
                model="gemini-3.8-flash-tts",
                voice_name="Kore",
                client=client,
            )
            return await synth.synthesize(
                "Si Alex at ang Tyla IS IT!",
                phase="INTRO",
                language="taglish",
                gender="female",
            )

    audio = asyncio.run(run())
    assert audio[:4] == b"RIFF"
    assert captured["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-3.8-flash-tts:generateContent"
    )
    assert captured["api_key"] == "test-key"
    payload = json.loads(str(captured["json"]))
    part = payload["contents"][0]["parts"][0]
    assert part["text"] == "Si Alex at ang Tyla IS IT!"
    assert "You are" not in part["text"]
    assert "witty, sarcastic Pinoy videoke" in part["speechMetadata"]["style"]
    assert "Tagalog or Taglish" in part["speechMetadata"]["style"]
    assert "barkada roast" in part["speechMetadata"]["style"]
    assert payload["generationConfig"]["speechConfig"]["voiceConfig"][
        "prebuiltVoiceConfig"
    ]["voiceName"] == "Kore"
    with wave.open(io.BytesIO(audio), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 24000
        assert reader.getnframes() == 2
        assert reader.readframes(2) == pcm


def test_gemini_tts_provider_keeps_inline_vocal_tags():
    pcm = b"\x01\x00\xff\x7f"
    encoded = base64.b64encode(pcm).decode("ascii")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.read().decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/L16;rate=24000;channels=1",
                                        "data": encoded,
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = GeminiTtsSynthesizer(
                api_key="test-key",
                model="gemini-3.8-flash-tts",
                voice_name="Kore",
                client=client,
            )
            return await synth.synthesize(
                "Cool lang, ang galing talaga. <chuckle> Solid!",
                phase="SCORE",
                language="taglish",
                style="chill",
                gender="female",
            )

    audio = asyncio.run(run())
    assert audio[:4] == b"RIFF"
    payload = captured["json"]
    part = payload["contents"][0]["parts"][0]
    assert part["text"] == "Cool lang, ang galing talaga. <chuckle> Solid!"
    assert "style" in part["speechMetadata"]


def test_gemini_tts_provider_surfaces_http_error():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "quota"}})

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = GeminiTtsSynthesizer(api_key="test-key", client=client)
            await synth.synthesize("test")

    with pytest.raises(GeminiTtsError) as exc:
        asyncio.run(run())
    assert exc.value.status_code == 429


def test_gemini_score_prompt_is_judge_roast():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/wav",
                                        "data": base64.b64encode(b"RIFFfake").decode("ascii"),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = GeminiTtsSynthesizer(api_key="test-key", client=client)
            await synth.synthesize("Aba, not bad ha!", phase="SCORE")

    asyncio.run(run())
    payload = json.loads(str(captured["json"]))
    part = payload["contents"][0]["parts"][0]
    assert part["text"] == "Aba, not bad ha!"
    assert "score reaction" in part["speechMetadata"]["style"]
    assert "React to this karaoke score" not in part["text"]


class _FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_dj_state_holds_and_resumes_countdown():
    clock = _FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock, rng=random.Random(7))
    service.tv_supports_ai_dj = lambda _room: True
    service.ai_dj_announcement_ready = lambda _room: True
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    page = asyncio.run(service.guest_search(room, guest, "hold", None))
    service.add_song(room, guest, page.results[0].video_id)
    assert room.phase == "INTRO"
    # The countdown is pre-held at its full value until the DJ speaks.
    assert room.dj_waiting is True
    assert service.snapshot_for(room).countdown_waiting_for_dj is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)
    clock.advance(2.0)
    service.tick()
    assert room.dj_waiting is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)

    room.dj_announcement = DjAnnouncement(id="a" * 32, phase="INTRO", text="hello")
    stale = service.on_tv_dj_state(room, "b" * 32, "started")
    assert stale is False
    assert service.on_tv_dj_state(room, "a" * 32, "started") is True
    assert room.dj_waiting is False
    assert service.snapshot_for(room).countdown_waiting_for_dj is False
    assert room.dj_holding is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)

    # Host pause during a DJ hold keeps the countdown paused after DJ finishes.
    service.handle_host_command(
        room, HostCommand(command="pause_countdown", paused=True)
    )
    clock.advance(4.0)
    service.tick()
    assert room.phase == "INTRO"
    assert room.dj_holding is True
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)
    assert service.on_tv_dj_state(room, "a" * 32, "finished") is True
    assert room.dj_holding is False
    assert room.countdown_paused is True
    assert room.countdown_deadline is None
    service.handle_host_command(
        room, HostCommand(command="pause_countdown", paused=False)
    )
    assert room.countdown_deadline == pytest.approx(clock.now + AI_DJ_INTRO_SECONDS)
    clock.advance(1.0)
    service.tick()
    assert room.phase == "INTRO"
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS - 1.0)

    # A late/duplicate start must not freeze a countdown that already resumed.
    resumed_deadline = room.countdown_deadline
    assert service.on_tv_dj_state(room, "a" * 32, "started") is False
    assert room.dj_holding is False
    assert room.countdown_deadline == pytest.approx(resumed_deadline)


def test_ai_dj_prehold_releases_on_skip_and_wait_timeout():
    clock = _FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock, rng=random.Random(8))
    service.tv_supports_ai_dj = lambda _room: True
    service.ai_dj_announcement_ready = lambda _room: True

    def start_room():
        room = service.create_room()
        service.handle_host_command(
            room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
        )
        joined = service.join_guest(room, "Alice")
        guest = service.require_guest(room, joined.token)
        page = asyncio.run(service.guest_search(room, guest, "prehold", None))
        service.add_song(room, guest, page.results[0].video_id)
        return room, guest

    # TV reports finished without starting (muted/unsupported/skip): start the
    # full countdown immediately instead of waiting for the timeout.
    room, _ = start_room()
    assert room.dj_waiting is True
    room.dj_announcement = DjAnnouncement(id="c" * 32, phase="INTRO", text="skip")
    assert service.on_tv_dj_state(room, "c" * 32, "finished") is True
    assert room.dj_waiting is False
    assert room.countdown_deadline == pytest.approx(clock.now + AI_DJ_INTRO_SECONDS)

    # If no announcement ever arrives, the bounded generation wait releases
    # the countdown.
    room, _ = start_room()
    assert room.dj_waiting is True
    clock.advance(DJ_GENERATION_WAIT_MAX_SECONDS + 0.1)
    service.tick()
    assert room.dj_waiting is False
    assert room.countdown_deadline is not None
    remaining = room.countdown_deadline - clock.now
    assert remaining == pytest.approx(AI_DJ_INTRO_SECONDS)

    # Slow synthesis (longer than the TV-start grace) still keeps the
    # countdown pre-held. The TV gets a fresh start grace once the
    # announcement is ready, and a late start cannot pause the countdown.
    room, _ = start_room()
    assert room.dj_waiting is True
    clock.advance(DJ_WAIT_MAX_SECONDS + 1.0)
    service.tick()
    assert room.dj_waiting is True
    assert room.countdown_deadline is None
    # Fish's free model can take >12s for the first live clip; the wait stays
    # active well past that old cap.
    clock.advance(10.0)
    service.tick()
    assert room.dj_waiting is True
    assert room.countdown_deadline is None
    room.dj_announcement = DjAnnouncement(id="e" * 32, phase="INTRO", text="slow")
    service.tick()
    assert room.dj_waiting is True
    assert room.countdown_deadline is None
    clock.advance(DJ_WAIT_MAX_SECONDS + 0.1)
    service.tick()
    assert room.dj_waiting is False
    assert room.dj_announcement is None
    assert room.countdown_deadline == pytest.approx(clock.now + AI_DJ_INTRO_SECONDS)
    deadline_before = room.countdown_deadline
    assert service.on_tv_dj_state(room, "e" * 32, "started") is False
    assert room.dj_holding is False
    assert room.countdown_deadline == pytest.approx(deadline_before)

    # Even if a stale announcement is still present, started is only honored
    # while the room is waiting for the DJ.
    room, _ = start_room()
    room.dj_announcement = DjAnnouncement(id="f" * 32, phase="INTRO", text="late")
    assert service.on_tv_dj_state(room, "f" * 32, "finished") is True
    assert room.countdown_deadline is not None
    room.dj_announcement = DjAnnouncement(id="f" * 32, phase="INTRO", text="late")
    deadline_before = room.countdown_deadline
    assert service.on_tv_dj_state(room, "f" * 32, "started") is False
    assert room.dj_holding is False
    assert room.countdown_deadline == pytest.approx(deadline_before)

    # Long Fish Audio clips can run past the old 10s cap; the countdown must
    # stay pre-held until the TV reports finished, then start at full length.
    room, _ = start_room()
    room.dj_announcement = DjAnnouncement(id="h" * 32, phase="INTRO", text="long")
    assert service.on_tv_dj_state(room, "h" * 32, "started") is True
    assert room.dj_holding is True
    clock.advance(12.0)
    service.tick()
    assert room.dj_holding is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)
    assert service.on_tv_dj_state(room, "h" * 32, "finished") is True
    assert room.dj_holding is False
    assert room.countdown_deadline == pytest.approx(
        clock.now + AI_DJ_INTRO_SECONDS
    )

    # A stuck TV cannot hold a started announcement forever.
    room, _ = start_room()
    room.dj_announcement = DjAnnouncement(id="g" * 32, phase="INTRO", text="stuck")
    assert service.on_tv_dj_state(room, "g" * 32, "started") is True
    assert room.dj_holding is True
    clock.advance(DJ_HOLD_MAX_SECONDS + 0.5)
    service.tick()
    assert room.dj_holding is False
    assert room.countdown_deadline is not None

    # Host turning AI DJ off (including quota auto-disable) releases the hold.
    room, _ = start_room()
    assert room.dj_waiting is True
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=False)
    )
    assert room.dj_waiting is False
    assert room.countdown_deadline is not None

    # TV disconnect releases a pre-held countdown too.
    room, _ = start_room()
    assert room.dj_waiting is True
    assert service.release_dj_hold(room) is True
    assert room.dj_waiting is False
    assert room.countdown_deadline is not None

    # Score phase is pre-held the same way and starts its full timer after DJ.
    room, _ = start_room()
    service.handle_host_command(room, HostCommand(command="continue"))
    assert room.phase == "PLAYBACK"
    assert room.now_playing is not None
    service.on_player_ended(room, room.now_playing.video_id)
    assert room.phase == "SCORE"
    assert room.dj_waiting is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(5.0)
    room.dj_announcement = DjAnnouncement(id="d" * 32, phase="SCORE", text="score")
    assert service.on_tv_dj_state(room, "d" * 32, "started") is True
    assert service.on_tv_dj_state(room, "d" * 32, "finished") is True
    assert room.countdown_deadline == pytest.approx(clock.now + 5.0)


def test_ai_dj_shortens_countdown_timers():
    clock = _FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock, rng=random.Random(11))
    service.tv_supports_ai_dj = lambda _room: True
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    first_page = asyncio.run(service.guest_search(room, guest, "alpha", None))
    second_page = asyncio.run(service.guest_search(room, guest, "beta", None))
    service.add_song(room, guest, first_page.results[0].video_id)
    service.add_song(room, guest, second_page.results[0].video_id)
    assert room.phase == "INTRO"
    assert room.countdown_total == AI_DJ_INTRO_SECONDS
    assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)

    service.handle_host_command(room, HostCommand(command="continue"))
    assert room.phase == "PLAYBACK"
    service.on_player_ended(room, room.now_playing.video_id)
    assert room.phase == "SCORE"
    service.handle_host_command(room, HostCommand(command="continue"))
    assert room.phase == "NEXT"
    assert room.countdown_total == AI_DJ_NEXT_SECONDS
    assert room.countdown_remaining == pytest.approx(AI_DJ_NEXT_SECONDS)

    assert service._countdown_seconds(room, "INTRO") == AI_DJ_INTRO_SECONDS
    assert service._countdown_seconds(room, "NEXT") == AI_DJ_NEXT_SECONDS

    # Standard timers return when AI DJ is off or countdown voice is disabled.
    disabled = service.create_room()
    assert service._countdown_seconds(disabled, "INTRO") == INTRO_SECONDS
    assert service._countdown_seconds(disabled, "NEXT") == NEXT_SECONDS
    service.handle_host_command(
        disabled, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    service.handle_host_command(
        disabled, HostCommand(command="set_ai_dj_phases", ai_dj_phases="score")
    )
    assert service._countdown_seconds(disabled, "INTRO") == INTRO_SECONDS
    assert service._countdown_seconds(disabled, "NEXT") == NEXT_SECONDS

    # A TV that cannot play AI DJ announcements keeps the standard timers.
    service.tv_supports_ai_dj = lambda _room: False
    assert service._countdown_seconds(room, "INTRO") == INTRO_SECONDS
    assert service._countdown_seconds(room, "NEXT") == NEXT_SECONDS


def test_ai_dj_countdown_gating_uses_tv_capabilities(ai_dj_env):
    client, _synth, app = ai_dj_env

    # Device Voice needs a TV that can speak (Android TTS or browser TTS);
    # clip playback alone is not enough.
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1"
    ):
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == INTRO_SECONDS

    # Web TV can notify the server once browser TTS voices are available.
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1"
    ) as ws:
        ws.send_json({"type": "capabilities", "device_tts": True})
        ws.send_json({"type": "ping"})
        while ws.receive_json().get("type") != "pong":
            pass
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == AI_DJ_INTRO_SECONDS

    # Server-rendered online clips only require server clip playback support.
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1"
    ):
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == AI_DJ_INTRO_SECONDS


def test_ai_dj_taglish_device_tts_requires_tv_taglish_capability(ai_dj_env):
    client, _synth, app = ai_dj_env

    # English-capable browser without a Filipino/Tagalog voice keeps standard
    # timers for Taglish Device Voice (and does not pre-hold the countdown).
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "taglish"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
    ):
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == INTRO_SECONDS
        assert room.dj_waiting is False
        assert room.countdown_deadline is not None

    # A TV with a Filipino/Tagalog/Philippine voice enables short pre-held
    # Taglish announcements.
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "taglish"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1&device_tts_taglish=1"
    ):
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.countdown_total == AI_DJ_INTRO_SECONDS
        assert room.dj_waiting is True
        assert room.countdown_deadline is None


def test_tv_websocket_dj_state_holds_timer(ai_dj_env):
    client, synth, app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
    ) as ws:
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        result = _seed_announcement_cache(app, room)
        assert result
        _restart_phase_with_cached_clip(app, room, "INTRO")
        announcement = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert room.dj_waiting is True
        ws.send_json({"type": "dj_state", "id": announcement["id"], "state": "started"})
        _wait_for(lambda: room.dj_holding)
        assert room.countdown_deadline is None
        ws.send_json({"type": "dj_state", "id": announcement["id"], "state": "finished"})
        _wait_for(lambda: not room.dj_holding)
        assert room.countdown_deadline is not None


def test_tv_websocket_preholds_countdown_until_dj_finishes(ai_dj_env):
    client, _synth, app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1&device_tts=1"
    ) as ws:
        _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        assert room.phase == "INTRO"
        assert room.dj_waiting is True
        assert room.countdown_deadline is None
        announcement = _wait_for(lambda: room.dj_announcement)
        ws.send_json(
            {"type": "dj_state", "id": announcement.id, "state": "started"}
        )
        _wait_for(lambda: room.dj_holding)
        assert room.dj_waiting is False
        assert room.countdown_deadline is None
        assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)
        ws.send_json(
            {"type": "dj_state", "id": announcement.id, "state": "finished"}
        )
        _wait_for(lambda: not room.dj_holding)
        assert room.countdown_deadline is not None
        assert room.countdown_remaining == pytest.approx(AI_DJ_INTRO_SECONDS)


def _host_command(client: TestClient, code: str, pin: str, payload: dict):
    return client.post(
        f"/api/rooms/{code}/host/command",
        json=payload,
        headers={"X-Host-Pin": pin},
    )


def test_ai_dj_capabilities_and_setting_validation(ai_dj_env):
    client, _synth, _app = ai_dj_env
    code, pin, _tv_token, _guest_token = _setup_room(client)
    host = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
    ).json()
    capabilities = host["ai_dj_capabilities"]
    providers = {provider["id"]: provider for provider in capabilities["providers"]}
    assert list(providers) == ["device", "gemini", "cloudflare", "edge", "fish"]
    assert providers["device"]["available"] is True
    assert providers["device"]["languages"] == ["taglish", "english"]
    assert providers["device"]["genders"] == ["female"]
    assert providers["device"]["quota_blocked"] is False
    assert providers["gemini"]["available"] is True
    assert providers["gemini"]["languages"] == ["taglish", "english"]
    assert providers["gemini"]["genders"] == ["female", "male"]
    assert providers["cloudflare"]["available"] is False
    assert providers["cloudflare"]["languages"] == ["english"]
    assert providers["cloudflare"]["genders"] == ["female", "male"]
    assert providers["edge"]["available"] is False
    assert providers["edge"]["languages"] == ["taglish", "english"]
    assert providers["edge"]["genders"] == ["female", "male"]
    assert providers["fish"]["available"] is False
    assert providers["fish"]["languages"] == ["taglish", "english"]
    assert providers["fish"]["genders"] == ["female", "male"]
    assert capabilities["languages"] == ["taglish", "english"]
    assert capabilities["styles"] == ["random", "sarcastic", "hype", "chill", "roast"]
    assert capabilities["genders"] == ["female", "male"]
    assert capabilities["phases"] == ["both", "countdown", "score"]

    settings = host["room"]["settings"]
    assert settings["ai_dj_enabled"] is False
    assert settings["ai_dj_provider"] == "fish"
    assert settings["ai_dj_language"] == "taglish"
    assert settings["ai_dj_style"] == "random"
    assert settings["ai_dj_gender"] == "female"
    assert settings["ai_dj_phases"] == "both"

    invalid_commands = (
        {"command": "set_ai_dj_provider"},
        {"command": "set_ai_dj_provider", "ai_dj_provider": "wat"},
        {"command": "set_ai_dj_provider", "ai_dj_provider": "cloudflare"},
        {"command": "set_ai_dj_provider", "ai_dj_provider": "edge"},
        {"command": "set_ai_dj_provider", "ai_dj_provider": "fish"},
        {"command": "set_ai_dj_language", "ai_dj_language": "spanish"},
        {"command": "set_ai_dj_style", "ai_dj_style": "angry"},
        {"command": "set_ai_dj_style"},
        {"command": "set_ai_dj_gender", "ai_dj_gender": "robot"},
        {"command": "set_ai_dj_gender"},
        {"command": "set_ai_dj_phases"},
        {"command": "set_ai_dj_phases", "ai_dj_phases": "sometimes"},
    )
    for payload in invalid_commands:
        response = _host_command(client, code, pin, payload)
        assert response.status_code == 400, payload

    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
    )
    assert response.status_code == 200
    assert response.json()["settings"]["ai_dj_provider"] == "gemini"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "taglish"}
    )
    assert response.json()["settings"]["ai_dj_language"] == "taglish"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_style", "ai_dj_style": "roast"}
    )
    assert response.json()["settings"]["ai_dj_style"] == "roast"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_style", "ai_dj_style": "random"}
    )
    assert response.json()["settings"]["ai_dj_style"] == "random"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_gender", "ai_dj_gender": "male"}
    )
    assert response.json()["settings"]["ai_dj_gender"] == "male"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_gender", "ai_dj_gender": "female"}
    )
    assert response.json()["settings"]["ai_dj_gender"] == "female"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_gender", "ai_dj_gender": "male"}
    )
    assert response.json()["settings"]["ai_dj_gender"] == "male"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "countdown"}
    )
    assert response.json()["settings"]["ai_dj_phases"] == "countdown"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "score"}
    )
    assert response.json()["settings"]["ai_dj_phases"] == "score"
    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "both"}
    )
    assert response.json()["settings"]["ai_dj_phases"] == "both"

    response = _host_command(
        client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
    )
    assert response.status_code == 200
    assert response.json()["settings"]["ai_dj_provider"] == "device"
    assert response.json()["settings"]["ai_dj_language"] == "taglish"
    assert response.json()["settings"]["ai_dj_gender"] == "female"
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "taglish"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_gender", "ai_dj_gender": "male"}
        ).status_code
        == 400
    )


def test_ai_dj_device_provider_is_immediate_and_cloud_free(tmp_path, monkeypatch):
    for key in (
        "FISH_API_KEY",
        "GEMINI_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "AI_DJ_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)
    app = create_app(FakeSearchProvider(), static_dir=tmp_path)
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        host = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
        ).json()
        assert host["ai_dj_available"] is True
        providers = {
            provider["id"]: provider
            for provider in host["ai_dj_capabilities"]["providers"]
        }
        assert providers["device"]["available"] is True
        assert providers["device"]["genders"] == ["female"]
        assert providers["device"]["languages"] == ["taglish", "english"]
        assert providers["fish"]["available"] is False
        assert providers["gemini"]["available"] is False
        assert providers["cloudflare"]["available"] is False
        settings = host["room"]["settings"]
        assert settings["ai_dj_provider"] == "fish"
        assert settings["ai_dj_language"] == "taglish"
        assert settings["ai_dj_gender"] == "female"
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
            ).status_code
            == 200
        )

        _set_ai_dj(client, code, pin, True)
        result = _add_song(client, code, guest_token)
        announcement = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert announcement["phase"] == "INTRO"
        assert announcement["audio_format"] == "device"
        assert "Alice" in announcement["text"]
        assert (
            result["title"].replace(" #1", "") in announcement["text"]
            or "hello" in announcement["text"]
        )
        assert len(announcement["id"]) == 32
        assert (
            client.get(
                f"/api/rooms/{code}/dj/{announcement['id']}.wav",
                headers={"X-TV-Token": tv_token},
            ).status_code
            == 404
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "taglish"}
            ).status_code
            == 200
        )
        taglish_announcement = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "INTRO"
            and a["audio_format"] == "device"
            and a["id"] != announcement["id"]
            and a
        )
        room = app.state.service.rooms[code]
        expected_style = resolve_ai_dj_style(room, "INTRO", room.now_playing)
        assert (
            taglish_announcement["text"]
            == build_announcement_text(
                "INTRO",
                result["title"],
                "Alice",
                None,
                language="taglish",
                style=expected_style,
            )
        )


def test_ai_dj_quota_error_blocks_provider_and_falls_back():
    gemini = FakeSynthesizer(b"RIFFgemini")
    cloudflare = FakeSynthesizer(b"ID3cf")
    service = AiDjService(
        {"gemini": gemini, "cloudflare": cloudflare}, device_enabled=False
    )
    provider_id, synth = service.resolve_synthesizer("auto", "english")
    assert provider_id == "cloudflare" and synth is cloudflare

    service._note_provider_error(
        "cloudflare", CloudflareTtsError("quota exceeded", status_code=429)
    )
    assert service.provider_available("cloudflare") is False
    assert service.provider_available("gemini") is True
    provider_id, synth = service.resolve_synthesizer("auto", "english")
    assert provider_id == "gemini" and synth is gemini
    assert service.resolve_synthesizer("cloudflare", "english") == (
        "gemini",
        gemini,
    )
    capabilities = {
        provider.id: provider
        for provider in service.capabilities().providers
    }
    assert capabilities["cloudflare"].available is False
    assert capabilities["cloudflare"].quota_blocked is True
    assert capabilities["gemini"].available is True
    assert capabilities["gemini"].quota_blocked is False
    assert capabilities["device"].available is False


def test_ai_dj_explicit_online_fallback_and_auto_disable_without_device():
    gemini = FakeSynthesizer(b"RIFFgemini")
    cloudflare = FakeSynthesizer(b"ID3cf")
    dj = AiDjService(
        {"gemini": gemini, "cloudflare": cloudflare}, device_enabled=True
    )
    clock = _FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock, rng=random.Random(17))
    room = service.create_room()
    service.handle_host_command(
        room,
        HostCommand(command="set_ai_dj_provider", ai_dj_provider="gemini"),
    )
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj_language", ai_dj_language="english")
    )
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    page = asyncio.run(service.guest_search(room, guest, "fallback", None))
    service.add_song(room, guest, page.results[0].video_id)

    # Gemini hits quota: temporary internal fallback uses Cloudflare while the
    # room's selected provider stays Gemini.
    dj._note_provider_error(
        "gemini", GeminiTtsError("quota exceeded", status_code=429)
    )

    async def generate_fallback() -> None:
        dj.ensure_room(room)
        tasks = list(dj._tasks.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(generate_fallback())
    assert room.settings.ai_dj_provider == "gemini"
    assert room.settings.ai_dj_enabled is True
    assert room.dj_announcement is not None
    assert room.dj_announcement.audio_format == "mp3"
    assert cloudflare.calls and cloudflare.calls[-1]["phase"] == "INTRO"
    assert gemini.calls == []

    # Both online providers exhausted: stop AI DJ and never use Device as a
    # fallback even though Device is configured and available.
    dj._note_provider_error(
        "cloudflare", CloudflareTtsError("quota exceeded", status_code=429)
    )
    dj.ensure_room(room)
    assert room.settings.ai_dj_enabled is False
    assert room.settings.ai_dj_provider == "gemini"
    assert room.dj_announcement is None
    assert dj.provider_available("device") is True
    assert dj.resolve_synthesizer("device", "english") == (None, None)

    # Once Gemini's block expires, the unchanged setting resolves Gemini again.
    dj._provider_blocked_until["gemini"] = time.monotonic() - 1
    provider_id, synth = dj.resolve_synthesizer("gemini", "english")
    assert provider_id == "gemini" and synth is gemini


def test_ai_dj_taglish_gemini_exhausted_stops_without_cloudflare():
    gemini = FakeSynthesizer(b"RIFFgemini")
    cloudflare = FakeSynthesizer(b"ID3cf")
    dj = AiDjService(
        {"gemini": gemini, "cloudflare": cloudflare}, device_enabled=True
    )
    clock = _FakeClock()
    service = RoomService(FakeSearchProvider(), clock=clock, rng=random.Random(19))
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj_provider", ai_dj_provider="gemini")
    )
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj_language", ai_dj_language="taglish")
    )
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    page = asyncio.run(service.guest_search(room, guest, "taglish", None))
    service.add_song(room, guest, page.results[0].video_id)

    dj._note_provider_error(
        "gemini", GeminiTtsError("quota exceeded", status_code=429)
    )
    dj.ensure_room(room)
    assert room.settings.ai_dj_enabled is False
    assert room.settings.ai_dj_provider == "gemini"
    assert room.dj_announcement is None
    assert cloudflare.calls == []
    assert gemini.calls == []


def test_ai_dj_quota_state_exposed_in_host_capabilities(ai_dj_env):
    client, _synth, app = ai_dj_env
    code, pin, _tv_token, _guest_token = _setup_room(client)
    app.state.ai_dj._note_provider_error(
        "gemini", CloudflareTtsError("quota exceeded", status_code=429)
    )
    host = client.get(
        f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
    ).json()
    providers = {
        provider["id"]: provider
        for provider in host["ai_dj_capabilities"]["providers"]
    }
    assert providers["gemini"]["available"] is False
    assert providers["gemini"]["quota_blocked"] is True
    assert providers["device"]["available"] is True
    assert providers["device"]["quota_blocked"] is False
    assert host["ai_dj_available"] is True
    assert providers["device"]["genders"] == ["female"]


def test_ai_dj_phase_modes_device_announcements(ai_dj_env):
    client, _synth, app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "device"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "countdown"}
        ).status_code
        == 200
    )
    result = _add_song(client, code, guest_token)
    intro = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    assert intro["phase"] == "INTRO"
    assert intro["audio_format"] == "device"

    assert (
        _host_command(client, code, pin, {"command": "continue"}).status_code == 200
    )
    room = app.state.service.rooms[code]
    app.state.service.on_player_ended(room, result["video_id"])
    assert room.phase == "SCORE"
    time.sleep(0.4)
    assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None

    # Enabling score announcements while already in SCORE produces one.
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "score"}
        ).status_code
        == 200
    )
    score = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    assert score["phase"] == "SCORE"
    assert score["audio_format"] == "device"


def test_ai_dj_score_only_skips_countdown_announcement_and_prewarm(tmp_path):
    synth = FakeSynthesizer()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"gemini": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_phases", "ai_dj_phases": "score"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)

        # Add a second song so countdown prewarm would normally be eligible.
        second_search = client.get(
            f"/api/rooms/{code}/host/search?q=second&mode=karaoke",
            headers={"X-Host-Pin": pin},
        ).json()
        assert (
            client.post(
                f"/api/rooms/{code}/host/queue",
                json={"video_id": second_search["results"][0]["video_id"]},
                headers={"X-Host-Pin": pin},
            ).status_code
            == 200
        )

        time.sleep(0.4)
        assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None
        assert synth.calls == []

        assert (
            _host_command(client, code, pin, {"command": "continue"}).status_code == 200
        )
        room = app.state.service.rooms[code]
        room.playback_position_ms = max(0, room.playback_duration_ms - 20_000)

        score_call = _wait_for(
            lambda: next((call for call in synth.calls if call["phase"] == "SCORE"), None)
        )
        assert score_call["phase"] == "SCORE"
        assert all(call["phase"] != "NEXT" for call in synth.calls)
        assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None


def test_ai_dj_auto_english_falls_back_to_gemini(ai_dj_env):
    client, synth, _app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "auto"}
        ).status_code
        == 200
    )
    assert (
        _host_command(
            client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
        ).status_code
        == 200
    )
    _set_ai_dj(client, code, pin, True)
    _add_song(client, code, guest_token)
    announcement = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    assert announcement["phase"] == "INTRO"
    assert announcement["audio_format"] == "wav"
    assert "Alice" in announcement["text"]
    assert synth.calls[-1]["phase"] == "INTRO"
    assert synth.calls[-1]["language"] == "english"


def test_ai_dj_cloudflare_routing_language_rules_and_mp3(tmp_path):
    gemini = FakeSynthesizer(b"RIFFgemini-wav-data")
    cloudflare = FakeSynthesizer(b"ID3cloudflare-mp3-data")
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"gemini": gemini, "cloudflare": cloudflare},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        host = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
        ).json()
        providers = {
            provider["id"]: provider
            for provider in host["ai_dj_capabilities"]["providers"]
        }
        assert providers["gemini"]["available"] is True
        assert providers["cloudflare"]["available"] is True

        settings = host["room"]["settings"]
        assert settings["ai_dj_provider"] == "fish"
        assert settings["ai_dj_language"] == "taglish"
        assert settings["ai_dj_gender"] == "female"
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_style", "ai_dj_style": "sarcastic"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "auto"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        result = _add_song(client, code, guest_token)

        # Auto + English + female -> Cloudflare MP3.
        first = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert first["phase"] == "INTRO"
        assert first["audio_format"] == "mp3"
        intro_cloudflare = [
            call for call in cloudflare.calls if call["phase"] == "INTRO"
        ]
        assert len(intro_cloudflare) == 1
        assert intro_cloudflare[0]["language"] == "english"
        assert intro_cloudflare[0]["style"] == "sarcastic"
        assert intro_cloudflare[0]["gender"] == "female"
        assert first["text"] == intro_cloudflare[0]["text"]
        assert "Alice" in first["text"]
        assert gemini.calls == []
        mp3 = client.get(
            f"/api/rooms/{code}/dj/{first['id']}.mp3",
            headers={"X-TV-Token": tv_token},
        )
        assert mp3.status_code == 200
        assert mp3.headers["content-type"].startswith("audio/mpeg")
        assert mp3.content == b"ID3cloudflare-mp3-data"
        assert (
            client.get(
                f"/api/rooms/{code}/dj/{first['id']}.wav",
                headers={"X-TV-Token": tv_token},
            ).status_code
            == 404
        )

        # Explicit Gemini + English -> Gemini WAV with the male voice.
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_gender", "ai_dj_gender": "male"},
            ).status_code
            == 200
        )
        second = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "INTRO"
            and a["audio_format"] == "wav"
            and a
        )
        assert any(
            call["phase"] == "INTRO"
            and call["language"] == "english"
            and call["gender"] == "male"
            for call in gemini.calls
        )
        wav = client.get(
            f"/api/rooms/{code}/dj/{second['id']}.wav",
            headers={"X-TV-Token": tv_token},
        )
        assert wav.status_code == 200
        assert wav.headers["content-type"].startswith("audio/wav")
        assert wav.content == b"RIFFgemini-wav-data"
        assert (
            client.get(
                f"/api/rooms/{code}/dj/{second['id']}.mp3",
                headers={"X-TV-Token": tv_token},
            ).status_code
            == 404
        )

        # Auto + Taglish -> Gemini WAV.
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_provider", "ai_dj_provider": "auto"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_language", "ai_dj_language": "taglish"},
            ).status_code
            == 200
        )
        room = app.state.service.rooms[code]
        taglish_style = resolve_ai_dj_style(room, "INTRO", room.now_playing)
        expected_taglish = build_announcement_text(
            "INTRO",
            result["title"],
            "Alice",
            None,
            language="taglish",
            style=taglish_style,
        )
        taglish_announcement = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "INTRO"
            and a["audio_format"] == "wav"
            and a["text"] == expected_taglish
            and a
        )
        assert taglish_announcement["text"] == expected_taglish
        assert any(
            call["phase"] == "INTRO"
            and call["language"] == "taglish"
            and call["gender"] == "male"
            for call in gemini.calls
        )

        # Explicit Cloudflare rejects Taglish; switching to Gemini allows it.
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_provider", "ai_dj_provider": "cloudflare"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_language", "ai_dj_language": "taglish"},
            ).status_code
            == 400
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_language", "ai_dj_language": "taglish"},
            ).status_code
            == 200
        )

        # Style + gender + provider are forwarded to the selected provider.
        cloudflare.calls.clear()
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_style", "ai_dj_style": "roast"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_gender", "ai_dj_gender": "female"}
            ).status_code
            == 200
        )
        switched = _host_command(
            client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "cloudflare"}
        )
        assert switched.status_code == 200
        assert switched.json()["settings"]["ai_dj_provider"] == "cloudflare"
        assert switched.json()["settings"]["ai_dj_language"] == "english"
        fourth = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "INTRO"
            and a["audio_format"] == "mp3"
            and a["id"] != second["id"]
            and a
        )
        expected_text = build_announcement_text(
            "INTRO",
            result["title"],
            "Alice",
            None,
            language="english",
            style="roast",
        )
        assert fourth["text"] == expected_text
        assert any(
            call["phase"] == "INTRO"
            and call["language"] == "english"
            and call["style"] == "roast"
            and call["gender"] == "female"
            and call["text"] == expected_text
            for call in cloudflare.calls
        )


def test_ai_dj_score_preassigned_hidden_and_prewarmed(tmp_path):
    synth = FakeSynthesizer()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"gemini": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "auto"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        result = _add_song(client, code, guest_token)
        room = app.state.service.rooms[code]
        planned = room.planned_score
        assert planned is not None

        # The score is assigned at song start but hidden from every snapshot.
        guest_snapshot = client.get(
            f"/api/rooms/{code}", headers={"X-Guest-Token": guest_token}
        ).json()
        host_state = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
        ).json()
        tv_state = _tv_state(client, code, tv_token)
        assert guest_snapshot["score"] is None
        assert host_state["room"]["score"] is None
        assert tv_state["room"]["score"] is None
        assert "planned_score" not in host_state["room"]
        assert "planned_score" not in tv_state["room"]

        first = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert first["phase"] == "INTRO"

        assert (
            _host_command(client, code, pin, {"command": "continue"}).status_code == 200
        )
        assert room.phase == "PLAYBACK"
        assert room.planned_score == planned
        assert _tv_state(client, code, tv_token)["room"]["dj_announcement"] is None

        # Nothing is prewarmed early in playback.
        time.sleep(0.35)
        assert [call for call in synth.calls if call["phase"] == "SCORE"] == []
        room.playback_position_ms = max(0, room.playback_duration_ms - 20_000)

        score_style = resolve_ai_dj_style(room, "SCORE", room.now_playing)
        expected_score_text = build_announcement_text(
            "SCORE",
            result["title"],
            "Alice",
            planned,
            language="english",
            style=score_style,
        )
        provider_id, synth_obj = app.state.ai_dj.resolve_synthesizer("auto", "english")
        assert provider_id == "gemini" and synth_obj is synth
        score_clip_id = app.state.ai_dj._clip_id(
            expected_score_text,
            "SCORE",
            provider_id,
            synth_obj,
            "english",
            score_style,
            "female",
        )
        _wait_for(lambda: app.state.ai_dj.get_clip(score_clip_id) is not None)
        assert any(
            call["phase"] == "SCORE"
            and call["style"] == score_style
            and call["text"] == expected_score_text
            for call in synth.calls
        )

        calls_before_end = len(synth.calls)
        app.state.service.on_player_ended(room, result["video_id"])
        assert room.phase == "SCORE"
        assert room.score == planned
        assert room.planned_score is None
        score_announcement = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "SCORE"
            and a
        )
        assert score_announcement["id"] == score_clip_id
        assert score_announcement["text"] == expected_score_text
        assert len(synth.calls) == calls_before_end


def test_ai_dj_next_prewarm_uses_same_random_style_as_announcement(tmp_path):
    synth = FakeSynthesizer()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"gemini": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_provider", "ai_dj_provider": "gemini"}
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client, code, pin, {"command": "set_ai_dj_language", "ai_dj_language": "english"}
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)
        first = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert first["phase"] == "INTRO"

        second_search = client.get(
            f"/api/rooms/{code}/host/search?q=second&mode=karaoke",
            headers={"X-Host-Pin": pin},
        ).json()
        assert (
            client.post(
                f"/api/rooms/{code}/host/queue",
                json={"video_id": second_search["results"][0]["video_id"]},
                headers={"X-Host-Pin": pin},
            ).status_code
            == 200
        )
        assert (
            _host_command(client, code, pin, {"command": "continue"}).status_code == 200
        )
        room = app.state.service.rooms[code]
        upcoming = room.queue[0]
        next_style = resolve_ai_dj_style(room, "NEXT", upcoming)
        next_text = build_announcement_text(
            "NEXT",
            upcoming.title,
            upcoming.added_by,
            None,
            language="english",
            style=next_style,
            sequence=upcoming.added_order,
        )
        provider_id, synth_obj = app.state.ai_dj.resolve_synthesizer("gemini", "english")
        assert provider_id == "gemini" and synth_obj is synth
        next_clip_id = app.state.ai_dj._clip_id(
            next_text,
            "NEXT",
            provider_id,
            synth_obj,
            "english",
            next_style,
            "female",
        )
        room.playback_position_ms = max(0, room.playback_duration_ms - 20_000)
        _wait_for(lambda: app.state.ai_dj.get_clip(next_clip_id) is not None)
        assert sum(1 for call in synth.calls if call["phase"] == "NEXT") == 1
        assert any(
            call["phase"] == "NEXT"
            and call["style"] == next_style
            and call["text"] == next_text
            for call in synth.calls
        )

        app.state.service._advance(room, app.state.service._clock(), "NEXT")
        assert room.phase == "NEXT"
        assert room.now_playing is not None and room.now_playing.id == upcoming.id
        announcement = _wait_for(
            lambda: (a := _tv_state(client, code, tv_token)["room"]["dj_announcement"])
            and a["phase"] == "NEXT"
            and a
        )
        assert announcement["id"] == next_clip_id
        assert announcement["text"] == next_text
        assert sum(1 for call in synth.calls if call["phase"] == "NEXT") == 1


def test_ai_dj_planned_score_resets_on_skip_and_stop():
    service = RoomService(FakeSearchProvider(), clock=_FakeClock(), rng=random.Random(5))
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    scores = iter([91, 42, 77])
    service._generate_score = lambda: next(scores)
    first_page = asyncio.run(service.guest_search(room, guest, "alpha", None))
    second_page = asyncio.run(service.guest_search(room, guest, "beta", None))
    first_song = service.add_song(room, guest, first_page.results[0].video_id)
    service.add_song(room, guest, second_page.results[0].video_id)
    assert room.now_playing is not None and room.now_playing.id == first_song.id
    assert room.planned_score == 91
    assert room.score is None

    service.handle_host_command(room, HostCommand(command="skip"))
    assert room.phase == "INTRO"
    assert room.planned_score == 42
    assert room.score is None

    service.handle_host_command(room, HostCommand(command="stop"))
    assert room.phase == "IDLE"
    assert room.planned_score is None
    assert room.score is None


def test_build_announcement_text_languages_and_styles():
    for language in ("taglish", "english"):
        for style in ("sarcastic", "hype", "chill", "roast"):
            intro = build_announcement_text(
                "INTRO",
                "Tyla - IS IT (Official Video)",
                "Alex",
                None,
                language=language,
                style=style,
            )
            assert "Alex" in intro
            assert "Tyla - IS IT" in intro
            assert "Official Video" not in intro
            for score in (20, 70, 95):
                line = build_announcement_text(
                    "SCORE",
                    "Song",
                    "Maya",
                    score,
                    language=language,
                    style=style,
                )
                assert "Maya" not in line
                assert not re.search(r"\b(points?|stars?)\b", line, re.IGNORECASE)
                assert not any(ch.isdigit() for ch in line)
                assert "{" not in line
                assert "Song" not in line


def test_announcement_template_packs_cover_languages_and_styles():
    total_lines = 0
    for language in ("taglish", "english"):
        for style in ("sarcastic", "hype", "chill", "roast"):
            countdown = ai_dj.COUNTDOWN_LINES[language][style]
            assert len(countdown) >= 8
            assert len(set(countdown)) == len(countdown)
            for line in countdown:
                assert "{name}" in line and "{title}" in line
                assert "…" not in line and "—" not in line
                assert line.endswith((".", "!", "?"))
                rendered = line.format(name="Alex", title="Tyla - IS IT")
                assert "Alex" in rendered and "Tyla - IS IT" in rendered
            total_lines += len(countdown)
            tiers = ai_dj.SCORE_LINES[language][style]
            assert set(tiers) == {"high", "mid", "low"}
            for tier in ("high", "mid", "low"):
                lines = tiers[tier]
                assert len(lines) >= 5
                assert len(set(lines)) == len(lines)
                for line in lines:
                    assert "{" not in line and "}" not in line
                    assert not re.search(r"\b(points?|stars?)\b", line, re.IGNORECASE)
                    assert not any(ch.isdigit() for ch in line)
                    assert "Maya" not in line
                    assert "…" not in line and "—" not in line
                    assert line.endswith((".", "!", "?"))
                    rendered = line
                    assert "Maya" not in rendered
                total_lines += len(lines)
    assert total_lines >= 184
    for style in ("sarcastic", "hype", "chill", "roast"):
        assert set(ai_dj.COUNTDOWN_LINES["taglish"][style]) != set(
            ai_dj.COUNTDOWN_LINES["english"][style]
        )
        assert ai_dj.SCORE_LINES["taglish"][style] != ai_dj.SCORE_LINES["english"][style]


def test_taglish_countdown_lines_follow_tts_word_limit():
    for style in ("sarcastic", "hype", "chill", "roast"):
        for line in ai_dj.COUNTDOWN_LINES["taglish"][style]:
            assert "[[" in line
            clean_line = ai_dj._normalize_spoken_punctuation(
                ai_dj._render_inline_tags(line.format(name="Maya", title="Song"), None)
            )
            word_count = len(clean_line.split())
            assert 15 <= word_count <= 25, (style, word_count, clean_line)
            assert "[[" not in clean_line and "]]" not in clean_line
            assert "<" not in clean_line and ">" not in clean_line


def test_taglish_score_lines_follow_tts_word_limit():
    for style in ("sarcastic", "hype", "chill", "roast"):
        for tier in ("high", "mid", "low"):
            for line in ai_dj.SCORE_LINES["taglish"][style][tier]:
                assert "[[" in line
                clean_line = ai_dj._normalize_spoken_punctuation(
                    ai_dj._render_inline_tags(line, None)
                )
                word_count = len(clean_line.split())
                assert 15 <= word_count <= 25, (style, tier, word_count, clean_line)
                assert "[[" not in clean_line and "]]" not in clean_line
                assert "<" not in clean_line and ">" not in clean_line


def test_inline_tags_render_only_for_fish_and_gemini():
    raw = (
        "Hello [[chuckle]] world [[emphasis:talaga]]! "
        "[[sigh]] [[short-pause]] [[long-pause]] [[gasp]] [[laugh]]"
    )
    assert ai_dj._render_inline_tags(raw, "fish") == (
        "Hello [chuckling] world <emphasis>talaga</emphasis>! "
        "[sighing] [break] [long-break] [gasping] [laughing]"
    )
    assert ai_dj._render_inline_tags(raw, "gemini") == (
        "Hello <chuckle> world TALAGA! "
        "<sigh> <short pause> <long pause> <gasp> <laugh>"
    )
    for provider in ("edge", "cloudflare", "device", "auto", None):
        clean = ai_dj._normalize_spoken_punctuation(
            ai_dj._render_inline_tags(raw, provider)
        )
        assert clean == "Hello world talaga!"
    assert ai_dj.GEMINI_INLINE_TAG_MAP == {
        "chuckle": "<chuckle>",
        "laugh": "<laugh>",
        "sigh": "<sigh>",
        "gasp": "<gasp>",
        "short-pause": "<short pause>",
        "long-pause": "<long pause>",
    }
    assert FishTtsSynthesizer.synthesis_timeout_seconds == 30.0
    assert FishTtsSynthesizer.synthesis_timeout_seconds > ai_dj.SYNTH_TIMEOUT_SECONDS
    assert DJ_GENERATION_WAIT_MAX_SECONDS > FishTtsSynthesizer.synthesis_timeout_seconds
    assert ai_dj._render_inline_tags("a [[unknown-tag]] b", "fish") == "a  b"
    assert ai_dj._render_inline_tags("a [[emphasis:]] b", "gemini") == "a  b"


def test_provider_word_overrides_apply_only_to_fish_and_gemini():
    koro_sequence = next(
        sequence
        for sequence in range(
            len(ai_dj.COUNTDOWN_LINES["taglish"]["sarcastic"])
        )
        if "koro"
        in build_announcement_text(
            "INTRO",
            "Tyla - IS IT",
            "Alex",
            None,
            language="taglish",
            style="sarcastic",
            sequence=sequence,
        )
    )
    clean_koro = build_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="sarcastic",
        sequence=koro_sequence,
    )
    assert "koro" in clean_koro
    for provider in ("fish", "gemini"):
        tagged = build_provider_announcement_text(
            "INTRO",
            "Tyla - IS IT",
            "Alex",
            None,
            language="taglish",
            style="sarcastic",
            sequence=koro_sequence,
            provider=provider,
        )
        assert "chorus" in tagged
        assert "koro" not in tagged.lower()
    for provider in ("edge", "cloudflare", "device", "auto", None):
        assert (
            build_provider_announcement_text(
                "INTRO",
                "Tyla - IS IT",
                "Alex",
                None,
                language="taglish",
                style="sarcastic",
                sequence=koro_sequence,
                provider=provider,
            )
            == clean_koro
        )

    talent_sequence = next(
        sequence
        for sequence in range(
            len(ai_dj.SCORE_LINES["taglish"]["sarcastic"]["high"])
        )
        if "<emphasis>talent</emphasis>"
        in build_provider_announcement_text(
            "SCORE",
            "Same Song",
            "Maya",
            95,
            language="taglish",
            style="sarcastic",
            sequence=sequence,
            provider="fish",
        )
    )
    clean_talent = build_announcement_text(
        "SCORE",
        "Same Song",
        "Maya",
        95,
        language="taglish",
        style="sarcastic",
        sequence=talent_sequence,
    )
    assert "talento" in clean_talent
    fish_talent = build_provider_announcement_text(
        "SCORE",
        "Same Song",
        "Maya",
        95,
        language="taglish",
        style="sarcastic",
        sequence=talent_sequence,
        provider="fish",
    )
    gemini_talent = build_provider_announcement_text(
        "SCORE",
        "Same Song",
        "Maya",
        95,
        language="taglish",
        style="sarcastic",
        sequence=talent_sequence,
        provider="gemini",
    )
    assert "<emphasis>talent</emphasis>" in fish_talent
    assert "talento" not in fish_talent.lower()
    assert "TALENT" in gemini_talent
    assert "talento" not in gemini_talent.lower()
    for provider in ("edge", "cloudflare", "device", "auto", None):
        assert (
            build_provider_announcement_text(
                "SCORE",
                "Same Song",
                "Maya",
                95,
                language="taglish",
                style="sarcastic",
                sequence=talent_sequence,
                provider=provider,
            )
            == clean_talent
        )


def test_build_provider_announcement_text_renders_tags_per_provider():
    clean = build_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="sarcastic",
        sequence=0,
    )
    assert "Pakinggan natin" in clean
    fish_text = build_provider_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="sarcastic",
        sequence=0,
        provider="fish",
    )
    gemini_text = build_provider_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="sarcastic",
        sequence=0,
        provider="gemini",
    )
    assert "[chuckling]" in fish_text
    assert "<chuckle>" in gemini_text
    assert "[[" not in fish_text and "[[" not in gemini_text
    for provider in ("edge", "cloudflare", "device", "auto", None):
        assert (
            build_provider_announcement_text(
                "INTRO",
                "Tyla - IS IT",
                "Alex",
                None,
                language="taglish",
                style="sarcastic",
                sequence=0,
                provider=provider,
            )
            == clean
        )
    # Explicit emphasis maps to scoped Fish tags and CAPS for Gemini.
    emphasis_sequence = next(
        sequence
        for sequence in range(len(ai_dj.COUNTDOWN_LINES["taglish"]["hype"]))
        if "Todo-birit"
        in build_announcement_text(
            "INTRO",
            "Tyla - IS IT",
            "Alex",
            None,
            language="taglish",
            style="hype",
            sequence=sequence,
        )
    )
    fish_emphasis = build_provider_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="hype",
        sequence=emphasis_sequence,
        provider="fish",
    )
    gemini_emphasis = build_provider_announcement_text(
        "INTRO",
        "Tyla - IS IT",
        "Alex",
        None,
        language="taglish",
        style="hype",
        sequence=emphasis_sequence,
        provider="gemini",
    )
    assert "<emphasis>Todo-birit</emphasis>" in fish_emphasis
    assert "TODO-BIRIT" in gemini_emphasis


def test_announcement_text_normalizes_nonstandard_pause_punctuation():
    text = ai_dj._normalize_spoken_punctuation(
        "This should be interesting… good luck — mostly."
    )
    assert text == "This should be interesting. good luck, mostly."
    assert "…" not in text and "—" not in text


def test_announcement_text_rotates_with_sequence():
    for language in ("taglish", "english"):
        for style in ("sarcastic", "hype", "chill", "roast"):
            countdown_lines = ai_dj.COUNTDOWN_LINES[language][style]
            countdown = [
                build_announcement_text(
                    "INTRO",
                    "Same Song",
                    "Alex",
                    None,
                    language=language,
                    style=style,
                    sequence=index,
                )
                for index in range(len(countdown_lines))
            ]
            assert len(set(countdown)) == len(countdown_lines)
            assert countdown[0] != countdown[1]
            assert (
                build_announcement_text(
                    "INTRO",
                    "Same Song",
                    "Alex",
                    None,
                    language=language,
                    style=style,
                    sequence=len(countdown_lines),
                )
                == countdown[0]
            )
            for score, tier in ((95, "high"), (70, "mid"), (20, "low")):
                score_lines = ai_dj.SCORE_LINES[language][style][tier]
                rendered = {
                    build_announcement_text(
                        "SCORE",
                        "Same Song",
                        "Alex",
                        score,
                        language=language,
                        style=style,
                        sequence=index,
                    )
                    for index in range(len(score_lines))
                }
                assert len(rendered) == len(score_lines)


def test_ai_dj_service_uses_song_added_order_sequence():
    service = RoomService(FakeSearchProvider(), clock=_FakeClock(), rng=random.Random(13))
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj_provider", ai_dj_provider="device")
    )
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    first_page = asyncio.run(service.guest_search(room, guest, "alpha", None))
    second_page = asyncio.run(service.guest_search(room, guest, "beta", None))
    service.add_song(room, guest, first_page.results[0].video_id)
    second = service.add_song(room, guest, second_page.results[0].video_id)
    assert second.added_order == 1

    dj = AiDjService({}, device_enabled=True)
    dj.ensure_room(room)
    assert room.dj_announcement is not None

    service.handle_host_command(room, HostCommand(command="stop"))
    service.handle_host_command(room, HostCommand(command="play"))
    assert room.phase == "INTRO"
    assert room.now_playing is not None and room.now_playing.id == second.id
    dj.ensure_room(room)
    assert room.dj_announcement is not None
    resolved_style = resolve_ai_dj_style(room, room.phase, second)
    expected = build_announcement_text(
        "INTRO",
        second.title,
        second.added_by,
        None,
        language=room.settings.ai_dj_language,
        style=resolved_style,
        sequence=second.added_order,
    )
    without_sequence = build_announcement_text(
        "INTRO",
        second.title,
        second.added_by,
        None,
        language=room.settings.ai_dj_language,
        style=resolved_style,
    )
    assert expected != without_sequence
    assert room.dj_announcement.text == expected


def test_gemini_tts_voice_mapping_and_persona_metadata():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.read().decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "audio/wav",
                                        "data": base64.b64encode(b"RIFFgemini-audio").decode(
                                            "ascii"
                                        ),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = GeminiTtsSynthesizer(api_key="test-key", client=client)
            await synth.synthesize(
                "Hello",
                phase="INTRO",
                language="english",
                style="hype",
                gender="male",
            )
            await synth.synthesize(
                "Roast",
                phase="SCORE",
                language="english",
                style="roast",
                gender="female",
            )

    asyncio.run(run())
    assert len(captured) == 2
    first_part = captured[0]["contents"][0]["parts"][0]
    first_voice = captured[0]["generationConfig"]["speechConfig"]["voiceConfig"][
        "prebuiltVoiceConfig"
    ]["voiceName"]
    assert first_voice == "Puck"
    assert first_part["text"] == "Hello"
    first_style = first_part["speechMetadata"]["style"]
    assert "arena stadium hype MC" in first_style
    assert "high-energy" in first_style
    assert "natural English" in first_style
    assert "male host voice" in first_style
    assert "next-singer introduction" in first_style

    second_part = captured[1]["contents"][0]["parts"][0]
    second_voice = captured[1]["generationConfig"]["speechConfig"]["voiceConfig"][
        "prebuiltVoiceConfig"
    ]["voiceName"]
    assert second_voice == "Aoede"
    assert second_part["text"] == "Roast"
    second_style = second_part["speechMetadata"]["style"]
    assert "savage" in second_style
    assert "female host voice" in second_style
    assert "score reaction" in second_style

    synth = GeminiTtsSynthesizer(api_key="test-key")
    assert synth._voice_name("hype", "female") == "Laomedeia"
    assert synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="male"
    ) != synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="female"
    )
    assert synth.cache_identity(
        phase="INTRO", language="taglish", style="sarcastic", gender="female"
    ) == "gemini:gemini-3.8-flash-tts:Kore:taglish:sarcastic:female:INTRO"


def test_cloudflare_tts_provider_request_speakers_and_mp3():
    captured: dict[str, object] = {}
    mp3 = b"ID3cloudflare-mp3-data"

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["json"] = json.loads(request.read().decode("utf-8"))
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = CloudflareTtsSynthesizer(
                account_id="acct-1", api_token="cf-token", client=client
            )
            return await synth.synthesize(
                "Hello everyone",
                phase="INTRO",
                language="english",
                style="hype",
                gender="male",
            )

    audio = asyncio.run(run())
    assert audio == mp3
    assert captured["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/acct-1/ai/run/"
        "@cf/deepgram/aura-2-en"
    )
    assert captured["auth"] == "Bearer cf-token"
    assert captured["json"] == {
        "text": "Hello everyone",
        "speaker": "atlas",
        "encoding": "mp3",
    }

    synth = CloudflareTtsSynthesizer(account_id="acct", api_token="tok")
    assert "asteria:english:sarcastic:female:INTRO" in synth.cache_identity(
        phase="INTRO", language="english", style="sarcastic", gender="female"
    )
    assert "orion:english:roast:male:SCORE" in synth.cache_identity(
        phase="SCORE", language="english", style="roast", gender="male"
    )
    assert "atlas:english:hype:male:INTRO" in synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="male"
    )
    assert "aurora:english:hype:female:INTRO" in synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="female"
    )
    assert synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="male"
    ) != synth.cache_identity(
        phase="INTRO", language="english", style="hype", gender="female"
    )


def test_cloudflare_tts_provider_decodes_json_audio_and_surfaces_errors(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    raw = b"ID3json-cloudflare-audio"

    def json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"result": {"audio": base64.b64encode(raw).decode("ascii")}}
        )

    async def run_json() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(json_handler)
        ) as client:
            synth = CloudflareTtsSynthesizer(
                account_id="acct", api_token="tok", client=client
            )
            return await synth.synthesize("Hi", language="english")

    assert asyncio.run(run_json()) == raw

    def error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"errors": [{"message": "unauthorized"}]})

    async def run_error() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(error_handler)
        ) as client:
            synth = CloudflareTtsSynthesizer(
                account_id="acct", api_token="tok", client=client
            )
            await synth.synthesize("Hi", language="english")

    with pytest.raises(CloudflareTtsError) as exc:
        asyncio.run(run_error())
    assert exc.value.status_code == 401

    async def run_missing() -> None:
        synth = CloudflareTtsSynthesizer(account_id="", api_token="")
        await synth.synthesize("Hi", language="english")

    with pytest.raises(CloudflareTtsError):
        asyncio.run(run_missing())


def test_default_synthesizers_cloudflare_and_partial_service(monkeypatch):
    monkeypatch.delenv("AI_DJ_ENABLED", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("EDGE_TTS_ENABLED", "0")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")

    assert ai_dj.ai_dj_available() is True
    synthesizers = ai_dj.default_synthesizers()
    assert set(synthesizers) == {"cloudflare"}
    assert isinstance(synthesizers["cloudflare"], CloudflareTtsSynthesizer)
    assert isinstance(ai_dj.default_synthesizer(), CloudflareTtsSynthesizer)

    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    assert set(ai_dj.default_synthesizers()) == {"gemini", "cloudflare"}
    monkeypatch.setenv("AI_DJ_ENABLED", "false")
    assert ai_dj.default_synthesizers() == {}
    assert ai_dj.ai_dj_available() is False

    cloudflare = FakeSynthesizer(b"ID3cf-audio")
    service = AiDjService({"cloudflare": cloudflare})
    capabilities = service.capabilities()
    by_id = {provider.id: provider for provider in capabilities.providers}
    assert by_id["gemini"].available is False
    assert by_id["cloudflare"].available is True
    assert by_id["device"].available is False
    assert service.resolve_synthesizer("auto", "taglish") == (None, None)
    assert service.resolve_synthesizer("gemini", "english") == (
        "cloudflare",
        cloudflare,
    )
    assert service.resolve_synthesizer("cloudflare", "taglish") == (None, None)
    provider_id, resolved = service.resolve_synthesizer("auto", "english")
    assert provider_id == "cloudflare"
    assert resolved is cloudflare


def test_edge_tts_provider_voices_style_and_caching(monkeypatch):
    calls = []
    mp3 = b"\xff\xf3edge-mp3-data"

    class FakeCommunicate:
        def __init__(self, text, voice, *, rate="+0%", pitch="+0Hz"):
            calls.append(
                {
                    "text": text,
                    "voice": voice,
                    "rate": rate,
                    "pitch": pitch,
                }
            )

        async def stream(self):
            yield {"type": "audio", "data": mp3}
            yield {"type": "SentenceBoundary", "data": b"{}"}

    monkeypatch.setattr(
        ai_dj, "edge_tts", SimpleNamespace(Communicate=FakeCommunicate)
    )
    synth = EdgeTtsSynthesizer()

    assert (
        asyncio.run(
            synth.synthesize(
                "Hello Taglish",
                phase="INTRO",
                language="taglish",
                style="hype",
                gender="female",
            )
        )
        == mp3
    )
    asyncio.run(
        synth.synthesize(
            "Roast",
            phase="SCORE",
            language="taglish",
            style="roast",
            gender="male",
        )
    )
    asyncio.run(
        synth.synthesize(
            "Chill",
            phase="NEXT",
            language="english",
            style="chill",
            gender="female",
        )
    )
    asyncio.run(
        synth.synthesize(
            "Default",
            phase="INTRO",
            language="english",
            style="sarcastic",
            gender="male",
        )
    )
    assert calls == [
        {
            "text": "Hello Taglish",
            "voice": "fil-PH-BlessicaNeural",
            "rate": "+16%",
            "pitch": "-8Hz",
        },
        {
            "text": "Roast",
            "voice": "fil-PH-AngeloNeural",
            "rate": "+6%",
            "pitch": "-8Hz",
        },
        {
            "text": "Chill",
            "voice": "en-US-AvaMultilingualNeural",
            "rate": "-10%",
            "pitch": "-8Hz",
        },
        {
            "text": "Default",
            "voice": "en-US-AndrewMultilingualNeural",
            "rate": "-2%",
            "pitch": "-8Hz",
        },
    ]
    assert synth.cache_identity(
        phase="INTRO", language="taglish", style="hype", gender="female"
    ) == "edge:fil-PH-BlessicaNeural:taglish:hype:female:INTRO"
    assert synth.cache_identity(
        phase="INTRO", language="english", style="sarcastic", gender="female"
    ) == "edge:en-US-AvaMultilingualNeural:english:sarcastic:female:INTRO"
    assert synth.cache_identity(
        phase="INTRO", language="english", style="sarcastic", gender="male"
    ) == "edge:en-US-AndrewMultilingualNeural:english:sarcastic:male:INTRO"
    assert ai_dj.EDGE_TTS_OUTPUT_FORMAT == "audio-24khz-96kbitrate-mono-mp3"
    assert synth.cache_identity(
        phase="INTRO", language="taglish", style="hype", gender="male"
    ) != synth.cache_identity(
        phase="INTRO", language="taglish", style="hype", gender="female"
    )


def test_edge_tts_retries_transient_failure(monkeypatch):
    mp3 = b"\xff\xf3edge-mp3-data"
    attempts = {"count": 0}

    class FlakyCommunicate:
        def __init__(self, *_args, **_kwargs):
            pass

        async def stream(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("connection reset")
            yield {"type": "audio", "data": mp3}

    monkeypatch.setattr(
        ai_dj, "edge_tts", SimpleNamespace(Communicate=FlakyCommunicate)
    )
    monkeypatch.setattr(ai_dj, "EDGE_TTS_RETRY_DELAY_SECONDS", 0.0)
    synth = EdgeTtsSynthesizer()
    assert (
        asyncio.run(synth.synthesize("Hi", language="english")) == mp3
    )
    assert attempts["count"] == 2


def test_edge_tts_provider_errors_and_availability(monkeypatch):
    class FailingCommunicate:
        def __init__(self, *_args, **_kwargs):
            pass

        async def stream(self):
            raise RuntimeError("429 Too Many Requests")
            yield {}

    monkeypatch.setattr(
        ai_dj, "edge_tts", SimpleNamespace(Communicate=FailingCommunicate)
    )
    synth = EdgeTtsSynthesizer()
    with pytest.raises(EdgeTtsError) as exc:
        asyncio.run(synth.synthesize("Hi", language="english"))
    assert exc.value.status_code == 429

    class EmptyCommunicate(FailingCommunicate):
        async def stream(self):
            if False:
                yield {}

    monkeypatch.setattr(
        ai_dj, "edge_tts", SimpleNamespace(Communicate=EmptyCommunicate)
    )
    with pytest.raises(EdgeTtsError):
        asyncio.run(synth.synthesize("Hi", language="english"))

    for key in (
        "AI_DJ_ENABLED",
        "GEMINI_API_KEY",
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "EDGE_TTS_ENABLED",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(ai_dj, "edge_tts", SimpleNamespace())
    assert set(ai_dj.default_synthesizers()) == {"edge"}
    assert isinstance(ai_dj.default_synthesizer(), EdgeTtsSynthesizer)
    assert ai_dj.ai_dj_available() is True
    monkeypatch.setenv("EDGE_TTS_ENABLED", "false")
    assert ai_dj.default_synthesizers() == {}
    assert ai_dj.default_synthesizer() is None
    assert ai_dj.ai_dj_available() is False


def test_ai_dj_edge_provider_generates_mp3_clip(tmp_path):
    mp3 = b"\xff\xf3edge-mp3-data"
    synth = FakeSynthesizer(mp3)
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"edge": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        host = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
        ).json()
        providers = {
            provider["id"]: provider
            for provider in host["ai_dj_capabilities"]["providers"]
        }
        assert providers["edge"]["available"] is True
        assert providers["edge"]["label"] == "Edge TTS (Neural)"
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_provider", "ai_dj_provider": "edge"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_language", "ai_dj_language": "taglish"},
            ).status_code
            == 200
        )
        assert (
            _host_command(
                client,
                code,
                pin,
                {"command": "set_ai_dj_gender", "ai_dj_gender": "male"},
            ).status_code
            == 200
        )
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)
        announcement = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert announcement["phase"] == "INTRO"
        assert announcement["audio_format"] == "mp3"
        assert synth.calls[-1]["language"] == "taglish"
        assert synth.calls[-1]["gender"] == "male"

        clip = client.get(
            f"/api/rooms/{code}/dj/{announcement['id']}.mp3",
            headers={"X-TV-Token": tv_token},
        )
        assert clip.status_code == 200
        assert clip.headers["content-type"].startswith("audio/mpeg")
        assert clip.content == mp3
        assert (
            client.get(
                f"/api/rooms/{code}/dj/{announcement['id']}.wav",
                headers={"X-TV-Token": tv_token},
            ).status_code
            == 404
        )


def test_fish_tts_provider_request_style_and_cache_identity(monkeypatch):
    mp3 = b"ID3fish-mp3-data"
    calls: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "url": str(request.url),
                "auth": request.headers.get("authorization"),
                "model": request.headers.get("model"),
                "json": json.loads(request.read().decode("utf-8")),
            }
        )
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> tuple[FishTtsSynthesizer, list[bytes]]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key",
                model="s3-pro-free",
                voice_id="voice-123",
                client=client,
            )
            outputs = []
            for style in ai_dj.STYLES:
                outputs.append(
                    await synth.synthesize(
                        "Hello Taglish",
                        phase="INTRO",
                        language="taglish",
                        style=style,
                        gender="female",
                    )
                )
            return synth, outputs

    synth, outputs = asyncio.run(run())
    assert outputs == [mp3] * 4
    assert len(calls) == 4
    expected_directions = {
        "sarcastic": ("[sarcastic, playful, teasing] Hello Taglish", 1.0),
        "hype": ("[excited, energetic] Hello Taglish", 1.12),
        "chill": ("[calm, relaxed, friendly] Hello Taglish", 0.92),
        "roast": ("[sarcastic, confident, mocking] Hello Taglish", 1.02),
    }
    for call, style in zip(calls, ai_dj.STYLES):
        assert call["url"] == "https://api.fish.audio/v1/tts"
        assert call["auth"] == "Bearer fish-key"
        assert call["model"] == "s3-pro-free"
        body = call["json"]
        expected_text, expected_speed = expected_directions[style]
        assert body == {
            "text": expected_text,
            "format": "mp3",
            "mp3_bitrate": 128,
            "normalize": True,
            "prosody": {"speed": expected_speed, "volume": 0},
            "reference_id": "voice-123",
        }
    assert synth.cache_identity(
        phase="INTRO", language="taglish", style="hype", gender="female"
    ) == "fish:s3-pro-free:voice-123:taglish:hype:female:INTRO"

    monkeypatch.delenv("AI_DJ_FISH_VOICE_ID", raising=False)
    monkeypatch.delenv("AI_DJ_FISH_VOICE_ID_FEMALE", raising=False)
    monkeypatch.delenv("AI_DJ_FISH_VOICE_ID_MALE", raising=False)
    default_synth = FishTtsSynthesizer(api_key="fish-key")
    assert default_synth.model == "s3-pro-free"
    assert default_synth.voice_id == ""
    assert default_synth._voice_id_for("female") == "f46cadeb479e4a8bbd0a883ba8b61782"
    assert default_synth._voice_id_for("male") == "5e28d508502b4231aacbdb03f9c9291f"
    assert default_synth.cache_identity(
        phase="SCORE", language="taglish", style="roast", gender="male"
    ) == (
        "fish:s3-pro-free:5e28d508502b4231aacbdb03f9c9291f:"
        "taglish:roast:male:SCORE"
    )


def test_fish_tts_phase_aware_directions_and_scoped_emphasis():
    mp3 = b"ID3fish-mp3-data"
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.read().decode("utf-8")))
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key", model="s3-pro-free", client=client
            )
            await synth.synthesize(
                "Hello Taglish", phase="NEXT", language="taglish", style="sarcastic"
            )
            await synth.synthesize(
                "Grabe ang galing talaga!",
                phase="SCORE",
                language="taglish",
                style="hype",
            )
            await synth.synthesize(
                "Cool lang, ang galing talaga. Solid.",
                phase="SCORE",
                language="taglish",
                style="chill",
            )
            await synth.synthesize(
                "Solid. Relax lang at galing.",
                phase="SCORE",
                language="taglish",
                style="roast",
            )
            await synth.synthesize(
                "Aba, ayos ah!",
                phase="SCORE",
                language="taglish",
                style="sarcastic",
            )

    asyncio.run(run())
    texts = [str(payload["text"]) for payload in payloads]
    assert texts == [
        "[sarcastic, playful, teasing] Hello Taglish",
        "[excited, thrilled, celebratory] <emphasis>Grabe</emphasis> ang galing <emphasis>talaga</emphasis>!",
        "[calm, warm, satisfied] Cool lang, ang galing <emphasis>talaga</emphasis>. <emphasis>Solid</emphasis>.",
        "[sarcastic, mocking, amused] <emphasis>Solid</emphasis>. Relax lang at galing.",
        "[sarcastic, smug, amused] Aba, ayos ah!",
    ]
    assert payloads[1]["prosody"] == {"speed": 1.12, "volume": 0}
    assert payloads[1]["pronunciation_dictionary"] == [
        {"items": [dict(item) for item in ai_dj.FISH_PRONUNCIATION_ITEMS]}
    ]


def test_fish_tts_does_not_double_wrap_explicit_emphasis():
    mp3 = b"ID3fish-mp3-data"
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read().decode("utf-8"))
        sent.append(payload["text"])
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key", model="s3-pro-free", client=client
            )
            await synth.synthesize(
                "<emphasis>Grabe</emphasis> ang galing <emphasis>talaga</emphasis>!",
                phase="SCORE",
                language="taglish",
                style="hype",
            )

    asyncio.run(run())
    assert sent == [
        "[excited, thrilled, celebratory] <emphasis>Grabe</emphasis> ang galing <emphasis>talaga</emphasis>!"
    ]
    assert "<emphasis><emphasis>" not in sent[0]


def test_fish_tts_adds_galing_pronunciation_dictionary():
    mp3 = b"ID3fish-mp3-data"
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.read().decode("utf-8")))
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key", model="s3-pro-free", client=client
            )
            await synth.synthesize(
                "Cool lang, ang galing talaga.", language="taglish", style="chill"
            )
            await synth.synthesize(
                "Pwede pa galingan sa susunod.", language="taglish", style="chill"
            )

    asyncio.run(run())
    assert len(payloads) == 2
    dictionary = payloads[0]["pronunciation_dictionary"]
    assert dictionary == [
        {
            "items": [dict(item) for item in ai_dj.FISH_PRONUNCIATION_ITEMS]
        }
    ]
    items = dictionary[0]["items"]
    assert {
        "key": "ang galing",
        "value": "ang GA-ling",
        "type": "alias",
        "case_sensitive": False,
    } in items
    assert "pronunciation_dictionary" not in payloads[1]


def test_fish_tts_provider_uses_default_voice_and_retries_transient(monkeypatch):
    mp3 = b"\xff\xf3fish-mp3-data"
    calls: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.read().decode("utf-8")))
        if len(calls) == 1:
            return httpx.Response(503, json={"status": 503, "message": "busy"})
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key", model="s3-pro-free", client=client
            )
            return await synth.synthesize("Hi", style="chill")

    monkeypatch.setattr(ai_dj, "FISH_RETRY_DELAY_SECONDS", 0.0)
    assert asyncio.run(run()) == mp3
    assert len(calls) == 2
    assert calls[1]["reference_id"] == ai_dj.DEFAULT_FISH_VOICE_IDS["male"]


def test_fish_tts_provider_errors_and_availability(monkeypatch):
    attempts = {"count": 0}

    def error_handler(_request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        return httpx.Response(401, json={"status": 401, "message": "Invalid Token"})

    async def run_error() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(error_handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="bad-key", model="s3-pro-free", client=client
            )
            await synth.synthesize("Hi")

    monkeypatch.setattr(ai_dj, "FISH_RETRY_DELAY_SECONDS", 0.0)
    with pytest.raises(FishTtsError) as exc:
        asyncio.run(run_error())
    assert exc.value.status_code == 401
    assert attempts["count"] == 1
    assert "Invalid Token" in str(exc.value)

    monkeypatch.delenv("FISH_API_KEY", raising=False)
    synth = FishTtsSynthesizer()
    with pytest.raises(FishTtsError):
        asyncio.run(synth.synthesize("Hi"))

    monkeypatch.setenv("FISH_API_KEY", "fish-key")
    monkeypatch.setenv("AI_DJ_ENABLED", "1")
    monkeypatch.setenv("AI_DJ_FISH_MODEL", "s3-pro-free")
    monkeypatch.setenv("AI_DJ_FISH_VOICE_ID", "fish-voice")
    assert ai_dj._provider_configured("fish") is True
    synthesizers = ai_dj.default_synthesizers()
    assert isinstance(synthesizers["fish"], FishTtsSynthesizer)
    fish = synthesizers["fish"]
    assert isinstance(fish, FishTtsSynthesizer)
    assert fish.model == "s3-pro-free"
    assert fish.voice_id == "fish-voice"


def test_fish_tts_gender_specific_voice_ids():
    mp3 = b"ID3fish-mp3-data"
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.read().decode("utf-8")))
        return httpx.Response(
            200, content=mp3, headers={"content-type": "audio/mpeg"}
        )

    async def run() -> FishTtsSynthesizer:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = FishTtsSynthesizer(
                api_key="fish-key",
                model="s3-pro-free",
                voice_id="shared-voice",
                voice_id_female="female-voice",
                voice_id_male="male-voice",
                client=client,
            )
            await synth.synthesize("Hi", gender="female")
            await synth.synthesize("Hi", gender="male")
            return synth

    synth = asyncio.run(run())
    assert payloads[0]["reference_id"] == "female-voice"
    assert payloads[1]["reference_id"] == "male-voice"
    assert "female-voice" in synth.cache_identity(
        phase="INTRO", language="taglish", style="hype", gender="female"
    )
    assert "male-voice" in synth.cache_identity(
        phase="SCORE", language="taglish", style="roast", gender="male"
    )


def test_fish_tts_voice_env_precedence(monkeypatch):
    for name in (
        "AI_DJ_FISH_VOICE_ID",
        "AI_DJ_FISH_VOICE_ID_FEMALE",
        "AI_DJ_FISH_VOICE_ID_MALE",
    ):
        monkeypatch.delenv(name, raising=False)
    synth = FishTtsSynthesizer(api_key="fish-key")
    assert synth._voice_id_for("female") == ai_dj.DEFAULT_FISH_VOICE_IDS["female"]
    assert synth._voice_id_for("male") == ai_dj.DEFAULT_FISH_VOICE_IDS["male"]

    # Legacy shared env from the old female-only setup pins female while male
    # still gets its built-in voice.
    monkeypatch.setenv(
        "AI_DJ_FISH_VOICE_ID", ai_dj.DEFAULT_FISH_VOICE_IDS["female"]
    )
    synth = FishTtsSynthesizer(api_key="fish-key")
    assert synth._voice_id_for("female") == ai_dj.DEFAULT_FISH_VOICE_IDS["female"]
    assert synth._voice_id_for("male") == ai_dj.DEFAULT_FISH_VOICE_IDS["male"]

    # A custom shared voice still applies to both genders.
    monkeypatch.setenv("AI_DJ_FISH_VOICE_ID", "shared")
    synth = FishTtsSynthesizer(api_key="fish-key")
    assert synth._voice_id_for("female") == "shared"
    assert synth._voice_id_for("male") == "shared"

    monkeypatch.setenv("AI_DJ_FISH_VOICE_ID_FEMALE", "female-env")
    monkeypatch.setenv("AI_DJ_FISH_VOICE_ID_MALE", "male-env")
    synth = FishTtsSynthesizer(api_key="fish-key")
    assert synth._voice_id_for("female") == "female-env"
    assert synth._voice_id_for("male") == "male-env"
    assert synth.cache_identity(
        phase="INTRO", language="taglish", style="chill", gender="female"
    ) == "fish:s3-pro-free:female-env:taglish:chill:female:INTRO"
    assert synth.cache_identity(
        phase="NEXT", language="taglish", style="hype", gender="male"
    ) == "fish:s3-pro-free:male-env:taglish:hype:male:NEXT"


def test_ai_dj_fish_provider_default_generates_mp3_clip(tmp_path):
    mp3 = b"ID3fish-mp3-data"
    synth = FakeSynthesizer(mp3)
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"fish": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        host = client.get(
            f"/api/rooms/{code}/host/state", headers={"X-Host-Pin": pin}
        ).json()
        providers = {
            provider["id"]: provider
            for provider in host["ai_dj_capabilities"]["providers"]
        }
        assert providers["fish"]["available"] is True
        assert providers["fish"]["label"] == "Fish Audio S3 Pro (Free)"
        assert host["room"]["settings"]["ai_dj_provider"] == "fish"
        assert host["room"]["settings"]["ai_dj_language"] == "taglish"

        _set_ai_dj(client, code, pin, True)
        result = _add_song(client, code, guest_token)
        announcement = _wait_for(
            lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
        )
        assert announcement["phase"] == "INTRO"
        assert announcement["audio_format"] == "mp3"
        assert "Alice" in announcement["text"]
        assert result["title"].replace(" #1", "") in announcement["text"]
        room = app.state.service.rooms[code]
        expected_style = resolve_ai_dj_style(room, "INTRO", room.now_playing)
        expected_synth_text = build_provider_announcement_text(
            "INTRO",
            room.now_playing.title,
            room.now_playing.added_by,
            None,
            language="taglish",
            style=expected_style,
            sequence=room.now_playing.added_order,
            provider="fish",
        )
        assert synth.calls[-1]["phase"] == "INTRO"
        assert synth.calls[-1]["language"] == "taglish"
        assert synth.calls[-1]["style"] == expected_style
        assert synth.calls[-1]["text"] == expected_synth_text
        assert "[[" not in announcement["text"]
        assert "[chuckling]" not in announcement["text"]
        assert "<emphasis>" not in announcement["text"]

        clip = client.get(
            f"/api/rooms/{code}/dj/{announcement['id']}.mp3",
            headers={"X-TV-Token": tv_token},
        )
        assert clip.status_code == 200
        assert clip.headers["content-type"].startswith("audio/mpeg")
        assert clip.content == mp3


def test_ai_dj_fish_rate_limit_uses_short_cooldown_without_disabling(tmp_path):
    synth = FakeSynthesizer(b"ID3fish-mp3-data")
    synth.gate = threading.Event()
    app = create_app(
        FakeSearchProvider(),
        static_dir=tmp_path,
        ai_dj_synthesizers={"fish": synth},
    )
    with TestClient(app) as client:
        code, pin, tv_token, guest_token = _setup_room(client)
        with client.websocket_connect(
            f"/ws/rooms/{code}?role=tv&token={tv_token}&ai_dj=1"
        ):
            _add_song(client, code, guest_token)
            # Enable mid-countdown so Fish synthesis starts; rate limits still
            # enter the short cooldown path without disabling the room.
            _set_ai_dj(client, code, pin, True)
            room = app.state.service.rooms[code]
            assert synth.started.wait(2.0)
            assert room.dj_waiting is False
            assert room.countdown_deadline is not None
            app.state.ai_dj._note_provider_error(
                "fish", FishTtsError("429 Too Many Requests", status_code=429)
            )
            assert app.state.ai_dj.provider_quota_blocked("fish") is True
            assert app.state.ai_dj.provider_available("fish") is False
            time.sleep(0.4)
            assert room.settings.ai_dj_enabled is True
            assert room.dj_announcement is None
            app.state.ai_dj._provider_blocked_until["fish"] = time.monotonic() - 1
            assert app.state.ai_dj.provider_available("fish") is True
            synth.gate.set()
            time.sleep(0.3)
            assert room.dj_announcement is None


@pytest.mark.skipif(
    os.environ.get("CROONQUEUE_LIVE_TEST") != "1"
    or not os.environ.get("FISH_API_KEY"),
    reason="Set CROONQUEUE_LIVE_TEST=1 and FISH_API_KEY to run live Fish Audio TTS",
)
def test_live_fish_tts_smoke():
    synth = FishTtsSynthesizer(model="s3-pro-free")
    audio = asyncio.run(
        synth.synthesize(
            "Eto na si Alex para sa kantang Hello! Todo-birit tayo ngayon!",
            phase="INTRO",
            language="taglish",
            style="hype",
            gender="female",
        )
    )
    assert ai_dj.detect_audio_format(audio) == "mp3"
    assert len(audio) > 1000
