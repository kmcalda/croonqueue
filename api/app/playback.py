from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from .models import DirectMedia, DirectStreamsResponse

logger = logging.getLogger("croonqueue.playback")

CACHE_TTL_SECONDS = 600.0


class PlaybackResolveError(Exception):
    pass


def direct_playback_enabled() -> bool:
    mode = os.environ.get("PLAYBACK_MODE", "auto").strip().lower()
    return mode not in {"iframe", "off", "0", "false", "disabled"}


def browser_resolver_enabled() -> bool:
    value = os.environ.get("BROWSER_RESOLVER", "1").strip().lower()
    return value not in {"iframe", "off", "0", "false", "disabled", "no"}


def iframe_first_enabled() -> bool:
    value = os.environ.get("IFRAME_FIRST", "1").strip().lower()
    return value not in {"off", "0", "false", "disabled", "no"}


def _is_none(value: Any) -> bool:
    return value is None or str(value).lower() in {"none", ""}


def _video_score(fmt: dict[str, Any]) -> tuple[int, int, float]:
    ext = str(fmt.get("ext") or "").lower()
    vcodec = str(fmt.get("vcodec") or "").lower()
    mp4_h264 = 1 if ext == "mp4" and vcodec.startswith("avc1") else 0
    height = int(fmt.get("height") or 0)
    tbr = float(fmt.get("tbr") or 0)
    return (mp4_h264, height, tbr)


def _audio_score(fmt: dict[str, Any]) -> tuple[int, float]:
    ext = str(fmt.get("ext") or "").lower()
    acodec = str(fmt.get("acodec") or "").lower()
    is_m4a = 1 if ext in {"m4a", "mp4"} and acodec.startswith("mp4a") else 0
    abr = float(fmt.get("abr") or fmt.get("tbr") or 0)
    return (is_m4a, abr)


def select_direct_streams(video_id: str, info: dict[str, Any]) -> DirectStreamsResponse:
    formats = info.get("formats") or []
    if not isinstance(formats, list):
        formats = []

    def is_direct_http(fmt: dict[str, Any]) -> bool:
        protocol = str(fmt.get("protocol") or "").lower()
        if "m3u8" in protocol or "hls" in protocol:
            return False
        if fmt.get("fragments"):
            return False
        url = str(fmt.get("url") or "")
        return url.startswith("https://") or url.startswith("http://")

    video_candidates = [
        fmt
        for fmt in formats
        if isinstance(fmt, dict)
        and is_direct_http(fmt)
        and not _is_none(fmt.get("vcodec"))
        and _is_none(fmt.get("acodec"))
    ]
    audio_candidates = [
        fmt
        for fmt in formats
        if isinstance(fmt, dict)
        and is_direct_http(fmt)
        and _is_none(fmt.get("vcodec"))
        and not _is_none(fmt.get("acodec"))
    ]
    if not video_candidates or not audio_candidates:
        raise PlaybackResolveError("No usable video/audio streams found")

    preferred_video = [
        fmt for fmt in video_candidates if not fmt.get("height") or int(fmt["height"]) <= 1080
    ]
    video = max(preferred_video or video_candidates, key=_video_score)
    audio = max(audio_candidates, key=_audio_score)

    def mime(fmt: dict[str, Any], kind: str) -> str:
        if fmt.get("mime_type"):
            return str(fmt["mime_type"])
        ext = str(fmt.get("ext") or ("mp4" if kind == "video" else "m4a")).lower()
        return f"{kind}/{ext}"

    duration = info.get("duration")
    duration_ms = int(round(float(duration) * 1000)) if isinstance(duration, (int, float)) else 0
    return DirectStreamsResponse(
        video_id=video_id,
        title=str(info.get("title") or ""),
        duration_ms=max(0, duration_ms),
        video=DirectMedia(url=str(video["url"]), mime_type=mime(video, "video")),
        audio=DirectMedia(url=str(audio["url"]), mime_type=mime(audio, "audio")),
    )


def _preflight_direct_streams(response: DirectStreamsResponse) -> None:
    """Verify googlevideo accepts the same open-ended Range media elements send."""
    import httpx

    chrome_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )
    urls = [response.video.url]
    if response.audio.url != response.video.url:
        urls.append(response.audio.url)
    try:
        with httpx.Client(
            timeout=5.0,
            follow_redirects=True,
            headers={"User-Agent": chrome_ua},
        ) as client:
            for url in urls:
                with client.stream("GET", url, headers={"Range": "bytes=0-"}) as probe:
                    if probe.status_code not in {200, 206}:
                        raise PlaybackResolveError(
                            f"Direct media rejected range request ({probe.status_code})"
                        )
    except PlaybackResolveError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PlaybackResolveError(f"Direct media preflight failed: {exc}") from exc


class PlaybackResolver:
    """Resolve YouTube video/audio URLs locally via yt-dlp.

    Extraction runs from the CroonQueue host's network. On residential IPs
    this can yield direct googlevideo URLs; URLs that reject the open-ended
    Range request media elements send are rejected so the TV falls through to
    the public proxy resolver. On datacenter IPs (e.g. Render) extraction will
    usually fail and the TV falls back to the official IFrame player.
    """

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, DirectStreamsResponse]] = {}
        self._lock = threading.Lock()

    def resolve(self, video_id: str) -> DirectStreamsResponse:
        now = time.time()
        with self._lock:
            cached = self._cache.get(video_id)
            if cached and cached[0] > now:
                return cached[1]
            if cached:
                self._cache.pop(video_id, None)
        try:
            import yt_dlp

            options = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noplaylist": True,
                "socket_timeout": 15,
                "retries": 1,
                "extractor_retries": 1,
                "cachedir": False,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={video_id}", download=False
                )
            if not isinstance(info, dict):
                raise PlaybackResolveError("No video info returned")
            response = select_direct_streams(video_id, info)
            _preflight_direct_streams(response)
        except PlaybackResolveError:
            raise
        except Exception as exc:
            logger.warning("Direct resolve failed for %s: %s", video_id, exc)
            raise PlaybackResolveError(str(exc)) from exc
        with self._lock:
            self._cache[video_id] = (time.time() + CACHE_TTL_SECONDS, response)
        return response
