from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .models import SearchResult

logger = logging.getLogger("croonqueue.search")

INNERTUBE_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
CLIENT_VERSION = "2.20241201.00.00"
SEARCH_URL = f"https://www.youtube.com/youtubei/v1/search?key={INNERTUBE_KEY}&prettyPrint=false"
SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
SEARCH_LANGUAGE = "en"
SEARCH_REGION = "PH"

REQUIRED_TERMS = re.compile(
    r"karaoke|instrumental|minus[\s-]?one|backing[\s-]?track|videoke|sing[\s-]?along",
    re.IGNORECASE,
)
LYRICS_TERMS = re.compile(r"\blyrics?\b", re.IGNORECASE)
OFFICIAL_QUERY_TERMS = re.compile(
    r"\bofficial\b|\bmusic\s+video\b|\bmv\b|\bvevo\b", re.IGNORECASE
)
REJECTED_TERMS = re.compile(
    r"\breaction\b|\btutorial\b|\blesson\b|\bconcert\b|\binterview\b|\breview\b|"
    r"\bunboxing\b|\bbehind the scenes\b|\bmaking of\b",
    re.IGNORECASE,
)
DURATION_RE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$")
SEARCH_MODES = ("karaoke", "lyrics", "music_video")
DEFAULT_SEARCH_MODE = "karaoke"


@dataclass
class SearchPage:
    results: list[SearchResult] = field(default_factory=list)
    next_token: str | None = None


class SearchProvider(Protocol):
    async def search_page(
        self,
        query: str,
        continuation: str | None = None,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPage: ...

    async def suggest(self, query: str) -> list[str]: ...


class SearchUnavailable(Exception):
    pass


def is_karaoke(title: str, channel: str) -> bool:
    haystack = f"{title} {channel}"
    return bool(REQUIRED_TERMS.search(haystack)) and not REJECTED_TERMS.search(haystack)


def is_lyrics(title: str, channel: str) -> bool:
    haystack = f"{title} {channel}"
    return bool(LYRICS_TERMS.search(haystack)) and not REJECTED_TERMS.search(haystack)


def is_music_video_candidate(title: str, channel: str) -> bool:
    haystack = f"{title} {channel}"
    return (
        not REJECTED_TERMS.search(haystack)
        and not REQUIRED_TERMS.search(haystack)
        and not LYRICS_TERMS.search(haystack)
    )


def result_matches_mode(title: str, channel: str, mode: str = DEFAULT_SEARCH_MODE) -> bool:
    if mode == "lyrics":
        return is_lyrics(title, channel)
    if mode == "music_video":
        return is_music_video_candidate(title, channel)
    return is_karaoke(title, channel)


def build_search_query(query: str, mode: str = DEFAULT_SEARCH_MODE) -> str:
    """Bias plain song/artist searches toward the selected result mode.

    The result filters are strict, so a query like "Tattoo" would otherwise be
    filtered down to zero because generic YouTube results rarely mention
    karaoke/lyrics/official terms in their title/channel.
    """
    cleaned = query.strip()
    if not cleaned:
        return cleaned
    if mode == "lyrics":
        return cleaned if LYRICS_TERMS.search(cleaned) else f"{cleaned} lyrics"
    if mode == "music_video":
        return cleaned if OFFICIAL_QUERY_TERMS.search(cleaned) else f"{cleaned} official music video"
    if REQUIRED_TERMS.search(cleaned):
        return cleaned
    return f"{cleaned} karaoke"


def parse_duration_seconds(text: str | None) -> int:
    if not text:
        return 0
    text = text.strip()
    match = DURATION_RE.match(text)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    return hours * 3600 + minutes * 60 + seconds


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    if "simpleText" in value:
        return str(value["simpleText"])
    if "runs" in value and isinstance(value["runs"], list):
        return "".join(str(run.get("text", "")) for run in value["runs"] if isinstance(run, dict))
    if "content" in value:
        return _text(value["content"])
    return ""


def _thumbnail(video_id: str, thumbnails: Any) -> str:
    if isinstance(thumbnails, list) and thumbnails:
        best = thumbnails[-1]
        if isinstance(best, dict) and best.get("url"):
            return str(best["url"])
    if isinstance(thumbnails, dict):
        for key in ("sources", "thumbnails"):
            nested = thumbnails.get(key)
            if isinstance(nested, list) and nested:
                candidate = nested[-1]
                if isinstance(candidate, dict) and candidate.get("url"):
                    return str(candidate["url"])
    return f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"


def _video_from_renderer(
    renderer: dict[str, Any], mode: str = DEFAULT_SEARCH_MODE
) -> SearchResult | None:
    video_id = renderer.get("videoId")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return None
    title = _text(renderer.get("title"))
    channel = (
        _text(renderer.get("ownerText"))
        or _text(renderer.get("longBylineText"))
        or _text(renderer.get("shortBylineText"))
    )
    duration_text = _text(renderer.get("lengthText"))
    if not duration_text:
        overlays = renderer.get("thumbnailOverlays")
        if isinstance(overlays, list):
            for overlay in overlays:
                if not isinstance(overlay, dict):
                    continue
                status = overlay.get("thumbnailOverlayTimeStatusRenderer")
                if isinstance(status, dict):
                    duration_text = _text(status.get("text"))
                    if duration_text:
                        break
    duration = parse_duration_seconds(duration_text)
    if not result_matches_mode(title, channel, mode):
        return None
    thumbnail = _thumbnail(video_id, (renderer.get("thumbnail") or {}).get("thumbnails"))
    return SearchResult(
        video_id=video_id,
        title=title or "Untitled",
        channel=channel or "YouTube",
        thumbnail_url=thumbnail,
        duration_seconds=duration,
    )


def _video_from_lockup(
    renderer: dict[str, Any], mode: str = DEFAULT_SEARCH_MODE
) -> SearchResult | None:
    """Best-effort support for YouTube's newer lockupViewModel search cards."""
    video_id = renderer.get("contentId")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return None
    metadata = renderer.get("metadata") or {}
    lockup = metadata.get("lockupMetadataViewModel") or {}
    title = _text(lockup.get("title"))
    channel = ""
    duration_text = ""
    meta_vm = lockup.get("metadata") or {}
    content_vm = meta_vm.get("contentMetadataViewModel") or {}
    for row in content_vm.get("metadataRows", []) or []:
        if not isinstance(row, dict):
            continue
        for part in row.get("metadataParts", []) or []:
            if not isinstance(part, dict):
                continue
            text = _text(part.get("text"))
            if not channel and text and not DURATION_RE.match(text):
                channel = text
            if not duration_text and DURATION_RE.match(text):
                duration_text = text
    if not duration_text:
        for overlay in (renderer.get("contentImage") or {}).get("thumbnailViewModel", {}).get(
            "overlays", []
        ) or []:
            if not isinstance(overlay, dict):
                continue
            badge = overlay.get("thumbnailOverlayBadgeViewModel") or {}
            for badge_item in badge.get("thumbnailBadges", []) or []:
                if isinstance(badge_item, dict):
                    candidate = _text((badge_item.get("thumbnailBadgeViewModel") or {}).get("text"))
                    if DURATION_RE.match(candidate):
                        duration_text = candidate
                        break
    duration = parse_duration_seconds(duration_text)
    if not result_matches_mode(title, channel, mode):
        return None
    thumbnail = _thumbnail(video_id, renderer.get("contentImage"))
    return SearchResult(
        video_id=video_id,
        title=title or "Untitled",
        channel=channel or "YouTube",
        thumbnail_url=thumbnail,
        duration_seconds=duration,
    )


def _continuation_token(renderer: dict[str, Any]) -> str | None:
    command = renderer.get("continuationCommand")
    if not isinstance(command, dict) and isinstance(renderer.get("continuationEndpoint"), dict):
        command = renderer["continuationEndpoint"].get("continuationCommand")
    if isinstance(command, dict):
        token = command.get("token")
        if isinstance(token, str) and token:
            return token
    return None


def parse_search_response(
    payload: dict[str, Any], mode: str = DEFAULT_SEARCH_MODE
) -> SearchPage:
    results: list[SearchResult] = []
    seen: set[str] = set()
    next_token: str | None = None

    contents = (
        payload.get("contents", {})
        .get("twoColumnSearchResultsRenderer", {})
        .get("primaryContents", {})
        .get("sectionListRenderer", {})
        .get("contents", [])
    )
    if not isinstance(contents, list):
        contents = []
    sections = list(contents)
    # Continuation responses return their items via commands, not contents.
    for command in payload.get("onResponseReceivedCommands", []) or []:
        if not isinstance(command, dict):
            continue
        action = command.get("appendContinuationItemsAction")
        if isinstance(action, dict):
            items = action.get("continuationItems")
            if isinstance(items, list):
                sections.extend(items)

    def handle_item(item: dict[str, Any]) -> None:
        nonlocal next_token
        if not isinstance(item, dict):
            return
        if "videoRenderer" in item and isinstance(item["videoRenderer"], dict):
            result = _video_from_renderer(item["videoRenderer"], mode)
            if result and result.video_id not in seen:
                seen.add(result.video_id)
                results.append(result)
        elif "lockupViewModel" in item and isinstance(item["lockupViewModel"], dict):
            result = _video_from_lockup(item["lockupViewModel"], mode)
            if result and result.video_id not in seen:
                seen.add(result.video_id)
                results.append(result)
        elif "continuationItemRenderer" in item and isinstance(
            item["continuationItemRenderer"], dict
        ):
            token = _continuation_token(item["continuationItemRenderer"])
            if token:
                next_token = token

    for section in sections:
        if not isinstance(section, dict):
            continue
        if "itemSectionRenderer" in section:
            section_contents = (section["itemSectionRenderer"] or {}).get("contents", [])
            if isinstance(section_contents, list):
                for item in section_contents:
                    handle_item(item)
        elif "shelfRenderer" in section:
            shelf_contents = (
                (section["shelfRenderer"] or {}).get("content", {}).get("verticalListRenderer", {})
            ).get("items", [])
            if isinstance(shelf_contents, list):
                for item in shelf_contents:
                    handle_item(item)
        else:
            handle_item(section)

    return SearchPage(results=results, next_token=next_token)


class InnerTubeSearchProvider:
    """Minimal InnerTube WEB search client.

    This is intentionally isolated so it can be replaced if Render's datacenter
    IP is blocked from YouTube search. Playback does not use this module.
    """

    def __init__(self, timeout: float = 12.0):
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "en-US,en;q=0.9",
                    "Origin": "https://www.youtube.com",
                    "Referer": "https://www.youtube.com/",
                },
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def search_page(
        self,
        query: str,
        continuation: str | None = None,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPage:
        body: dict[str, Any] = {
            "context": {
                "client": {
                    "clientName": "WEB",
                    "clientVersion": CLIENT_VERSION,
                    "hl": SEARCH_LANGUAGE,
                    "gl": SEARCH_REGION,
                }
            }
        }
        if continuation:
            body["continuation"] = continuation
        else:
            body["query"] = build_search_query(query, mode)
        try:
            response = await self._http().post(SEARCH_URL, json=body)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("YouTube search failed: %s", exc)
            raise SearchUnavailable("YouTube search failed") from exc
        return parse_search_response(payload, mode)

    async def suggest(self, query: str) -> list[str]:
        try:
            response = await self._http().get(
                SUGGEST_URL,
                params={
                    "client": "firefox",
                    "ds": "yt",
                    "hl": SEARCH_LANGUAGE,
                    "gl": SEARCH_REGION.lower(),
                    "q": query,
                },
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("YouTube suggest failed: %s", exc)
            raise SearchUnavailable("YouTube suggest failed") from exc
        return parse_suggest_response(payload)


def parse_suggest_response(payload: Any) -> list[str]:
    if not isinstance(payload, list) or len(payload) < 2:
        return []
    raw_suggestions = payload[1]
    if not isinstance(raw_suggestions, list):
        return []
    suggestions: list[str] = []
    seen: set[str] = set()
    for item in raw_suggestions:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            suggestions.append(cleaned)
        if len(suggestions) >= 10:
            break
    return suggestions


class FakeSearchProvider:
    """Deterministic provider for tests and offline UI work."""

    async def suggest(self, query: str) -> list[str]:
        cleaned = query.strip()
        return [f"{cleaned} karaoke", f"{cleaned} karaoke version", f"{cleaned} instrumental"]

    async def search_page(
        self,
        query: str,
        continuation: str | None = None,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPage:
        base = 0 if continuation is None else int(continuation)
        if mode == "lyrics":
            title_suffix = "Lyrics"
            channel = "Fake Lyrics"
            hash_key = f"{mode}:{query}:{base}"
        elif mode == "music_video":
            title_suffix = "Official Music Video"
            channel = "Fake VEVO"
            hash_key = f"{mode}:{query}:{base}"
        else:
            title_suffix = "Karaoke"
            channel = "Fake Karaoke"
            hash_key = f"{query}:{base}"
        items = []
        for offset in range(15):
            index = base + offset
            if mode == "karaoke":
                video_id = hashlib.sha1(f"{query}:{index}".encode()).hexdigest()[:11]
            else:
                video_id = hashlib.sha1(f"{hash_key}:{offset}".encode()).hexdigest()[:11]
            items.append(
                SearchResult(
                    video_id=video_id,
                    title=f"{query} {title_suffix} #{index + 1}",
                    channel=channel,
                    thumbnail_url=f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
                    duration_seconds=180 + index,
                )
            )
        return SearchPage(results=items, next_token=str(base + 15))
