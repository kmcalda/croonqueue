from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import wave
from collections import OrderedDict
from typing import Any, Protocol

import httpx

from .models import DjAnnouncement

logger = logging.getLogger("croonqueue.ai_dj")

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash-tts"
DEFAULT_GEMINI_VOICE = "Kore"
DEFAULT_ELEVENLABS_MODEL = "eleven_flash_v2_5"
DEFAULT_ELEVENLABS_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"
DEFAULT_SAMPLE_RATE = 24000
DEFAULT_CHANNELS = 1
MAX_CLIPS = 128
MAX_PREWARM_ATTEMPTS = 128
SYNTH_TIMEOUT_SECONDS = 12.0
DJ_PHASES = {"INTRO", "NEXT", "SCORE"}
# Gemini 3.8 TTS recites the transcript verbatim; delivery directions belong in
# speechMetadata.style so the persona prompt is never spoken aloud.
COUNTDOWN_JUDGE_STYLE = (
    "witty, sarcastic Pinoy videoke DJ and judge; playful barkada roast; "
    "natural Tagalog or Taglish; high-energy, punchy, easy to read out loud for TTS"
)
SCORE_JUDGE_STYLE = (
    "witty, sarcastic Pinoy videoke DJ and judge; playful barkada roast; "
    "natural Tagalog or Taglish; high-energy, punchy score reaction, "
    "easy to read out loud for TTS"
)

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

    async def synthesize(self, text: str, *, phase: str = "INTRO") -> bytes: ...


def _provider_configured(provider: str) -> bool:
    if provider == "elevenlabs":
        return bool(os.environ.get("ELEVENLABS_API_KEY", "").strip())
    if provider == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY", "").strip())
    return False


def configured_provider() -> str | None:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return None
    requested = os.environ.get("AI_DJ_TTS_PROVIDER", "").strip().lower()
    if requested:
        return requested if _provider_configured(requested) else None
    if _provider_configured("elevenlabs"):
        return "elevenlabs"
    if _provider_configured("gemini"):
        return "gemini"
    return None


def ai_dj_available() -> bool:
    return configured_provider() is not None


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


def pcm_to_wav(
    pcm: bytes,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    sample_width: int = 2,
) -> bytes:
    usable = len(pcm) - (len(pcm) % max(1, channels * sample_width))
    if usable <= 0:
        raise RuntimeError("Gemini TTS returned empty PCM audio")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(max(1, channels))
        writer.setsampwidth(sample_width)
        writer.setframerate(max(8000, sample_rate))
        writer.writeframes(pcm[:usable])
    return buffer.getvalue()


def _pcm_format_from_mime(mime_type: str) -> tuple[int, int]:
    rate_match = re.search(r"rate=(\d+)", mime_type, re.IGNORECASE)
    channel_match = re.search(r"channels=(\d+)", mime_type, re.IGNORECASE)
    sample_rate = int(rate_match.group(1)) if rate_match else DEFAULT_SAMPLE_RATE
    channels = int(channel_match.group(1)) if channel_match else DEFAULT_CHANNELS
    return sample_rate, channels


class GeminiTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class GeminiTtsSynthesizer:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        voice_name: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        self.model = (
            model or os.environ.get("AI_DJ_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        ).strip()
        self.voice_name = (
            voice_name or os.environ.get("AI_DJ_GEMINI_VOICE") or DEFAULT_GEMINI_VOICE
        ).strip()
        self.voice = f"gemini:{self.model}:{self.voice_name}"
        self._client = client

    async def synthesize(self, text: str, *, phase: str = "INTRO") -> bytes:
        if not self.api_key:
            raise GeminiTtsError("GEMINI_API_KEY is not configured")
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        style = SCORE_JUDGE_STYLE if phase == "SCORE" else COUNTDOWN_JUDGE_STYLE
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": text,
                            "speechMetadata": {"style": style},
                        }
                    ],
                }
            ],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": self.voice_name}
                    }
                },
            },
        }
        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        if self._client is not None:
            response = await self._client.post(url, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_SECONDS) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            raise GeminiTtsError(
                f"Gemini TTS request failed ({response.status_code})",
                status_code=response.status_code,
            )
        data = response.json()
        return self._extract_audio(data)

    @staticmethod
    def _extract_audio(data: dict[str, Any]) -> bytes:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise GeminiTtsError("Gemini TTS returned no candidates")
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            raise GeminiTtsError("Gemini TTS returned no content parts")
        for part in parts:
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if not isinstance(inline, dict):
                continue
            encoded = inline.get("data")
            if not isinstance(encoded, str) or not encoded:
                continue
            raw = base64.b64decode(encoded)
            mime_type = str(inline.get("mimeType") or inline.get("mime_type") or "")
            if raw[:4] == b"RIFF":
                return raw
            sample_rate, channels = _pcm_format_from_mime(mime_type)
            return pcm_to_wav(raw, sample_rate=sample_rate, channels=channels)
        raise GeminiTtsError("Gemini TTS returned no audio data")


class ElevenLabsTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ElevenLabsTtsSynthesizer:
    def __init__(
        self,
        api_key: str | None = None,
        voice_id: str | None = None,
        model: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = (api_key or os.environ.get("ELEVENLABS_API_KEY", "")).strip()
        self.voice_id = (
            voice_id
            or os.environ.get("ELEVENLABS_VOICE_ID")
            or DEFAULT_ELEVENLABS_VOICE_ID
        ).strip()
        self.model = (
            model or os.environ.get("ELEVENLABS_MODEL") or DEFAULT_ELEVENLABS_MODEL
        ).strip()
        self.voice = f"elevenlabs:{self.model}:{self.voice_id}"
        self._client = client

    async def synthesize(self, text: str, *, phase: str = "INTRO") -> bytes:
        if not self.api_key:
            raise ElevenLabsTtsError("ELEVENLABS_API_KEY is not configured")
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}"
        payload: dict[str, Any] = {
            "text": text,
            "model_id": self.model,
            "voice_settings": {
                "stability": float(os.environ.get("ELEVENLABS_STABILITY", "0.35")),
                "similarity_boost": float(
                    os.environ.get("ELEVENLABS_SIMILARITY_BOOST", "0.75")
                ),
                "style": float(os.environ.get("ELEVENLABS_STYLE", "0.45")),
                "use_speaker_boost": True,
                "speed": float(os.environ.get("ELEVENLABS_SPEED", "1.05")),
            },
        }
        language_code = os.environ.get("ELEVENLABS_LANGUAGE_CODE", "fil").strip()
        if language_code and self.model != "eleven_multilingual_v2":
            payload["language_code"] = language_code
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "audio/pcm",
        }
        params = {"output_format": "pcm_24000"}
        if self._client is not None:
            response = await self._client.post(
                url, params=params, json=payload, headers=headers
            )
        else:
            async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    url, params=params, json=payload, headers=headers
                )
        if response.status_code >= 400:
            raise ElevenLabsTtsError(
                f"ElevenLabs TTS request failed ({response.status_code})",
                status_code=response.status_code,
            )
        raw = response.content
        if not raw:
            raise ElevenLabsTtsError("ElevenLabs TTS returned no audio")
        if raw[:4] == b"RIFF":
            return raw
        return pcm_to_wav(raw, sample_rate=DEFAULT_SAMPLE_RATE, channels=DEFAULT_CHANNELS)


def default_synthesizer() -> TtsSynthesizer | None:
    provider = configured_provider()
    if provider == "elevenlabs":
        return ElevenLabsTtsSynthesizer()
    if provider == "gemini":
        return GeminiTtsSynthesizer()
    return None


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

    def _clip_id(self, text: str, phase: str = "INTRO") -> str:
        voice = str(getattr(self.synthesizer, "voice", "tts"))
        style = "score" if phase == "SCORE" else "countdown"
        return hashlib.sha256(
            f"{voice}\0{style}\0{text}".encode("utf-8")
        ).hexdigest()[:32]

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
                self._ensure_prewarm(next_text, phase="NEXT")

    def _ensure_prewarm(self, text: str, *, phase: str = "NEXT") -> None:
        clip_id = self._clip_id(text, phase)
        if self.get_clip(clip_id) is not None:
            return
        if clip_id in self._prewarm_tasks or clip_id in self._prewarm_attempted:
            return
        self._prewarm_attempted[clip_id] = None
        while len(self._prewarm_attempted) > MAX_PREWARM_ATTEMPTS:
            self._prewarm_attempted.popitem(last=False)
        task = asyncio.create_task(self._prewarm_clip(clip_id, text, phase))
        self._prewarm_tasks[clip_id] = task
        task.add_done_callback(lambda _done, cid=clip_id: self._prewarm_tasks.pop(cid, None))

    async def _prewarm_clip(self, clip_id: str, text: str, phase: str) -> None:
        try:
            if self.synthesizer is None or self.get_clip(clip_id) is not None:
                return
            data = await asyncio.wait_for(
                self.synthesizer.synthesize(text, phase=phase),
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
            clip_id = self._clip_id(text, room.phase)
            data = self.get_clip(clip_id)
            if data is None:
                data = await asyncio.wait_for(
                    self.synthesizer.synthesize(text, phase=room.phase),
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
