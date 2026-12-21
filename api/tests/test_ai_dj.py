import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.ai_dj import build_announcement_text
from app.main import create_app
from app.search import FakeSearchProvider


class FakeSynthesizer:
    voice = "test-voice"

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.started = threading.Event()
        self.gate: threading.Event | None = None
        self.fail = False

    async def synthesize(self, text: str) -> bytes:
        self.texts.append(text)
        self.started.set()
        if self.gate is not None:
            while not self.gate.is_set():
                await _sleep(0.02)
        if self.fail:
            raise RuntimeError("synthetic TTS failure")
        return b"ID3fake-mp3-data"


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

    # Audio download needs the TV token and returns the generated MP3 bytes.
    clip_url = f"/api/rooms/{code}/dj/{announcement['id']}.mp3"
    assert client.get(clip_url).status_code == 401
    assert client.get(clip_url, headers={"X-Guest-Token": guest_token}).status_code == 401
    audio = client.get(clip_url, headers={"X-TV-Token": tv_token})
    assert audio.status_code == 200
    assert audio.headers["content-type"].startswith("audio/mpeg")
    assert audio.content == b"ID3fake-mp3-data"
    assert (
        client.get(
            f"/api/rooms/{code}/dj/00000000000000000000000000000000.mp3",
            headers={"X-TV-Token": tv_token},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/rooms/{code}/dj/not-a-valid-clip.mp3",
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
