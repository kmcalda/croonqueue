from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .models import DirectMedia, PublicResolveResponse

logger = logging.getLogger("croonqueue.public_resolve")

INVIDIOUS_INSTANCES = (
    "https://yt.chocolatemoo53.com",
    "https://eu.yt.chocolatemoo53.com",
)
PIPED_INSTANCES = (
    "https://api.piped.private.coffee",
    "https://pipedapi.ducks.party",
)
CACHE_TTL_SECONDS = 300.0
INSTANCE_COOLDOWN_SECONDS = 30.0
FETCH_TIMEOUT_SECONDS = 5.0
QUALITY_GRACE_SECONDS = 1.2
DEFAULT_MAX_HEIGHT = 1080
INVIDIOUS_COMPANION_BASE_URL = "https://yt.chocolatemoo53.com"
LATE_PROBE_THRESHOLD_BYTES = 1024 * 1024
TAIL_PROBE_BYTES = 1024


class PublicResolveError(Exception):
    pass


def public_relay_enabled() -> bool:
    value = os.environ.get("PUBLIC_RELAY", "1").strip().lower()
    return value not in {"off", "0", "false", "disabled", "no"}


def _is_http_url(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def _is_companion_media_url(value: Any) -> bool:
    if not _is_http_url(value):
        return False
    try:
        path = urlsplit(str(value)).path.lower()
    except ValueError:
        return False
    return "/companion/" in path


def _is_googlevideo_url(value: Any) -> bool:
    if not _is_http_url(value):
        return False
    try:
        host = (urlsplit(str(value)).hostname or "").lower()
    except ValueError:
        return False
    return host == "googlevideo.com" or host.endswith(".googlevideo.com")


def _is_videoplayback_proxy_url(value: Any) -> bool:
    if not _is_http_url(value):
        return False
    if _is_googlevideo_url(value):
        return False
    try:
        path = urlsplit(str(value)).path.lower()
    except ValueError:
        return False
    return "/videoplayback" in path


def _parse_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _content_range_total(value: Any) -> int:
    text = str(value or "")
    if "/" not in text:
        return 0
    return _parse_int(text.rsplit("/", 1)[1].strip())


def _content_length_from_url(url: str) -> int:
    try:
        query = parse_qs(urlsplit(url).query)
    except ValueError:
        return 0
    values = query.get("clen")
    return _parse_int(values[0]) if values else 0


def _parse_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _invidious_height(fmt: dict[str, Any]) -> int:
    label = str(fmt.get("qualityLabel") or "")
    match = re.search(r"(\d+)", label)
    if match:
        return int(match.group(1))
    height = _parse_int(fmt.get("height"))
    return height if height > 0 else 0


def parse_invidious_video(
    data: dict[str, Any],
    video_id: str,
    instance: str,
    *,
    max_height: int = DEFAULT_MAX_HEIGHT,
    companion_base: str | None = None,
) -> PublicResolveResponse:
    formats = data.get("adaptiveFormats")
    if not isinstance(formats, list) or not formats:
        raise PublicResolveError("No adaptive formats from public resolver")

    def usable(fmt: Any) -> bool:
        return isinstance(fmt, dict) and _is_http_url(fmt.get("url"))

    def prefer_playable(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # The legacy Invidious /videoplayback proxy supports Range requests and
        # full-length streaming; companion SABR URLs can stop after ~60s.
        proxy = [
            fmt for fmt in candidates if _is_videoplayback_proxy_url(fmt.get("url"))
        ]
        if proxy:
            return proxy
        companion = [
            fmt for fmt in candidates if _is_companion_media_url(fmt.get("url"))
        ]
        return companion or candidates

    video_candidates = prefer_playable(
        [
            fmt
            for fmt in formats
            if usable(fmt) and str(fmt.get("type") or "").startswith("video/")
        ]
    )
    audio_candidates = prefer_playable(
        [
            fmt
            for fmt in formats
            if usable(fmt) and str(fmt.get("type") or "").startswith("audio/")
        ]
    )
    if not video_candidates or not audio_candidates:
        raise PublicResolveError("Public resolver did not return video and audio streams")

    within_cap = [
        fmt
        for fmt in video_candidates
        if _invidious_height(fmt) == 0 or _invidious_height(fmt) <= max_height
    ]
    pool = within_cap or video_candidates

    def video_score(fmt: dict[str, Any]) -> tuple[int, int, float]:
        type_value = str(fmt.get("type") or "").lower()
        h264 = 1 if "avc1" in type_value and "mp4" in type_value else 0
        return (h264, _invidious_height(fmt), _parse_float(fmt.get("bitrate")))

    def audio_score(fmt: dict[str, Any]) -> tuple[int, float]:
        type_value = str(fmt.get("type") or "").lower()
        m4a = 1 if "audio/mp4" in type_value or "mp4a" in type_value else 0
        return (m4a, _parse_float(fmt.get("bitrate")))

    video = max(pool, key=video_score)
    audio = max(audio_candidates, key=audio_score)
    length = _parse_float(data.get("lengthSeconds"))
    duration_ms = int(round(length * 1000)) if length > 0 else 0

    def mime(fmt: dict[str, Any], fallback: str) -> str:
        raw = str(fmt.get("type") or fallback)
        return raw.split(";")[0].strip() or fallback

    def companion_media(
        fmt: dict[str, Any], kind: str, fallback_mime: str
    ) -> DirectMedia:
        raw_url = str(fmt["url"])
        raw_type = str(fmt.get("type") or fallback_mime)
        if (
            companion_base
            and not _is_videoplayback_proxy_url(raw_url)
            and not _is_companion_media_url(raw_url)
        ):
            query = urlencode(
                {
                    "video_id": video_id,
                    "itag": fmt.get("itag", ""),
                    "is_audio": "1" if kind == "audio" else "0",
                    "sabr_url": raw_url,
                    "mime": raw_type,
                }
            )
            raw_url = f"{companion_base}/companion/sabr-segment?{query}"
        return DirectMedia(url=raw_url, mime_type=mime(fmt, fallback_mime))

    return PublicResolveResponse(
        video_id=video_id,
        title=str(data.get("title") or ""),
        duration_ms=duration_ms,
        video=companion_media(video, "video", "video/mp4"),
        audio=companion_media(audio, "audio", "audio/mp4"),
        provider="invidious",
        instance=instance,
        height=_invidious_height(video),
        muxed=False,
    )


def _piped_stream_url(stream: dict[str, Any]) -> str | None:
    url = stream.get("url")
    if _is_http_url(url):
        return str(url)
    proxy = stream.get("proxyUrl")
    if _is_http_url(proxy):
        return str(proxy)
    return None


def _piped_height(stream: dict[str, Any]) -> int:
    height = _parse_int(stream.get("height"))
    if height > 0:
        return height
    label = str(stream.get("quality") or "")
    match = re.search(r"(\d+)", label)
    return int(match.group(1)) if match else 0


def _piped_bitrate(stream: dict[str, Any]) -> float:
    return _parse_float(stream.get("bitrate"))


def _is_piped_mp4_video(stream: dict[str, Any], url: str) -> bool:
    mime = str(stream.get("mimeType") or "").lower()
    fmt = str(stream.get("format") or "").lower()
    quality = str(stream.get("quality") or "").lower()
    if not mime.startswith("video/mp4") and fmt not in {"mp4", "mpeg_4"}:
        return False
    if "hls" in fmt or "mpegurl" in mime or "hls" in quality:
        return False
    if "lbry" in quality or "odycdn.com" in url:
        return False
    return True


def _is_piped_mp4_audio(stream: dict[str, Any], url: str) -> bool:
    mime = str(stream.get("mimeType") or "").lower()
    fmt = str(stream.get("format") or "").lower()
    if "odycdn.com" in url:
        return False
    return (
        mime.startswith("audio/mp4")
        or "mp4a" in mime
        or fmt in {"m4a", "mp4"}
    )


def parse_piped_video(
    data: dict[str, Any],
    video_id: str,
    instance: str,
    *,
    max_height: int = DEFAULT_MAX_HEIGHT,
    allow_muxed: bool = True,
) -> PublicResolveResponse:
    if data.get("error"):
        raise PublicResolveError(f"Piped resolver error: {str(data['error'])[:200]}")
    video_streams = data.get("videoStreams")
    audio_streams = data.get("audioStreams")
    if not isinstance(video_streams, list):
        video_streams = []
    if not isinstance(audio_streams, list):
        audio_streams = []

    adaptive_video: list[tuple[tuple[int, int, float], str, int]] = []
    for stream in video_streams:
        if not isinstance(stream, dict) or stream.get("videoOnly") is not True:
            continue
        url = _piped_stream_url(stream)
        if not url or not _is_piped_mp4_video(stream, url):
            continue
        height = _piped_height(stream)
        if height > 0 and height > max_height:
            continue
        codec = str(stream.get("codec") or "").lower()
        type_value = f"{stream.get('mimeType') or ''} {stream.get('format') or ''}".lower()
        avc = 1 if "avc" in codec or "avc1" in type_value else 0
        adaptive_video.append(
            ((avc, height, _piped_bitrate(stream)), url, height)
        )

    adaptive_audio: list[tuple[float, str]] = []
    for stream in audio_streams:
        if not isinstance(stream, dict):
            continue
        url = _piped_stream_url(stream)
        if not url or not _is_piped_mp4_audio(stream, url):
            continue
        adaptive_audio.append((_piped_bitrate(stream), url))

    length = _parse_float(data.get("duration"))
    duration_ms = int(round(length * 1000)) if length > 0 else 0
    title = str(data.get("title") or "")

    if adaptive_video and adaptive_audio:
        video = max(adaptive_video, key=lambda item: item[0])
        audio = max(adaptive_audio, key=lambda item: item[0])
        return PublicResolveResponse(
            video_id=video_id,
            title=title,
            duration_ms=duration_ms,
            video=DirectMedia(url=video[1], mime_type="video/mp4"),
            audio=DirectMedia(url=audio[1], mime_type="audio/mp4"),
            provider="piped",
            instance=instance,
            height=video[2],
            muxed=False,
        )

    if allow_muxed:
        muxed_candidates: list[tuple[int, str]] = []
        for stream in video_streams:
            if not isinstance(stream, dict) or stream.get("videoOnly") is True:
                continue
            url = _piped_stream_url(stream)
            if not url or not _is_piped_mp4_video(stream, url):
                continue
            height = _piped_height(stream)
            if height > 0 and height > max_height:
                continue
            muxed_candidates.append((height, url))
        if muxed_candidates:
            height, url = max(muxed_candidates, key=lambda item: item[0])
            return PublicResolveResponse(
                video_id=video_id,
                title=title,
                duration_ms=duration_ms,
                video=DirectMedia(url=url, mime_type="video/mp4"),
                audio=DirectMedia(url=url, mime_type="audio/mp4"),
                provider="piped",
                instance=instance,
                height=height,
                muxed=True,
            )

    raise PublicResolveError("Piped resolver did not return playable MP4 streams")


def _quality(result: PublicResolveResponse) -> tuple[int, int]:
    return (0 if result.muxed else 1, result.height or 0)


class PublicResolver:
    """Server-side metadata fetcher for public Invidious/Piped resolvers.

    Only resolver metadata JSON is fetched from allowlisted public instances;
    media bytes are still loaded directly by the TV browser.
    """

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._invidious_cache: dict[str, tuple[float, dict[str, Any], str]] = {}
        self._invidious_local_cache: dict[str, tuple[float, dict[str, Any], str]] = {}
        self._piped_cache: dict[str, tuple[float, dict[str, Any], str]] = {}
        self._cooldowns: dict[str, float] = {}

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=FETCH_TIMEOUT_SECONDS,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json",
                },
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _fetch_json(self, url: str) -> dict[str, Any]:
        response = await self._http().get(url, timeout=FETCH_TIMEOUT_SECONDS)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise PublicResolveError("Resolver returned invalid JSON")
        return payload

    async def _race_instances(
        self,
        instances: list[str],
        fetch_one: Callable[[str], Awaitable[dict[str, Any]]],
    ) -> tuple[dict[str, Any], str]:
        now = time.time()
        healthy = [inst for inst in instances if self._cooldowns.get(inst, 0) <= now]
        candidates = healthy or instances
        tasks = {
            asyncio.create_task(fetch_one(instance)): instance
            for instance in candidates
        }
        pending = set(tasks)
        errors: list[Exception] = []
        try:
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    instance = tasks[task]
                    try:
                        data = task.result()
                        self._cooldowns.pop(instance, None)
                        return data, instance
                    except Exception as exc:  # noqa: BLE001
                        errors.append(exc)
                        self._cooldowns[instance] = time.time() + INSTANCE_COOLDOWN_SECONDS
            raise PublicResolveError(
                f"All public instances failed: {errors[0] if errors else 'unknown error'}"
            )
        finally:
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def _probe_media(
        self,
        url: str,
        range_header: str | None,
    ) -> tuple[int, httpx.Headers, str] | None:
        headers = {"Range": range_header} if range_header else {}
        try:
            async with self._http().stream(
                "GET",
                url,
                headers=headers,
                timeout=FETCH_TIMEOUT_SECONDS,
            ) as response:
                return response.status_code, response.headers, str(response.url)
        except Exception:  # noqa: BLE001
            return None

    async def _resolve_media_url(self, url: str) -> str | None:
        if not _is_http_url(url):
            return None
        # Verify what real players need: a bounded first chunk, an open-ended
        # initial request (ExoPlayer / HTMLMediaElement omit Range), and for
        # larger files a bounded request near the end. Some public Invidious
        # backends serve the first megabyte(s) and then return 403 for the rest,
        # which a tiny first-byte preflight alone does not catch.
        bounded, initial = await asyncio.gather(
            self._probe_media(url, "bytes=0-1023"),
            self._probe_media(url, None),
        )
        if bounded is None or bounded[0] not in {200, 206}:
            return None
        if initial is None or initial[0] not in {200, 206}:
            return None
        total = _content_range_total(bounded[1].get("content-range"))
        if total <= 0:
            total = _content_length_from_url(url)
        if total <= 0 and bounded[0] == 200:
            total = _parse_int(bounded[1].get("content-length"))
        if total <= 0 and initial[0] == 200:
            total = _parse_int(initial[1].get("content-length"))
        if total > LATE_PROBE_THRESHOLD_BYTES:
            start = max(0, total - TAIL_PROBE_BYTES)
            tail = await self._probe_media(url, f"bytes={start}-{total - 1}")
            if tail is None or tail[0] not in {200, 206}:
                return None
        return initial[2]

    async def _media_url_reachable(self, url: str) -> bool:
        return await self._resolve_media_url(url) is not None

    async def _result_media_reachable(self, result: PublicResolveResponse) -> bool:
        urls = (
            [result.video.url]
            if result.muxed or result.video.url == result.audio.url
            else [result.video.url, result.audio.url]
        )
        checks = await asyncio.gather(*(self._media_url_reachable(url) for url in urls))
        return all(checks)



    async def _invidious_metadata(
        self,
        video_id: str,
        *,
        max_height: int,
        force: bool,
        local: bool,
    ) -> tuple[dict[str, Any], str]:
        cache = self._invidious_local_cache if local else self._invidious_cache
        if force:
            cache.pop(video_id, None)
        cached = cache.get(video_id)
        if cached and cached[0] > time.time():
            return cached[1], cached[2]
        if cached:
            cache.pop(video_id, None)

        suffix = "?local=true" if local else ""

        async def fetch_one(instance: str) -> dict[str, Any]:
            data = await self._fetch_json(
                f"{instance}/api/v1/videos/{video_id}{suffix}"
            )
            parse_invidious_video(data, video_id, instance, max_height=max_height)
            return data

        data, instance = await self._race_instances(list(INVIDIOUS_INSTANCES), fetch_one)
        cache[video_id] = (time.time() + CACHE_TTL_SECONDS, data, instance)
        return data, instance

    async def _resolve_invidious_local(
        self,
        video_id: str,
        *,
        max_height: int,
        force: bool,
    ) -> PublicResolveResponse | None:
        """Resolve via Invidious /videoplayback, trying every healthy instance.

        Instances race metadata fetches in completion order; the first instance
        whose media passes full-stream probes wins. A previously cached winner
        is reused unless it no longer validates. Keep the pre-redirect URL so
        the TV browser follows the instance redirect itself.
        """
        if force:
            self._invidious_local_cache.pop(video_id, None)
        cached = self._invidious_local_cache.get(video_id)
        if cached is not None:
            if cached[0] <= time.time():
                self._invidious_local_cache.pop(video_id, None)
            else:
                try:
                    cached_result = parse_invidious_video(
                        cached[1], video_id, cached[2], max_height=max_height
                    )
                except PublicResolveError:
                    cached_result = None
                if cached_result is not None and await self._result_media_reachable(
                    cached_result
                ):
                    return cached_result.model_copy(update={"proxied": True})
                self._invidious_local_cache.pop(video_id, None)

        now = time.time()
        healthy = [
            inst
            for inst in INVIDIOUS_INSTANCES
            if self._cooldowns.get(inst, 0) <= now
        ]
        candidates = healthy or list(INVIDIOUS_INSTANCES)
        results: asyncio.Queue[
            tuple[str, dict[str, Any] | None, Exception | None]
        ] = asyncio.Queue()

        async def fetch_one(instance: str) -> None:
            try:
                data = await self._fetch_json(
                    f"{instance}/api/v1/videos/{video_id}?local=true"
                )
                results.put_nowait((instance, data, None))
            except Exception as exc:  # noqa: BLE001
                results.put_nowait((instance, None, exc))

        tasks = [asyncio.create_task(fetch_one(instance)) for instance in candidates]
        try:
            for _ in range(len(candidates)):
                instance, data, error = await results.get()
                if error is not None or data is None:
                    self._cooldowns[instance] = time.time() + INSTANCE_COOLDOWN_SECONDS
                    continue
                try:
                    result = parse_invidious_video(
                        data, video_id, instance, max_height=max_height
                    )
                except Exception:  # noqa: BLE001
                    continue
                if not await self._result_media_reachable(result):
                    continue
                self._cooldowns.pop(instance, None)
                self._invidious_local_cache[video_id] = (
                    time.time() + CACHE_TTL_SECONDS,
                    data,
                    instance,
                )
                return result.model_copy(update={"proxied": True})
            return None
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    async def _resolve_invidious(
        self,
        video_id: str,
        *,
        max_height: int,
        force: bool,
    ) -> PublicResolveResponse:
        # 1) Invidious /videoplayback proxy from ?local=true metadata supports
        # Range requests and full-length streaming.
        local_result = await self._resolve_invidious_local(
            video_id, max_height=max_height, force=force
        )
        if local_result is not None:
            return local_result

        # 2) Direct googlevideo URLs from non-local metadata as fallback.
        direct_data: dict[str, Any] | None = None
        direct_instance: str | None = None
        direct_result: PublicResolveResponse | None = None
        try:
            direct_data, direct_instance = await self._invidious_metadata(
                video_id,
                max_height=max_height,
                force=force,
                local=False,
            )
            direct_result = parse_invidious_video(
                direct_data,
                video_id,
                direct_instance,
                max_height=max_height,
            )
        except PublicResolveError:
            direct_result = None
        if direct_result is not None and await self._result_media_reachable(
            direct_result
        ):
            return direct_result

        # 3) Companion SABR fallback (can stop around the 60s mark, so last).
        companion_result: PublicResolveResponse | None = None
        if direct_data is not None and direct_instance is not None:
            try:
                companion_result = parse_invidious_video(
                    direct_data,
                    video_id,
                    direct_instance,
                    max_height=max_height,
                    companion_base=INVIDIOUS_COMPANION_BASE_URL,
                )
            except PublicResolveError:
                companion_result = None
        if companion_result is not None and await self._result_media_reachable(
            companion_result
        ):
            if _is_companion_media_url(
                companion_result.video.url
            ) or _is_companion_media_url(companion_result.audio.url):
                return companion_result.model_copy(update={"proxied": True})
            return companion_result
        raise PublicResolveError("Invidious media URLs unavailable")

    async def _resolve_piped(
        self,
        video_id: str,
        *,
        max_height: int,
        allow_muxed: bool,
        force: bool,
    ) -> PublicResolveResponse:
        now = time.time()
        cached = self._piped_cache.get(video_id)
        if not force and cached and cached[0] > now:
            return parse_piped_video(
                cached[1],
                video_id,
                cached[2],
                max_height=max_height,
                allow_muxed=allow_muxed,
            )
        if cached:
            self._piped_cache.pop(video_id, None)

        async def fetch_one(instance: str) -> dict[str, Any]:
            data = await self._fetch_json(f"{instance}/streams/{video_id}")
            parse_piped_video(
                data,
                video_id,
                instance,
                max_height=max_height,
                allow_muxed=allow_muxed,
            )
            return data

        data, instance = await self._race_instances(list(PIPED_INSTANCES), fetch_one)
        self._piped_cache[video_id] = (
            time.time() + CACHE_TTL_SECONDS,
            data,
            instance,
        )
        return parse_piped_video(
            data,
            video_id,
            instance,
            max_height=max_height,
            allow_muxed=allow_muxed,
        )

    async def resolve(
        self,
        video_id: str,
        *,
        max_height: int = DEFAULT_MAX_HEIGHT,
        allow_muxed: bool = True,
        force: bool = False,
    ) -> PublicResolveResponse:
        if force:
            self._invidious_cache.pop(video_id, None)
            self._invidious_local_cache.pop(video_id, None)
            self._piped_cache.pop(video_id, None)

        attempts = [
            asyncio.create_task(
                self._resolve_invidious(video_id, max_height=max_height, force=force)
            ),
            asyncio.create_task(
                self._resolve_piped(
                    video_id,
                    max_height=max_height,
                    allow_muxed=allow_muxed,
                    force=force,
                )
            ),
        ]
        pending = set(attempts)
        best: PublicResolveResponse | None = None
        best_quality: tuple[int, int] = (-1, -1)
        grace_deadline: float | None = None
        loop = asyncio.get_running_loop()
        try:
            while pending:
                timeout: float | None = None
                if best is not None and grace_deadline is not None:
                    timeout = max(0.0, grace_deadline - loop.time())
                    if timeout <= 0:
                        break
                done, pending = await asyncio.wait(
                    pending,
                    timeout=timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    break
                for task in done:
                    try:
                        result = task.result()
                    except Exception:  # noqa: BLE001
                        continue
                    quality = _quality(result)
                    if best is None or quality > best_quality:
                        best = result
                        best_quality = quality
                if best is not None and not best.muxed and best.height >= max_height:
                    break
                if best is not None and grace_deadline is None:
                    grace_deadline = loop.time() + QUALITY_GRACE_SECONDS
            if best is None:
                raise PublicResolveError("Public resolvers unavailable")
            return best
        finally:
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
