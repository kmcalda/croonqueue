from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
from collections import OrderedDict
from typing import Any, Protocol

from .models import DjAnnouncement

logger = logging.getLogger("croonqueue.ai_dj")

try:  # Optional at import time so tests/deployments without the package still boot.
    import edge_tts
except Exception:  # pragma: no cover - exercised only when dependency is missing
    edge_tts = None

DEFAULT_VOICE = "fil-PH-BlessicaNeural"
DEFAULT_RATE = "+18%"
DEFAULT_PITCH = "+4Hz"
MAX_CLIPS = 128
MAX_PREWARM_ATTEMPTS = 128
SYNTH_TIMEOUT_SECONDS = 12.0
DJ_PHASES = {"INTRO", "NEXT", "SCORE"}

_TITLE_NOISE_RE = re.compile(
    r"\s*[\(\[\{][^\)\]\}]*\b(official|lyric|lyrics|audio|video|hd|4k|remaster|mv|visualizer|karaoke|version|instrumental)\b[^\)\]\}]*[\)\]\}]",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")

COUNTDOWN_LINES = (
    "Oh wow! Si {name} ang nag-queue ng {title}. Tara, kanta na!",
    "Next up! Si {name} at ang {title}. Game na, game na!",
    "Mga ka-party! Si {name} ang may request ng {title}. Ipakita mo!",
    "Bagong hamon! Si {name} at ang {title}. Good luck ha!",
)

SCORE_HIGH_LINES = (
    "Aba, {score} points! Not bad ha, {name}… may autotune ka ba?",
    "Grabe, {score} points! {name}, hindi biro 'yan ha!",
    "Uy, {score} points! {name}, may concert na ba sa susunod?",
)

SCORE_MID_LINES = (
    "{score} points lang? Okay, pwede na… pang-videoke, {name}.",
    "{score} points, {name}. Hindi pang-concert, pero pwede na!",
    "Okay naman, {score} points, {name}! Next time, tamang nota ha?",
)

SCORE_LOW_LINES = (
    "{score} points. Well, at least sumubok ka, {name}!",
    "{score} points, {name}? Okay lang 'yan, basta masaya tayo!",
    "{score} points, {name}. Buhay pa ang videoke… try again next time!",
)


class TtsSynthesizer(Protocol):
    voice: str

    async def synthesize(self, text: str) -> bytes: ...


def ai_dj_available() -> bool:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return False
    return edge_tts is not None


def _clean_spoken_name(raw: str) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", str(raw or "")).strip()
    cleaned = cleaned.strip("\"'`")
    if not cleaned:
        return "Host"
    return cleaned[:24]


def _clean_spoken_title(raw: str) -> str:
    original = _WHITESPACE_RE.sub(" ", str(raw or "")).strip()
    without_noise = _WHITESPACE_RE.sub(" ", _TITLE_NOISE_RE.sub(" ", original)).strip(
        " -–—|"
    )
    cleaned = without_noise if len(without_noise) >= 2 else original
    cleaned = cleaned.strip("\"'`")
    return cleaned[:96] or "next song"


def build_announcement_text(phase: str, title: str, queued_by: str, score: int | None) -> str:
    name = _clean_spoken_name(queued_by)
    spoken_title = _clean_spoken_title(title)
    if phase == "SCORE":
        numeric_score = max(0, min(100, int(score or 0)))
        if numeric_score >= 85:
            lines = SCORE_HIGH_LINES
        elif numeric_score >= 55:
            lines = SCORE_MID_LINES
        else:
            lines = SCORE_LOW_LINES
        key = f"score:{numeric_score}:{name}:{title}"
        index = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
        template = lines[index % len(lines)]
        return template.format(name=name, title=spoken_title, score=numeric_score)
    # INTRO / NEXT countdown share the same line so the upcoming clip can be
    # pre-synthesized while the current song is still playing.
    key = f"countdown:{name}:{title}"
    index = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
    template = COUNTDOWN_LINES[index % len(COUNTDOWN_LINES)]
    return template.format(name=name, title=spoken_title)


class EdgeTtsSynthesizer:
    def __init__(
        self,
        voice: str | None = None,
        rate: str | None = None,
        pitch: str | None = None,
    ):
        self.voice = (voice or os.environ.get("AI_DJ_VOICE") or DEFAULT_VOICE).strip()
        self.rate = (rate or os.environ.get("AI_DJ_RATE") or DEFAULT_RATE).strip()
        self.pitch = (pitch or os.environ.get("AI_DJ_PITCH") or DEFAULT_PITCH).strip()

    async def synthesize(self, text: str) -> bytes:
        if edge_tts is None:
            raise RuntimeError("edge-tts is not installed")
        communicate = edge_tts.Communicate(
            text,
            self.voice,
            rate=self.rate,
            pitch=self.pitch,
        )
        audio = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data = chunk.get("data")
                if data:
                    audio.extend(data)
        if not audio:
            raise RuntimeError("Edge TTS returned no audio")
        return bytes(audio)


def default_synthesizer() -> TtsSynthesizer | None:
    if not ai_dj_available():
        return None
    return EdgeTtsSynthesizer()


class AiDjService:
    """Generates and caches short Tagalog/Taglish AI DJ clips.

    Room phase transitions clear the room announcement. The FastAPI ticker calls
    ensure_room() for each room; generation runs asynchronously so countdown and
    score timers are never blocked.
    """

    def __init__(self, synthesizer: TtsSynthesizer | None):
        self.synthesizer = synthesizer
        self._clips: OrderedDict[str, bytes] = OrderedDict()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_attempted: OrderedDict[str, None] = OrderedDict()

    @property
    def available(self) -> bool:
        return self.synthesizer is not None

    def get_clip(self, clip_id: str) -> bytes | None:
        data = self._clips.get(clip_id)
        if data is not None:
            self._clips.move_to_end(clip_id)
        return data

    def _store_clip(self, clip_id: str, data: bytes) -> None:
        self._clips[clip_id] = data
        self._clips.move_to_end(clip_id)
        while len(self._clips) > MAX_CLIPS:
            self._clips.popitem(last=False)

    def _clip_id(self, text: str) -> str:
        voice = str(getattr(self.synthesizer, "voice", "tts"))
        return hashlib.sha256(f"{voice}\0{text}".encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _room_key(room: Any) -> str:
        song = room.now_playing
        score_part = str(room.score) if room.phase == "SCORE" else ""
        return f"{room.phase}:{song.id}:{score_part}"

    def ensure_room(self, room: Any) -> None:
        if not self.available:
            return
        song = room.now_playing
        eligible = (
            bool(room.settings.ai_dj_enabled)
            and room.phase in DJ_PHASES
            and song is not None
        )
        existing = self._tasks.get(room.code)
        if not eligible:
            if existing is not None:
                self._cancel_task(room.code)
        else:
            key = self._room_key(room)
            if room.dj_key != key:
                if existing is not None:
                    self._cancel_task(room.code)
                room.dj_key = key
                room.dj_announcement = None
                text = build_announcement_text(
                    room.phase,
                    song.title,
                    song.added_by,
                    room.score,
                )
                task = asyncio.create_task(self._generate(room, key, text))
                self._tasks[room.code] = task
                task.add_done_callback(
                    lambda done, code=room.code: self._task_done(code, done)
                )
        # Pre-synthesize the upcoming song's countdown clip during the current
        # song so the 5-second NEXT countdown can play it immediately.
        if room.settings.ai_dj_enabled and self.synthesizer is not None and room.queue:
            upcoming = room.queue[0]
            if upcoming is not room.now_playing:
                next_text = build_announcement_text(
                    "NEXT",
                    upcoming.title,
                    upcoming.added_by,
                    None,
                )
                self._ensure_prewarm(next_text)

    def _ensure_prewarm(self, text: str) -> None:
        clip_id = self._clip_id(text)
        if self.get_clip(clip_id) is not None:
            return
        if clip_id in self._prewarm_tasks or clip_id in self._prewarm_attempted:
            return
        self._prewarm_attempted[clip_id] = None
        while len(self._prewarm_attempted) > MAX_PREWARM_ATTEMPTS:
            self._prewarm_attempted.popitem(last=False)
        task = asyncio.create_task(self._prewarm_clip(clip_id, text))
        self._prewarm_tasks[clip_id] = task
        task.add_done_callback(lambda _done, cid=clip_id: self._prewarm_tasks.pop(cid, None))

    async def _prewarm_clip(self, clip_id: str, text: str) -> None:
        try:
            if self.synthesizer is None or self.get_clip(clip_id) is not None:
                return
            data = await asyncio.wait_for(
                self.synthesizer.synthesize(text),
                timeout=SYNTH_TIMEOUT_SECONDS,
            )
            if data:
                self._store_clip(clip_id, data)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.info("AI DJ prewarm failed: %s", exc)

    def _task_done(self, code: str, task: asyncio.Task[None]) -> None:
        if self._tasks.get(code) is task:
            self._tasks.pop(code, None)

    def _cancel_task(self, code: str) -> None:
        task = self._tasks.pop(code, None)
        if task is not None and not task.done():
            task.cancel()

    async def _generate(self, room: Any, key: str, text: str) -> None:
        try:
            assert self.synthesizer is not None
            clip_id = self._clip_id(text)
            data = self.get_clip(clip_id)
            if data is None:
                data = await asyncio.wait_for(
                    self.synthesizer.synthesize(text),
                    timeout=SYNTH_TIMEOUT_SECONDS,
                )
                if not data:
                    raise RuntimeError("Empty TTS clip")
                self._store_clip(clip_id, data)
            if (
                room.dj_key != key
                or not room.settings.ai_dj_enabled
                or room.phase not in DJ_PHASES
                or room.now_playing is None
            ):
                return
            room.dj_announcement = DjAnnouncement(
                id=clip_id,
                phase=room.phase,
                text=text,
            )
            room.dirty = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.info("AI DJ generation failed for %s: %s", room.code, exc)

    async def close(self) -> None:
        tasks = list(self._tasks.values()) + list(self._prewarm_tasks.values())
        self._tasks.clear()
        self._prewarm_tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
