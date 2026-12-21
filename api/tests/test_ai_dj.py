import asyncio
import base64
import io
import json
import random
import threading
import time
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai_dj
from app.ai_dj import (
    ElevenLabsTtsError,
    ElevenLabsTtsSynthesizer,
    GeminiTtsError,
    GeminiTtsSynthesizer,
    build_announcement_text,
)
from app.main import create_app
from app.models import DjAnnouncement, HostCommand
from app.room_service import DJ_HOLD_MAX_SECONDS, RoomService
from app.search import FakeSearchProvider


class FakeSynthesizer:
    voice = "test-voice"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.started = threading.Event()
        self.gate: threading.Event | None = None
        self.fail = False

    async def synthesize(self, text: str, *, phase: str = "INTRO") -> bytes:
        self.texts.append(text)
        self.started.set()
        if self.gate is not None:
            while not self.gate.is_set():
                await _sleep(0.02)
        if self.fail:
            raise RuntimeError("synthetic TTS failure")
        return b"RIFFfake-wav-data"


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

    snapshot = _set_ai_dj(client, code, pin, True)
    assert snapshot["settings"]["ai_dj_enabled"] is True

    announcement = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    assert announcement["phase"] == "INTRO"
    assert "Alice" in announcement["text"]
    assert result["title"].replace(" #1", "") in announcement["text"] or "hello" in announcement["text"]
    assert synth.texts == [announcement["text"]]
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
        assert "Alice" in score_announcement["text"]
        assert f"{room.score} points" in score_announcement["text"]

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
        _set_ai_dj(client, code, pin, True)
        _add_song(client, code, guest_token)
        assert synth.started.wait(2.0)
        _set_ai_dj(client, code, pin, False)
        synth.gate.set()
        time.sleep(0.4)
        state = _tv_state(client, code, tv_token)
        assert state["room"]["settings"]["ai_dj_enabled"] is False
        assert state["room"]["dj_announcement"] is None


def test_build_announcement_text_taglish_and_cleanup():
    line = build_announcement_text(
        "INTRO", "Tyla - IS IT (Official Video) (4K Remaster)", "Alex", None
    )
    assert "Alex" in line
    assert "Tyla - IS IT" in line
    assert "Official Video" not in line

    high = build_announcement_text("SCORE", "Song", "Maya", 95)
    assert "95 points" in high and "Maya" in high
    mid = build_announcement_text("SCORE", "Song", "Maya", 70)
    assert "70 points" in mid and "Maya" in mid
    low = build_announcement_text("SCORE", "Song", "Maya", 20)
    assert "20 points" in low and "Maya" in low
    assert build_announcement_text("NEXT", "Song", "Maya", None) == (
        build_announcement_text("NEXT", "Song", "Maya", None)
    )


def test_ai_dj_availability_requires_gemini_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.delenv("AI_DJ_ENABLED", raising=False)
    monkeypatch.delenv("AI_DJ_TTS_PROVIDER", raising=False)
    assert ai_dj.ai_dj_available() is False
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert ai_dj.ai_dj_available() is True
    assert isinstance(ai_dj.default_synthesizer(), GeminiTtsSynthesizer)
    monkeypatch.setenv("AI_DJ_ENABLED", "0")
    assert ai_dj.ai_dj_available() is False
    assert ai_dj.default_synthesizer() is None


def test_ai_dj_provider_selection_prefers_elevenlabs(monkeypatch):
    monkeypatch.delenv("AI_DJ_ENABLED", raising=False)
    monkeypatch.delenv("AI_DJ_TTS_PROVIDER", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "eleven-key")
    assert ai_dj.configured_provider() == "elevenlabs"
    assert isinstance(ai_dj.default_synthesizer(), ElevenLabsTtsSynthesizer)
    monkeypatch.setenv("AI_DJ_TTS_PROVIDER", "gemini")
    assert ai_dj.configured_provider() == "gemini"
    assert isinstance(ai_dj.default_synthesizer(), GeminiTtsSynthesizer)
    monkeypatch.setenv("AI_DJ_TTS_PROVIDER", "missing-provider")
    assert ai_dj.configured_provider() is None
    assert ai_dj.default_synthesizer() is None


def test_elevenlabs_tts_provider_wraps_pcm_as_wav():
    pcm = b"\x01\x00\xff\x7f"
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("xi-api-key")
        captured["json"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            content=pcm,
            headers={"Content-Type": "audio/pcm"},
        )

    async def run() -> bytes:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = ElevenLabsTtsSynthesizer(
                api_key="eleven-key",
                voice_id="voice-123",
                model="eleven_flash_v2_5",
                client=client,
            )
            return await synth.synthesize(
                "Oh wow! Si Alex at ang Tyla IS IT!",
                phase="INTRO",
            )

    audio = asyncio.run(run())
    assert audio[:4] == b"RIFF"
    assert captured["url"] == (
        "https://api.elevenlabs.io/v1/text-to-speech/voice-123"
        "?output_format=pcm_24000"
    )
    assert captured["api_key"] == "eleven-key"
    payload = json.loads(str(captured["json"]))
    assert payload["text"] == "Oh wow! Si Alex at ang Tyla IS IT!"
    assert payload["model_id"] == "eleven_flash_v2_5"
    assert payload["language_code"] == "fil"
    assert payload["voice_settings"]["stability"] == 0.35
    assert payload["voice_settings"]["style"] == 0.45
    with wave.open(io.BytesIO(audio), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getframerate() == 24000
        assert reader.getnframes() == 2
        assert reader.readframes(2) == pcm


def test_elevenlabs_tts_provider_surfaces_http_error():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            402,
            json={"detail": {"status": "paid_plan_required"}},
        )

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as client:
            synth = ElevenLabsTtsSynthesizer(api_key="eleven-key", client=client)
            await synth.synthesize("test")

    with pytest.raises(ElevenLabsTtsError) as exc:
        asyncio.run(run())
    assert exc.value.status_code == 402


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
            return await synth.synthesize("Si Alex at ang Tyla IS IT!", phase="INTRO")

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
            await synth.synthesize("Aba, 92 points! Not bad ha, Alex!", phase="SCORE")

    asyncio.run(run())
    payload = json.loads(str(captured["json"]))
    part = payload["contents"][0]["parts"][0]
    assert part["text"] == "Aba, 92 points! Not bad ha, Alex!"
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
    room = service.create_room()
    service.handle_host_command(
        room, HostCommand(command="set_ai_dj", ai_dj_enabled=True)
    )
    joined = service.join_guest(room, "Alice")
    guest = service.require_guest(room, joined.token)
    page = asyncio.run(service.guest_search(room, guest, "hold", None))
    service.add_song(room, guest, page.results[0].video_id)
    assert room.phase == "INTRO"
    clock.advance(2.0)
    service.tick()
    remaining_before = room.countdown_deadline - clock.now
    assert remaining_before == pytest.approx(8.0)

    room.dj_announcement = DjAnnouncement(id="a" * 32, phase="INTRO", text="hello")
    stale = service.on_tv_dj_state(room, "b" * 32, "started")
    assert stale is False
    assert service.on_tv_dj_state(room, "a" * 32, "started") is True
    assert room.dj_holding is True
    assert room.countdown_deadline is None
    assert room.countdown_remaining == pytest.approx(remaining_before)

    clock.advance(4.0)
    service.tick()
    assert room.phase == "INTRO"
    assert room.dj_holding is True
    assert room.countdown_remaining == pytest.approx(remaining_before)

    assert service.on_tv_dj_state(room, "a" * 32, "finished") is True
    assert room.dj_holding is False
    assert room.countdown_deadline == pytest.approx(clock.now + remaining_before)
    clock.advance(1.0)
    service.tick()
    assert room.phase == "INTRO"
    assert room.countdown_remaining == pytest.approx(remaining_before - 1.0)

    # Host pause during a DJ hold keeps the countdown paused after DJ finishes.
    assert service.on_tv_dj_state(room, "a" * 32, "started") is True
    service.handle_host_command(
        room, HostCommand(command="pause_countdown", paused=True)
    )
    assert service.on_tv_dj_state(room, "a" * 32, "finished") is True
    assert room.countdown_paused is True
    assert room.countdown_deadline is None
    service.handle_host_command(
        room, HostCommand(command="pause_countdown", paused=False)
    )
    assert room.countdown_deadline is not None

    # A stuck TV cannot pause the room forever.
    assert service.on_tv_dj_state(room, "a" * 32, "started") is True
    clock.advance(DJ_HOLD_MAX_SECONDS + 0.5)
    service.tick()
    assert room.dj_holding is False
    assert room.countdown_deadline is not None


def test_tv_websocket_dj_state_holds_timer(ai_dj_env):
    client, synth, app = ai_dj_env
    code, pin, tv_token, guest_token = _setup_room(client)
    _set_ai_dj(client, code, pin, True)
    _add_song(client, code, guest_token)
    announcement = _wait_for(
        lambda: _tv_state(client, code, tv_token)["room"]["dj_announcement"]
    )
    room = app.state.service.rooms[code]
    with client.websocket_connect(
        f"/ws/rooms/{code}?role=tv&token={tv_token}"
    ) as ws:
        ws.send_json({"type": "dj_state", "id": announcement["id"], "state": "started"})
        _wait_for(lambda: room.dj_holding)
        assert room.countdown_deadline is None
        ws.send_json({"type": "dj_state", "id": announcement["id"], "state": "finished"})
        _wait_for(lambda: not room.dj_holding)
        assert room.countdown_deadline is not None
