from __future__ import annotations

import asyncio
import logging
import time
from contextlib import suppress
from typing import Any

import httpx

logger = logging.getLogger("croonqueue.embeddable")

OEMBED_URL = "https://www.youtube.com/oembed"
CACHE_TTL_SECONDS = 6 * 60 * 60.0
UNKNOWN_CACHE_SECONDS = 60.0
FETCH_TIMEOUT_SECONDS = 4.0
MAX_CACHE_ENTRIES = 4096
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class EmbeddableChecker:
    """Checks whether a YouTube video can play in an embedded iframe.

    Uses YouTube's oEmbed endpoint: 200 means embedding is allowed; 401/403/404
    means it is blocked or unavailable. Transient failures return None so the
    TV keeps the normal iframe-first flow instead of wrongly skipping it.
    """

    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, bool | None]] = {}
        self._inflight: dict[str, asyncio.Task[bool | None]] = {}
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=FETCH_TIMEOUT_SECONDS,
                follow_redirects=True,
                headers={
                    "User-Agent": BROWSER_USER_AGENT,
                    "Accept": "application/json",
                },
            )
        return self._client

    async def close(self) -> None:
        tasks = list(self._inflight.values())
        self._inflight.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._client is not None:
            with suppress(Exception):
                await self._client.aclose()
            self._client = None

    def _remember(self, video_id: str, value: bool | None) -> None:
        now = time.time()
        ttl = CACHE_TTL_SECONDS if value is not None else UNKNOWN_CACHE_SECONDS
        self._cache[video_id] = (now + ttl, value)
        if len(self._cache) > MAX_CACHE_ENTRIES:
            ordered = sorted(self._cache.items(), key=lambda item: item[1][0])
            for key, _ in ordered[: len(self._cache) - MAX_CACHE_ENTRIES]:
                self._cache.pop(key, None)

    async def _fetch(self, video_id: str) -> bool | None:
        value: bool | None = None
        try:
            response = await self._http().get(
                OEMBED_URL,
                params={
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                    "format": "json",
                },
                timeout=FETCH_TIMEOUT_SECONDS,
            )
            status = response.status_code
            if status == 200:
                value = True
            elif status in {401, 403, 404, 410}:
                value = False
            else:
                logger.debug("oEmbed check for %s returned HTTP %s", video_id, status)
        except Exception as exc:  # noqa: BLE001
            logger.debug("oEmbed check for %s failed: %s", video_id, exc)
        finally:
            self._remember(video_id, value)
            current = asyncio.current_task()
            if self._inflight.get(video_id) is current:
                self._inflight.pop(video_id, None)
        return value

    async def check(self, video_id: str) -> bool | None:
        cached = self._cache.get(video_id)
        if cached and cached[0] > time.time():
            return cached[1]
        task = self._inflight.get(video_id)
        if task is None or task.done():
            task = asyncio.create_task(self._fetch(video_id))
            self._inflight[video_id] = task
        try:
            return await task
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            return None
