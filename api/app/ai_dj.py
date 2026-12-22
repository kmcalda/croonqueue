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
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .models import (
    AiDjCapabilities,
    AiDjProviderCapability,
    DjAnnouncement,
)

logger = logging.getLogger("croonqueue.ai_dj")

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash-tts"
DEFAULT_GEMINI_VOICE = "Kore"
DEFAULT_CLOUDFLARE_MODEL = "@cf/deepgram/aura-2-en"
DEFAULT_SAMPLE_RATE = 24000
DEFAULT_CHANNELS = 1
MAX_CLIPS = 128
MAX_PREWARM_ATTEMPTS = 256
SYNTH_TIMEOUT_SECONDS = 12.0
DJ_PHASES = {"INTRO", "NEXT", "SCORE"}

PROVIDERS = ("gemini", "cloudflare")
PROVIDER_LABELS = {
    "gemini": "Gemini TTS",
    "cloudflare": "Cloudflare Aura-2",
}
PROVIDER_LANGUAGES = {
    "gemini": ("taglish", "english"),
    "cloudflare": ("english",),
}
LANGUAGES = ("taglish", "english")
STYLES = ("sarcastic", "hype", "chill", "roast")
GENDERS = ("female", "male")

GEMINI_VOICES = {
    "female": {
        "sarcastic": "Kore",
        "hype": "Leda",
        "chill": "Sulafat",
        "roast": "Aoede",
    },
    "male": {
        "sarcastic": "Orus",
        "hype": "Puck",
        "chill": "Schedar",
        "roast": "Fenrir",
    },
}

CLOUDFLARE_SPEAKERS = {
    "female": {
        "sarcastic": "asteria",
        "hype": "amalthea",
        "chill": "athena",
        "roast": "andromeda",
    },
    "male": {
        "sarcastic": "apollo",
        "hype": "aries",
        "chill": "arcas",
        "roast": "orion",
    },
}

PERSONA_STYLES = {
    "sarcastic": "witty, sarcastic Pinoy videoke DJ and judge; playful barkada roast",
    "hype": "high-energy, upbeat Pinoy videoke hype MC; supportive and celebratory",
    "chill": "relaxed, friendly Pinoy videoke host; warm, smooth and easygoing",
    "roast": "cheeky, savage Pinoy videoke roast judge; playful clean jokes, confident",
}
LANGUAGE_STYLES = {
    "taglish": "natural Tagalog or Taglish",
    "english": "natural English with a playful Filipino flavor",
}

_TITLE_NOISE_RE = re.compile(
    r"\s*[\(\[\{][^\)\]\}]*\b(official|lyric|lyrics|audio|video|hd|4k|remaster|mv|visualizer|karaoke|version|instrumental)\b[^\)\]\}]*[\)\]\}]",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")

COUNTDOWN_LINES: dict[str, dict[str, tuple[str, ...]]] = {
    "taglish": {
        "sarcastic": (
            "Oh wow! Si {name} ang nag-queue ng {title}. Tara, kanta na!",
            "Next up! Si {name} at ang {title}. Good luck ha!",
        ),
        "hype": (
            "Let's go! Si {name} ang susunod na kakanta ng {title}. Ipakita mo ang galing mo!",
            "Mga ka-party, handa na ba kayo? Si {name} at ang {title}. Go go go!",
        ),
        "chill": (
            "Relax lang, si {name} ang susunod sa {title}. Take your time, enjoy lang!",
            "Next up, si {name} kasama ang {title}. Smooth lang tayo, kanta na.",
        ),
        "roast": (
            "Oh, eto na si {name} at ang {title}. Sana pumasok ang nota ngayon.",
            "Aba, si {name} ang susubok sa {title}. Good luck, kailangan mo 'yan!",
        ),
    },
    "english": {
        "sarcastic": (
            "Oh great, it's {name} with {title}. This should be interesting… good luck!",
            "Next up: {name} sings {title}. Let's see if the notes show up tonight.",
        ),
        "hype": (
            "Alright everybody, give it up for {name} singing {title}! Let's go!",
            "Next on stage, {name} with {title}! Turn it up and show us what you've got!",
        ),
        "chill": (
            "Next up is {name} with {title}. Take it easy and enjoy the vibe.",
            "Here comes {name} singing {title}. Smooth and easy, you got this.",
        ),
        "roast": (
            "Oh boy, {name} is taking on {title}. The mic is brave today.",
            "Next is {name} with {title}. Fingers crossed for the high notes.",
        ),
    },
}

SCORE_LINES: dict[str, dict[str, dict[str, tuple[str, ...]]]] = {
    "taglish": {
        "sarcastic": {
            "high": (
                "Aba, {score} points! Not bad ha, {name}… may autotune ka ba?",
                "Grabe, {score} points! {name}, hindi biro 'yan ha!",
            ),
            "mid": (
                "{score} points lang? Okay, pwede na… pang-videoke, {name}.",
                "Okay naman, {score} points, {name}! Next time, tamang nota ha?",
            ),
            "low": (
                "{score} points. Well, at least sumubok ka, {name}!",
                "{score} points, {name}. Buhay pa ang videoke… try again next time!",
            ),
        },
        "hype": {
            "high": (
                "Yes! {score} points! {name}, ang galing mo, tuloy-tuloy lang!",
                "Woohoo! {score} points para kay {name}! Solid performance!",
            ),
            "mid": (
                "Nice one, {name}! {score} points, palakasin pa natin sa susunod!",
                "Good job, {name}! {score} points, malapit na sa perfect!",
            ),
            "low": (
                "Okay lang 'yan, {name}! {score} points, basta masaya tayo!",
                "Keep going, {name}! {score} points, next round mas mataas pa!",
            ),
        },
        "chill": {
            "high": (
                "Cool lang, {score} points, {name}. Ang galing, enjoy na enjoy!",
                "Nice and smooth, {score} points, {name}. Solid.",
            ),
            "mid": (
                "{score} points, {name}. Relax lang, okay naman ang vibe.",
                "Hindi bad, {name}. {score} points, chill lang tayo.",
            ),
            "low": (
                "{score} points, {name}. Okay lang, basta nag-enjoy tayo.",
                "Easy lang, {name}. {score} points, next time ulit.",
            ),
        },
        "roast": {
            "high": (
                "{score} points? Wow, {name}, may silbi pala ang boses mo!",
                "Aba, {score} points! {name}, huwag ka nang magreklamo, ang galing mo!",
            ),
            "mid": (
                "{score} points, {name}. Hindi pang-concert, pero pang-barangay pwede na.",
                "Okay, {score} points, {name}. Medyo may pag-asa pa.",
            ),
            "low": (
                "{score} points, {name}. At least buhay pa ang mic pagkatapos.",
                "{score} points? {name}, okay lang, kanya-kanya tayong laban.",
            ),
        },
    },
    "english": {
        "sarcastic": {
            "high": (
                "{score} points! Not bad, {name}… did you secretly use autotune?",
                "Wow, {score} points! Easy there, {name}, save some talent for the rest of us.",
            ),
            "mid": (
                "{score} points, {name}. Not a concert, but karaoke-approved.",
                "Okay, {score} points, {name}. The effort was definitely there.",
            ),
            "low": (
                "{score} points, {name}. Well, at least you tried!",
                "{score} points, {name}. The videoke machine has seen worse… probably.",
            ),
        },
        "hype": {
            "high": (
                "Yes! {score} points! {name}, you absolutely nailed it!",
                "Woohoo! {score} points for {name}! What a performance!",
            ),
            "mid": (
                "Great job, {name}! {score} points—keep that energy going!",
                "Nice one, {name}! {score} points, you're getting better!",
            ),
            "low": (
                "You've got this, {name}! {score} points, shake it off and go again!",
                "Keep singing, {name}! {score} points, we love the courage!",
            ),
        },
        "chill": {
            "high": (
                "Smooth and easy, {score} points, {name}. Nicely done.",
                "Very nice, {name}. {score} points, just sit back and enjoy it.",
            ),
            "mid": (
                "{score} points, {name}. Chill performance, no stress.",
                "Easy does it, {name}. {score} points, nice and steady.",
            ),
            "low": (
                "{score} points, {name}. No worries, it's all about having fun.",
                "Relax, {name}. {score} points, next one's yours.",
            ),
        },
        "roast": {
            "high": (
                "{score} points? Okay, {name}, show-off mode activated!",
                "Look at that, {score} points! {name}, who knew you had it in you?",
            ),
            "mid": (
                "{score} points, {name}. Not bad for someone who sings like they mean it.",
                "Alright, {score} points, {name}. The judges are mildly impressed.",
            ),
            "low": (
                "{score} points, {name}. At least the mic survived the experience.",
                "{score} points, {name}. Bold choice—maybe pick an easier song next time.",
            ),
        },
    },
}


class TtsSynthesizer(Protocol):
    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "taglish",
        style: str = "sarcastic",
        gender: str = "female",
    ) -> bytes: ...


@dataclass(frozen=True)
class StoredClip:
    data: bytes
    format: str


def _provider_configured(provider: str) -> bool:
    if provider == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY", "").strip())
    if provider == "cloudflare":
        return bool(
            os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
            and os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
        )
    return False


def ai_dj_available() -> bool:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return False
    return any(_provider_configured(provider) for provider in PROVIDERS)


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


def build_announcement_text(
    phase: str,
    title: str,
    queued_by: str,
    score: int | None,
    *,
    language: str = "taglish",
    style: str = "sarcastic",
) -> str:
    language = language if language in LANGUAGES else "taglish"
    style = style if style in STYLES else "sarcastic"
    name = _clean_spoken_name(queued_by)
    spoken_title = _clean_spoken_title(title)
    if phase == "SCORE":
        numeric_score = max(0, min(100, int(score or 0)))
        if numeric_score >= 85:
            tier = "high"
        elif numeric_score >= 55:
            tier = "mid"
        else:
            tier = "low"
        lines = SCORE_LINES[language][style][tier]
        key = f"score:{language}:{style}:{numeric_score}:{name}:{title}"
        index = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
        template = lines[index % len(lines)]
        return template.format(name=name, title=spoken_title, score=numeric_score)
    lines = COUNTDOWN_LINES[language][style]
    key = f"countdown:{language}:{style}:{name}:{title}"
    index = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
    template = lines[index % len(lines)]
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
        raise RuntimeError("TTS returned empty PCM audio")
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


def detect_audio_format(data: bytes) -> str | None:
    if data[:4] == b"RIFF":
        return "wav"
    if data[:3] == b"ID3":
        return "mp3"
    if len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        return "mp3"
    return None


def _gemini_style(phase: str, language: str, style: str, gender: str) -> str:
    phase_part = (
        "punchy score reaction"
        if phase == "SCORE"
        else "punchy next-singer introduction"
    )
    gender_part = "male host voice" if gender == "male" else "female host voice"
    return (
        f"{PERSONA_STYLES[style]}; {gender_part}; {LANGUAGE_STYLES[language]}; "
        f"{phase_part}, high-energy, easy to read out loud for TTS"
    )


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
        override = (
            voice_name or os.environ.get("AI_DJ_GEMINI_VOICE") or ""
        ).strip()
        self.voice_override = override
        self.voice = f"gemini:{self.model}:{override or 'dynamic'}"
        self._client = client

    def _voice_name(self, style: str, gender: str) -> str:
        if self.voice_override:
            return self.voice_override
        gender_map = GEMINI_VOICES.get(gender, GEMINI_VOICES["female"])
        return gender_map.get(style, gender_map["sarcastic"])

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        voice_name = self._voice_name(style, gender)
        return f"gemini:{self.model}:{voice_name}:{language}:{style}:{gender}:{phase}"

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "taglish",
        style: str = "sarcastic",
        gender: str = "female",
    ) -> bytes:
        if not self.api_key:
            raise GeminiTtsError("GEMINI_API_KEY is not configured")
        language = language if language in LANGUAGES else "taglish"
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "female"
        voice_name = self._voice_name(style, gender)
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        speech_style = _gemini_style(phase, language, style, gender)
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": text,
                            "speechMetadata": {"style": speech_style},
                        }
                    ],
                }
            ],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name}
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


class CloudflareTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class CloudflareTtsSynthesizer:
    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str | None = None,
        speaker: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.account_id = (
            account_id or os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        ).strip()
        self.api_token = (
            api_token or os.environ.get("CLOUDFLARE_API_TOKEN", "")
        ).strip()
        self.model = (
            model or os.environ.get("CLOUDFLARE_TTS_MODEL") or DEFAULT_CLOUDFLARE_MODEL
        ).strip()
        self.speaker_override = (
            speaker or os.environ.get("CLOUDFLARE_TTS_SPEAKER") or ""
        ).strip()
        self.voice = f"cloudflare:{self.model}:{self.speaker_override or 'dynamic'}"
        self._client = client

    def _speaker(self, style: str, gender: str) -> str:
        if self.speaker_override:
            return self.speaker_override
        gender_map = CLOUDFLARE_SPEAKERS.get(gender, CLOUDFLARE_SPEAKERS["female"])
        return gender_map.get(style, gender_map["sarcastic"])

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        speaker = self._speaker(style, gender)
        return f"cloudflare:{self.model}:{speaker}:{language}:{style}:{gender}:{phase}"

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "taglish",
        style: str = "sarcastic",
        gender: str = "female",
    ) -> bytes:
        if not self.account_id or not self.api_token:
            raise CloudflareTtsError(
                "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required"
            )
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "female"
        speaker = self._speaker(style, gender)
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/run/{self.model}"
        )
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
            "Accept": "audio/mpeg, application/json",
        }
        payload = {
            "text": text,
            "speaker": speaker,
            "encoding": "mp3",
        }
        if self._client is not None:
            response = await self._client.post(url, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_SECONDS) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            raise CloudflareTtsError(
                f"Cloudflare TTS request failed ({response.status_code})",
                status_code=response.status_code,
            )
        return self._extract_audio(response)

    @staticmethod
    def _extract_audio(response: httpx.Response) -> bytes:
        raw = response.content
        if raw and detect_audio_format(raw) is not None:
            return raw
        content_type = response.headers.get("content-type", "").lower()
        if "json" in content_type or raw[:1] in (b"{", b"["):
            try:
                data = response.json()
            except Exception as exc:  # noqa: BLE001
                raise CloudflareTtsError("Cloudflare TTS returned invalid JSON") from exc
            found = _extract_base64_audio(data)
            if found is not None:
                return found
        raise CloudflareTtsError("Cloudflare TTS returned no audio")


def _extract_base64_audio(value: Any) -> bytes | None:
    if isinstance(value, dict):
        for key in ("result", "audio", "audio_base64", "base64", "data"):
            if key in value:
                found = _extract_base64_audio(value[key])
                if found is not None:
                    return found
        return None
    if isinstance(value, list):
        for item in value:
            found = _extract_base64_audio(item)
            if found is not None:
                return found
        return None
    if isinstance(value, str) and len(value) >= 16:
        try:
            raw = base64.b64decode(value)
        except Exception:
            return None
        if detect_audio_format(raw) is not None:
            return raw
    return None


def default_synthesizers() -> dict[str, TtsSynthesizer]:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return {}
    synthesizers: dict[str, TtsSynthesizer] = {}
    if _provider_configured("gemini"):
        synthesizers["gemini"] = GeminiTtsSynthesizer()
    if _provider_configured("cloudflare"):
        synthesizers["cloudflare"] = CloudflareTtsSynthesizer()
    return synthesizers


def default_synthesizer() -> TtsSynthesizer | None:
    synthesizers = default_synthesizers()
    if "gemini" in synthesizers:
        return synthesizers["gemini"]
    if "cloudflare" in synthesizers:
        return synthesizers["cloudflare"]
    return None


class AiDjService:
    """Generates and caches short AI DJ clips across TTS providers."""

    def __init__(
        self,
        synthesizers: dict[str, TtsSynthesizer] | TtsSynthesizer | None = None,
    ):
        if isinstance(synthesizers, dict):
            self.synthesizers = dict(synthesizers)
        elif synthesizers is not None:
            self.synthesizers = {"gemini": synthesizers}
        else:
            self.synthesizers = {}
        self._clips: OrderedDict[str, StoredClip] = OrderedDict()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_attempted: OrderedDict[str, None] = OrderedDict()

    @property
    def available(self) -> bool:
        return bool(self.synthesizers)

    def capabilities(self) -> AiDjCapabilities:
        return AiDjCapabilities(
            providers=[
                AiDjProviderCapability(
                    id=provider,
                    label=PROVIDER_LABELS[provider],
                    available=provider in self.synthesizers,
                    languages=list(PROVIDER_LANGUAGES[provider]),
                )
                for provider in PROVIDERS
            ],
            languages=list(LANGUAGES),
            styles=list(STYLES),
            genders=list(GENDERS),
        )

    def resolve_synthesizer(
        self,
        provider: str,
        language: str,
    ) -> tuple[str | None, TtsSynthesizer | None]:
        if provider == "auto":
            order = ("gemini",) if language == "taglish" else ("cloudflare", "gemini")
            for candidate in order:
                if (
                    candidate in self.synthesizers
                    and language in PROVIDER_LANGUAGES[candidate]
                ):
                    return candidate, self.synthesizers[candidate]
            return None, None
        if provider not in PROVIDER_LANGUAGES:
            return None, None
        if language not in PROVIDER_LANGUAGES[provider]:
            return None, None
        synth = self.synthesizers.get(provider)
        return (provider, synth) if synth is not None else (None, None)

    def get_clip(self, clip_id: str) -> StoredClip | None:
        clip = self._clips.get(clip_id)
        if clip is not None:
            self._clips.move_to_end(clip_id)
        return clip

    def _store_clip(self, clip_id: str, data: bytes, audio_format: str) -> None:
        self._clips[clip_id] = StoredClip(data=data, format=audio_format)
        self._clips.move_to_end(clip_id)
        while len(self._clips) > MAX_CLIPS:
            self._clips.popitem(last=False)

    def _clip_id(
        self,
        text: str,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        identity_fn = getattr(synth, "cache_identity", None)
        if callable(identity_fn):
            identity = str(
                identity_fn(
                    phase=phase,
                    language=language,
                    style=style,
                    gender=gender,
                )
            )
        else:
            identity = str(getattr(synth, "voice", "tts"))
            identity = f"{identity}:{language}:{style}:{gender}"
        phase_group = "score" if phase == "SCORE" else "countdown"
        key = f"{provider_id}:{identity}:{phase_group}:{text}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _room_key(room: Any, provider_id: str) -> str:
        song = room.now_playing
        settings = room.settings
        score_part = str(room.score) if room.phase == "SCORE" else ""
        return (
            f"{provider_id}:{settings.ai_dj_language}:{settings.ai_dj_style}:"
            f"{settings.ai_dj_gender}:{room.phase}:{song.id}:{score_part}"
        )

    @staticmethod
    def _room_settings(room: Any) -> tuple[str, str, str, str]:
        settings = room.settings
        language = (
            settings.ai_dj_language
            if settings.ai_dj_language in LANGUAGES
            else "taglish"
        )
        style = settings.ai_dj_style if settings.ai_dj_style in STYLES else "sarcastic"
        gender = settings.ai_dj_gender if settings.ai_dj_gender in GENDERS else "female"
        provider = settings.ai_dj_provider or "auto"
        return provider, language, style, gender

    def ensure_room(self, room: Any) -> None:
        if not self.available:
            return
        provider, language, style, gender = self._room_settings(room)
        provider_id, synth = self.resolve_synthesizer(provider, language)
        song = room.now_playing
        eligible = (
            bool(room.settings.ai_dj_enabled)
            and room.phase in DJ_PHASES
            and song is not None
            and synth is not None
            and provider_id is not None
        )
        existing = self._tasks.get(room.code)
        if not eligible:
            if existing is not None:
                self._cancel_task(room.code)
        else:
            assert provider_id is not None and synth is not None
            key = self._room_key(room, provider_id)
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
                    language=language,
                    style=style,
                )
                task = asyncio.create_task(
                    self._generate(
                        room,
                        key,
                        text,
                        phase=room.phase,
                        provider_id=provider_id,
                        synth=synth,
                        language=language,
                        style=style,
                        gender=gender,
                    )
                )
                self._tasks[room.code] = task
                task.add_done_callback(
                    lambda done, code=room.code: self._task_done(code, done)
                )

        if not room.settings.ai_dj_enabled or synth is None or provider_id is None:
            return
        # Pre-synthesize the upcoming song's countdown clip during the current
        # song so the 5-second NEXT countdown can play immediately.
        if room.queue:
            upcoming = room.queue[0]
            if upcoming is not room.now_playing:
                next_text = build_announcement_text(
                    "NEXT",
                    upcoming.title,
                    upcoming.added_by,
                    None,
                    language=language,
                    style=style,
                )
                self._ensure_prewarm(
                    next_text,
                    phase="NEXT",
                    provider_id=provider_id,
                    synth=synth,
                    language=language,
                    style=style,
                    gender=gender,
                )
        # Pre-synthesize the current song's score reaction during playback.
        if (
            room.phase == "PLAYBACK"
            and song is not None
            and room.planned_score is not None
        ):
            score_text = build_announcement_text(
                "SCORE",
                song.title,
                song.added_by,
                room.planned_score,
                language=language,
                style=style,
            )
            self._ensure_prewarm(
                score_text,
                phase="SCORE",
                provider_id=provider_id,
                synth=synth,
                language=language,
                style=style,
                gender=gender,
            )

    def _ensure_prewarm(
        self,
        text: str,
        *,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        clip_id = self._clip_id(
            text, phase, provider_id, synth, language, style, gender
        )
        if self.get_clip(clip_id) is not None:
            return
        if clip_id in self._prewarm_tasks or clip_id in self._prewarm_attempted:
            return
        self._prewarm_attempted[clip_id] = None
        while len(self._prewarm_attempted) > MAX_PREWARM_ATTEMPTS:
            self._prewarm_attempted.popitem(last=False)
        task = asyncio.create_task(
            self._prewarm_clip(
                clip_id,
                text,
                phase=phase,
                provider_id=provider_id,
                synth=synth,
                language=language,
                style=style,
                gender=gender,
            )
        )
        self._prewarm_tasks[clip_id] = task
        task.add_done_callback(lambda _done, cid=clip_id: self._prewarm_tasks.pop(cid, None))

    async def _prewarm_clip(
        self,
        clip_id: str,
        text: str,
        *,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        try:
            if self.get_clip(clip_id) is not None:
                return
            data = await asyncio.wait_for(
                synth.synthesize(
                    text,
                    phase=phase,
                    language=language,
                    style=style,
                    gender=gender,
                ),
                timeout=SYNTH_TIMEOUT_SECONDS,
            )
            if data:
                audio_format = detect_audio_format(data) or getattr(
                    synth, "default_audio_format", "wav"
                )
                self._store_clip(clip_id, data, audio_format)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.info("AI DJ prewarm failed (%s): %s", provider_id, exc)

    def _task_done(self, code: str, task: asyncio.Task[None]) -> None:
        if self._tasks.get(code) is task:
            self._tasks.pop(code, None)

    def _cancel_task(self, code: str) -> None:
        task = self._tasks.pop(code, None)
        if task is not None and not task.done():
            task.cancel()

    async def _generate(
        self,
        room: Any,
        key: str,
        text: str,
        *,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        try:
            clip_id = self._clip_id(
                text, phase, provider_id, synth, language, style, gender
            )
            clip = self.get_clip(clip_id)
            if clip is None:
                data = await asyncio.wait_for(
                    synth.synthesize(
                        text,
                        phase=phase,
                        language=language,
                        style=style,
                        gender=gender,
                    ),
                    timeout=SYNTH_TIMEOUT_SECONDS,
                )
                if not data:
                    raise RuntimeError("Empty TTS clip")
                audio_format = detect_audio_format(data) or getattr(
                    synth, "default_audio_format", "wav"
                )
                self._store_clip(clip_id, data, audio_format)
                clip = self.get_clip(clip_id)
            if clip is None:
                raise RuntimeError("TTS clip was not cached")
            settings = room.settings
            if (
                room.dj_key != key
                or not settings.ai_dj_enabled
                or room.phase not in DJ_PHASES
                or room.now_playing is None
                or settings.ai_dj_language != language
                or settings.ai_dj_style != style
                or settings.ai_dj_gender != gender
            ):
                return
            room.dj_announcement = DjAnnouncement(
                id=clip_id,
                phase=room.phase,
                text=text,
                audio_format=clip.format,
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
