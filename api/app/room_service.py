from __future__ import annotations

import logging
import math
import random
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Callable

from .ai_dj import (
    ALL_PROVIDERS,
    DEVICE_PROVIDER,
    GENDERS,
    LANGUAGES,
    PHASE_MODES,
    PROVIDER_GENDERS,
    PROVIDER_LANGUAGES,
    STYLE_OPTIONS,
)
from .errors import RoomError
from .models import (
    DjAnnouncement,
    GuestInfo,
    HistoryEntry,
    HostCommand,
    JoinPendingResponse,
    JoinRequestInfo,
    JoinRequestStatusResponse,
    JoinResponse,
    QueueItem,
    RoomSettings,
    RoomSnapshot,
    RotationTurn,
    SearchPageResponse,
    SearchResult,
)
from .search import (
    DEFAULT_SEARCH_MODE,
    SEARCH_MODES,
    SearchPage,
    SearchProvider,
    SearchUnavailable,
)

MAX_GUESTS = 20
MIN_SONGS_PER_GUEST = 1
DEFAULT_SONGS_PER_GUEST = 10
MAX_SONGS_PER_GUEST = 10
MIN_SONGS_PER_TURN = 1
DEFAULT_SONGS_PER_TURN = 2
MAX_SONGS_PER_TURN = 5
MAX_QUEUE = 100
MAX_HISTORY = 50
MAX_PENDING_JOIN_REQUESTS = 30
JOIN_REQUEST_TTL_SECONDS = 300
JOIN_DECISION_TTL_SECONDS = 120
logger = logging.getLogger("croonqueue.room_service")

INTRO_SECONDS = 10
NEXT_SECONDS = 5
AI_DJ_INTRO_SECONDS = 5
AI_DJ_NEXT_SECONDS = 3
SCORE_SECONDS = 5
# Hold long enough for the longest 15-25 word TTS clips to finish naturally
# (including Fish Audio's slower delivery/silence) before resuming the timer.
DJ_HOLD_MAX_SECONDS = 25.0
DJ_WAIT_MAX_SECONDS = 10.0
DJ_GENERATION_WAIT_MAX_SECONDS = 35.0
CURSOR_TTL_SECONDS = 600
SEARCH_WINDOW_SECONDS = 60.0
GUEST_SEARCH_LIMIT = 10
HOST_SEARCH_LIMIT = 60
ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
HOST_OWNER_ID = "__host__"
COUNTDOWN_PHASES = {"INTRO", "NEXT", "SCORE"}
PLAYBACK_PHASES = {"INTRO", "NEXT", "PLAYBACK", "SCORE"}


@dataclass
class Guest:
    id: str
    token: str
    name: str


@dataclass
class Song:
    id: str
    video_id: str
    title: str
    channel: str
    thumbnail_url: str
    duration_seconds: int
    added_by: str
    owner_guest_id: str
    added_order: int
    embeddable: bool | None = None

    def to_item(self, can_remove: bool = False, owned_by_viewer: bool = False) -> QueueItem:
        return QueueItem(
            id=self.id,
            video_id=self.video_id,
            title=self.title,
            channel=self.channel,
            thumbnail_url=self.thumbnail_url,
            duration_seconds=self.duration_seconds,
            added_by=self.added_by,
            can_remove=can_remove,
            owned_by_viewer=owned_by_viewer,
            embeddable=self.embeddable,
        )


@dataclass
class PendingJoin:
    id: str
    name: str
    created_at: float
    status: str = "pending"
    token: str | None = None
    decided_at: float | None = None


@dataclass
class KnownVideo:
    result: SearchResult


@dataclass
class SearchCursor:
    owner_id: str
    query: str
    continuation: str
    expires_at: float
    mode: str = DEFAULT_SEARCH_MODE


@dataclass
class Room:
    code: str
    host_pin: str
    tv_token: str
    host_login_enabled: bool = True
    settings: RoomSettings = field(default_factory=RoomSettings)
    guests: dict[str, Guest] = field(default_factory=dict)  # token -> Guest
    join_requests: dict[str, PendingJoin] = field(default_factory=dict)
    now_playing: Song | None = None
    queue: list[Song] = field(default_factory=list)
    history: list[HistoryEntry] = field(default_factory=list)
    phase: str = "IDLE"
    playback: str = "IDLE"
    muted: bool = False
    playback_position_ms: int = 0
    playback_duration_ms: int = 0
    playback_error: str | None = None
    notice: str | None = None
    score: int | None = None
    score_stars: int | None = None
    countdown_total: int = 0
    countdown_remaining: float = 0.0
    countdown_deadline: float | None = None
    countdown_paused: bool = False
    last_countdown_display: int = 0
    rotation_locked: bool = False
    added_counter: int = 0
    known_videos: dict[str, KnownVideo] = field(default_factory=dict)
    outbox: list[dict[str, Any]] = field(default_factory=list)
    dirty: bool = False
    created_at: float = field(default_factory=time.time)
    dj_announcement: DjAnnouncement | None = None
    dj_key: str | None = None
    dj_waiting: bool = False
    dj_wait_started_at: float | None = None
    dj_wait_expired: bool = False
    dj_skip_announcement: bool = False
    dj_announcement_ready_at: float | None = None
    dj_holding: bool = False
    dj_hold_started_at: float | None = None
    dj_hold_clip_id: str | None = None
    planned_score: int | None = None


class RoomService:
    def __init__(
        self,
        search_provider: SearchProvider,
        *,
        clock=time.monotonic,
        rng: random.Random | None = None,
    ):
        self.search_provider = search_provider
        self._clock = clock
        self._rng = rng or random.Random()
        self.rooms: dict[str, Room] = {}
        self.search_cursors: dict[str, SearchCursor] = {}
        self._search_cache: dict[str, tuple[float, SearchPage]] = {}
        self._suggest_cache: dict[str, tuple[float, list[str]]] = {}
        self._rate_hits: dict[str, deque[float]] = defaultdict(deque)
        self.ai_dj_provider_available: Callable[[str], bool] | None = None
        self.tv_supports_ai_dj: Callable[[Room], bool] | None = None
        self.ai_dj_announcement_ready: Callable[[Room], bool] | None = None

    # ------------------------------------------------------------------ rooms
    def create_room(self) -> Room:
        code = self._new_code()
        room = Room(
            code=code,
            host_pin=f"{secrets.randbelow(1_000_000):06d}",
            tv_token=secrets.token_urlsafe(24),
        )
        self.rooms[code] = room
        return room

    def _new_code(self) -> str:
        for _ in range(1000):
            code = "".join(secrets.choice(ROOM_CODE_ALPHABET) for _ in range(6))
            if code not in self.rooms:
                return code
        raise RuntimeError("Could not allocate a room code")

    def require_room(self, code: str) -> Room:
        normalized = code.strip().upper()
        room = self.rooms.get(normalized)
        if room is None:
            raise RoomError("Room not found", 404)
        return room

    def close_room(self, code: str) -> Room:
        room = self.require_room(code)
        self.rooms.pop(room.code, None)
        self._purge_room_cursors(room)
        return room

    def _purge_room_cursors(self, room: Room) -> None:
        guest_owners = {guest.id for guest in room.guests.values()}
        host_owner = f"host:{room.code}"
        for key, cursor in list(self.search_cursors.items()):
            if cursor.owner_id in guest_owners or cursor.owner_id == host_owner:
                self.search_cursors.pop(key, None)

    def require_guest(self, room: Room, token: str | None) -> Guest:
        if not token:
            raise RoomError("Join the room first", 401)
        guest = room.guests.get(token)
        if guest is None:
            raise RoomError("Join the room first", 401)
        return guest

    def require_host(self, room: Room, pin: str | None) -> None:
        if not room.host_login_enabled:
            raise RoomError("Host login is disabled by admin", 403)
        if not pin or not secrets.compare_digest(pin, room.host_pin):
            raise RoomError("Host PIN required", 401)

    def require_tv(self, room: Room, token: str | None) -> None:
        if not token or not secrets.compare_digest(token, room.tv_token):
            raise RoomError("TV session not authorized", 401)

    # --------------------------------------------------------------- snapshots
    def snapshot_for(
        self,
        room: Room,
        guest: Guest | None = None,
        *,
        host: bool = False,
        tv: bool = False,
    ) -> RoomSnapshot:
        now_playing = None
        if room.now_playing is not None:
            can_remove_now = host
            now_owned = (
                (host and room.now_playing.owner_guest_id == HOST_OWNER_ID)
                or (guest is not None and room.now_playing.owner_guest_id == guest.id)
            )
            now_playing = room.now_playing.to_item(
                can_remove=can_remove_now, owned_by_viewer=now_owned
            )

        queue_items = [
            song.to_item(
                can_remove=host or (guest is not None and song.owner_guest_id == guest.id),
                owned_by_viewer=(
                    (host and song.owner_guest_id == HOST_OWNER_ID)
                    or (guest is not None and song.owner_guest_id == guest.id)
                ),
            )
            for song in room.queue
        ]

        can_skip = False
        singing = False
        songs_ahead: int | None = None
        if host:
            can_skip = room.now_playing is not None and room.phase in PLAYBACK_PHASES
        elif guest is not None and room.now_playing is not None:
            owns_current = room.now_playing.owner_guest_id == guest.id
            if owns_current and room.phase in PLAYBACK_PHASES:
                can_skip = True
                singing = room.phase in {"INTRO", "NEXT", "PLAYBACK"}
                songs_ahead = 0
            elif not owns_current:
                for index, song in enumerate(room.queue):
                    if song.owner_guest_id == guest.id:
                        songs_ahead = index
                        break

        countdown = 0
        if room.phase in COUNTDOWN_PHASES and room.countdown_remaining > 0:
            countdown = max(1, math.ceil(room.countdown_remaining))

        guests = None
        if host:
            guests = [
                GuestInfo(
                    id=guest.id,
                    name=guest.name,
                    queued=sum(1 for song in room.queue if song.owner_guest_id == guest.id),
                    singing=(
                        room.now_playing is not None
                        and room.now_playing.owner_guest_id == guest.id
                    ),
                )
                for guest in room.guests.values()
            ]

        return RoomSnapshot(
            code=room.code,
            now_playing=now_playing,
            queue=queue_items,
            rotation_turns=self._rotation_turns(room),
            history=(
                [entry.model_copy(deep=True) for entry in room.history]
                if host
                else None
            ),
            join_requests=(
                [
                    JoinRequestInfo(id=request.id, name=request.name)
                    for request in room.join_requests.values()
                    if request.status == "pending"
                ]
                if host
                else None
            ),
            settings=room.settings.model_copy(deep=True),
            muted=room.muted,
            guest_count=len(room.guests),
            max_guests=MAX_GUESTS,
            guests=guests,
            host_login_enabled=room.host_login_enabled,
            host_pin=(
                room.host_pin if (host or tv) and room.host_login_enabled else None
            ),
            can_skip=can_skip,
            playback=room.playback,
            playback_position_ms=room.playback_position_ms,
            playback_duration_ms=room.playback_duration_ms,
            guest_is_singing=singing,
            guest_songs_ahead=songs_ahead,
            guest_name=guest.name if guest is not None else None,
            phase=room.phase,
            countdown_seconds=countdown,
            countdown_total=room.countdown_total,
            countdown_paused=room.countdown_paused,
            countdown_waiting_for_dj=room.dj_waiting,
            score=room.score,
            score_stars=room.score_stars,
            playback_error=room.playback_error,
            notice=room.notice,
            dj_announcement=(
                room.dj_announcement.model_copy(deep=True)
                if tv and room.dj_announcement is not None
                else None
            ),
        )

    def _rotation_turns(self, room: Room) -> list[RotationTurn]:
        turns: list[RotationTurn] = []
        last_owner: str | None = None
        for song in room.queue:
            if turns and last_owner == song.owner_guest_id:
                turns[-1].count += 1
                turns[-1].song_ids.append(song.id)
            else:
                turns.append(
                    RotationTurn(singer=song.added_by, count=1, song_ids=[song.id])
                )
            last_owner = song.owner_guest_id
        return turns

    def _record_history(
        self,
        room: Room,
        song: Song,
        reason: str,
        score: int | None = None,
    ) -> None:
        if room.history and room.history[0].id == song.id:
            return
        room.history.insert(
            0,
            HistoryEntry(
                id=song.id,
                video_id=song.video_id,
                title=song.title,
                channel=song.channel,
                thumbnail_url=song.thumbnail_url,
                duration_seconds=song.duration_seconds,
                added_by=song.added_by,
                reason=reason,
                score=score,
            ),
        )
        del room.history[MAX_HISTORY:]

    # ------------------------------------------------------------------- guests
    def _prune_join_requests(self, room: Room) -> None:
        now = self._clock()
        for request_id, request in list(room.join_requests.items()):
            if request.status == "pending":
                if now - request.created_at > JOIN_REQUEST_TTL_SECONDS:
                    room.join_requests.pop(request_id, None)
            else:
                decided_at = request.decided_at or request.created_at
                if now - decided_at > JOIN_DECISION_TTL_SECONDS:
                    room.join_requests.pop(request_id, None)

    def _create_guest(self, room: Room, requested_name: str) -> Guest:
        if room.settings.joins_locked:
            raise RoomError("This room is locked", 403)
        if len(room.guests) >= MAX_GUESTS:
            raise RoomError(f"Room is full ({MAX_GUESTS} guests)", 409)
        name = requested_name.strip()[:24]
        if not name:
            raise RoomError("Enter a display name", 400)
        token = secrets.token_urlsafe(24)
        guest = Guest(id=uuid.uuid4().hex, token=token, name=name)
        room.guests[token] = guest
        room.dirty = True
        return guest

    def join_guest(self, room: Room, requested_name: str) -> JoinResponse:
        guest = self._create_guest(room, requested_name)
        return JoinResponse(token=guest.token, room=self.snapshot_for(room, guest))

    def request_join(
        self, room: Room, requested_name: str
    ) -> JoinResponse | JoinPendingResponse:
        if not room.settings.strict_join:
            return self.join_guest(room, requested_name)
        if room.settings.joins_locked:
            raise RoomError("This room is locked", 403)
        if len(room.guests) >= MAX_GUESTS:
            raise RoomError(f"Room is full ({MAX_GUESTS} guests)", 409)
        name = requested_name.strip()[:24]
        if not name:
            raise RoomError("Enter a display name", 400)
        self._prune_join_requests(room)
        pending_count = sum(
            1 for request in room.join_requests.values() if request.status == "pending"
        )
        if pending_count >= MAX_PENDING_JOIN_REQUESTS:
            raise RoomError("Too many pending join requests", 409)
        request_id = secrets.token_urlsafe(24)
        room.join_requests[request_id] = PendingJoin(
            id=request_id, name=name, created_at=self._clock()
        )
        room.dirty = True
        return JoinPendingResponse(request_id=request_id, name=name)

    def join_request_status(
        self, room: Room, request_id: str
    ) -> JoinRequestStatusResponse:
        self._prune_join_requests(room)
        request = room.join_requests.get(request_id)
        if request is None:
            return JoinRequestStatusResponse(status="expired", request_id=request_id)
        if request.status == "pending":
            return JoinRequestStatusResponse(status="pending", request_id=request_id)
        if request.status == "denied":
            return JoinRequestStatusResponse(status="denied", request_id=request_id)
        guest = room.guests.get(request.token or "")
        if guest is None:
            room.join_requests.pop(request_id, None)
            return JoinRequestStatusResponse(status="expired", request_id=request_id)
        return JoinRequestStatusResponse(
            status="approved",
            request_id=request_id,
            token=guest.token,
            room=self.snapshot_for(room, guest),
        )

    def cancel_join_request(self, room: Room, request_id: str) -> None:
        request = room.join_requests.get(request_id)
        if request is not None and request.status == "pending":
            room.join_requests.pop(request_id, None)
            room.dirty = True

    def approve_join_request(
        self, room: Room, request_id: str, now: float | None = None
    ) -> Guest:
        self._prune_join_requests(room)
        request = room.join_requests.get(request_id)
        if request is None or request.status != "pending":
            raise RoomError("Join request not found", 404)
        guest = self._create_guest(room, request.name)
        now = self._clock() if now is None else now
        request.status = "approved"
        request.token = guest.token
        request.decided_at = now
        room.dirty = True
        return guest

    def deny_join_request(
        self, room: Room, request_id: str, now: float | None = None
    ) -> None:
        self._prune_join_requests(room)
        request = room.join_requests.get(request_id)
        if request is None or request.status != "pending":
            raise RoomError("Join request not found", 404)
        now = self._clock() if now is None else now
        request.status = "denied"
        request.decided_at = now
        room.dirty = True

    def leave_guest(self, room: Room, guest: Guest) -> None:
        room.guests.pop(guest.token, None)
        room.dirty = True

    def host_clear_guests(self, room: Room) -> None:
        room.guests.clear()
        room.dirty = True

    def host_kick_guest(
        self, room: Room, guest_id: str, now: float | None = None
    ) -> None:
        guest_token: str | None = None
        for token, guest in room.guests.items():
            if guest.id == guest_id:
                guest_token = token
                break
        if guest_token is None:
            raise RoomError("Guest not found", 404)
        guest = room.guests.pop(guest_token)
        room.queue = [song for song in room.queue if song.owner_guest_id != guest.id]
        self._resequence(room)
        if room.now_playing is not None and room.now_playing.owner_guest_id == guest.id:
            now = self._clock() if now is None else now
            if room.queue:
                self._begin_song(room, "INTRO", now)
            else:
                self._stop_to_idle(room)
        room.dirty = True

    # ------------------------------------------------------------------- search
    def _check_rate(self, key: str, limit: int) -> None:
        now = time.time()
        hits = self._rate_hits[key]
        while hits and hits[0] <= now - SEARCH_WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            raise RoomError("Too many searches. Wait a minute and try again.", 429)
        hits.append(now)

    async def search_page(
        self,
        room: Room,
        owner_id: str,
        owner_key: str,
        query: str | None,
        cursor: str | None,
        *,
        limit: int,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPageResponse:
        search_mode = (mode or DEFAULT_SEARCH_MODE).strip().lower()
        if search_mode not in SEARCH_MODES:
            raise RoomError("Unknown search mode", 400)
        self._check_rate(owner_key, limit)
        self._cleanup_cursors()

        continuation: str | None = None
        search_query = ""
        if cursor:
            saved = self.search_cursors.pop(cursor, None)
            if (
                saved is None
                or saved.owner_id != owner_id
                or saved.mode != search_mode
                or saved.expires_at <= time.time()
            ):
                raise RoomError("Search results expired. Search again.", 410)
            search_query = saved.query
            continuation = saved.continuation
        else:
            search_query = (query or "").strip()
            if len(search_query) < 2:
                raise RoomError("Type at least 2 characters", 400)

        cache_key = f"{search_mode}|{search_query}|{continuation or ''}"
        cached = self._search_cache.get(cache_key)
        if cached and cached[0] > time.time():
            page = cached[1]
        else:
            try:
                page = await self.search_provider.search_page(
                    search_query, continuation, search_mode
                )
            except SearchUnavailable as exc:
                raise RoomError("YouTube search is unavailable right now.", 502) from exc
            self._search_cache[cache_key] = (time.time() + 60.0, page)

        now = time.time()
        for result in page.results:
            room.known_videos[result.video_id] = KnownVideo(result)

        next_cursor = None
        if page.next_token:
            next_cursor = uuid.uuid4().hex
            self.search_cursors[next_cursor] = SearchCursor(
                owner_id=owner_id,
                query=search_query,
                continuation=page.next_token,
                expires_at=now + CURSOR_TTL_SECONDS,
                mode=search_mode,
            )
        return SearchPageResponse(results=page.results, next_cursor=next_cursor)

    async def guest_search(
        self,
        room: Room,
        guest: Guest,
        query: str | None,
        cursor: str | None,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPageResponse:
        return await self.search_page(
            room,
            guest.id,
            f"guest:{guest.id}",
            query,
            cursor,
            limit=GUEST_SEARCH_LIMIT,
            mode=mode,
        )

    async def host_search(
        self,
        room: Room,
        query: str | None,
        cursor: str | None,
        mode: str = DEFAULT_SEARCH_MODE,
    ) -> SearchPageResponse:
        return await self.search_page(
            room,
            f"host:{room.code}",
            f"host:{room.code}",
            query,
            cursor,
            limit=HOST_SEARCH_LIMIT,
            mode=mode,
        )

    async def _suggest(
        self, query: str | None, owner_key: str, *, limit: int
    ) -> list[str]:
        cleaned = (query or "").strip()[:60]
        if len(cleaned) < 2:
            return []
        self._check_rate(owner_key, limit)
        key = cleaned.lower()
        now = time.time()
        cached = self._suggest_cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        try:
            raw = await self.search_provider.suggest(cleaned)
        except SearchUnavailable:
            return []
        suggestions: list[str] = []
        seen: set[str] = set()
        for item in raw:
            text = str(item).strip()
            lowered = text.lower()
            if text and lowered not in seen:
                seen.add(lowered)
                suggestions.append(text)
            if len(suggestions) >= 10:
                break
        self._suggest_cache[key] = (now + 60.0, suggestions)
        return suggestions

    async def guest_suggest(
        self, room: Room, guest: Guest, query: str | None
    ) -> list[str]:
        return await self._suggest(
            query, f"guest:{guest.id}:suggest", limit=60
        )

    async def host_suggest(self, room: Room, query: str | None) -> list[str]:
        return await self._suggest(
            query, f"host:{room.code}:suggest", limit=120
        )

    def _cleanup_cursors(self) -> None:
        now = time.time()
        expired = [key for key, cursor in self.search_cursors.items() if cursor.expires_at <= now]
        for key in expired:
            self.search_cursors.pop(key, None)
        expired_cache = [key for key, (expiry, _) in self._search_cache.items() if expiry <= now]
        for key in expired_cache:
            self._search_cache.pop(key, None)

    # -------------------------------------------------------------------- queue
    def add_song(self, room: Room, guest: Guest, video_id: str) -> Song:
        if not room.settings.first_come_first_served:
            limit = room.settings.guest_song_limit
            active_songs = sum(
                1 for song in room.queue if song.owner_guest_id == guest.id
            )
            if (
                room.now_playing is not None
                and room.now_playing.owner_guest_id == guest.id
            ):
                active_songs += 1
            if active_songs >= limit:
                raise RoomError("You've reached your song limit.", 409)
        return self._add_song_for(room, guest.id, guest.name, video_id)

    def host_add_song(self, room: Room, video_id: str) -> Song:
        return self._add_song_for(room, HOST_OWNER_ID, "Host", video_id)

    def _add_song_for(
        self, room: Room, owner_guest_id: str, owner_name: str, video_id: str
    ) -> Song:
        if not VIDEO_ID_RE.fullmatch(video_id or ""):
            raise RoomError("Invalid video", 400)
        if len(room.queue) >= MAX_QUEUE:
            raise RoomError("Queue is full", 409)
        if (
            room.now_playing is not None
            and room.now_playing.video_id == video_id
            and room.now_playing.owner_guest_id == owner_guest_id
        ):
            raise RoomError("You already have that song playing", 409)
        if any(
            song.video_id == video_id and song.owner_guest_id == owner_guest_id
            for song in room.queue
        ):
            raise RoomError("You already have that song queued", 409)
        known = room.known_videos.get(video_id)
        if known is None:
            raise RoomError("Search for that song again before adding it", 400)
        result = known.result
        song = Song(
            id=uuid.uuid4().hex,
            video_id=result.video_id,
            title=result.title,
            channel=result.channel,
            thumbnail_url=result.thumbnail_url,
            duration_seconds=result.duration_seconds,
            added_by=owner_name,
            owner_guest_id=owner_guest_id,
            added_order=room.added_counter,
        )
        room.queue.append(song)
        room.added_counter += 1
        room.rotation_locked = False
        self._resequence(room)
        now = self._clock()
        if room.now_playing is None and room.phase == "IDLE" and room.queue:
            self._begin_song(room, "INTRO", now)
        room.dirty = True
        return song

    def set_embeddable(
        self, room: Room, video_id: str, value: bool | None
    ) -> bool:
        if value is None:
            return False
        changed = False
        songs: list[Song] = []
        if room.now_playing is not None:
            songs.append(room.now_playing)
        songs.extend(room.queue)
        for song in songs:
            if song.video_id == video_id and song.embeddable != value:
                song.embeddable = value
                changed = True
        if changed:
            room.dirty = True
        return changed

    def _resequence(self, room: Room) -> None:
        if room.rotation_locked or not room.queue:
            return
        if room.settings.first_come_first_served:
            room.queue = sorted(room.queue, key=lambda item: item.added_order)
            return
        owners: list[str] = []
        groups: dict[str, list[Song]] = {}
        for song in sorted(room.queue, key=lambda item: item.added_order):
            if song.owner_guest_id not in groups:
                groups[song.owner_guest_id] = []
                owners.append(song.owner_guest_id)
            groups[song.owner_guest_id].append(song)
        resequenced: list[Song] = []
        per_turn = room.settings.songs_per_turn
        while any(groups[owner] for owner in owners):
            for owner in owners:
                for _ in range(per_turn):
                    if groups[owner]:
                        resequenced.append(groups[owner].pop(0))
        room.queue = resequenced

    def remove_own_song(self, room: Room, guest: Guest, item_id: str) -> None:
        index = next((i for i, song in enumerate(room.queue) if song.id == item_id), None)
        if index is None:
            raise RoomError("Song not found", 404)
        if room.queue[index].owner_guest_id != guest.id:
            raise RoomError("You can only remove your own songs", 403)
        room.queue.pop(index)
        room.rotation_locked = False
        self._resequence(room)
        room.dirty = True

    def host_remove(self, room: Room, item_id: str) -> None:
        if room.now_playing is not None and room.now_playing.id == item_id:
            self._stop_to_idle(room)
            return
        index = next((i for i, song in enumerate(room.queue) if song.id == item_id), None)
        if index is None:
            raise RoomError("Song not found", 404)
        room.queue.pop(index)
        room.rotation_locked = False
        self._resequence(room)
        room.dirty = True

    def rotate_host_pin(self, room: Room) -> str:
        while True:
            pin = f"{secrets.randbelow(1_000_000):06d}"
            if pin != room.host_pin:
                break
        room.host_pin = pin
        room.dirty = True
        return pin

    def set_host_login(self, room: Room, enabled: bool) -> None:
        if room.host_login_enabled == enabled:
            return
        room.host_login_enabled = enabled
        if not enabled:
            self.rotate_host_pin(room)
        room.dirty = True

    def host_clear_queue(self, room: Room) -> None:
        room.queue.clear()
        room.rotation_locked = False
        room.dirty = True

    def host_shuffle(self, room: Room) -> None:
        if len(room.queue) > 1:
            self._rng.shuffle(room.queue)
        room.rotation_locked = True
        room.dirty = True

    # -------------------------------------------------------------------- phases
    @staticmethod
    def _clear_dj(room: Room) -> None:
        room.dj_announcement = None
        room.dj_key = None
        room.dj_waiting = False
        room.dj_wait_started_at = None
        room.dj_wait_expired = False
        room.dj_skip_announcement = False
        room.dj_announcement_ready_at = None
        room.dj_holding = False
        room.dj_hold_started_at = None
        room.dj_hold_clip_id = None

    def _resume_countdown_after_dj(self, room: Room, now: float) -> bool:
        if (
            room.phase in COUNTDOWN_PHASES
            and not room.countdown_paused
            and room.countdown_deadline is None
        ):
            room.countdown_deadline = now + max(0.05, room.countdown_remaining)
            room.dirty = True
            return True
        return False

    def _release_dj_wait(self, room: Room, now: float | None = None) -> bool:
        if not room.dj_waiting:
            return False
        now = self._clock() if now is None else now
        room.dj_waiting = False
        room.dj_wait_started_at = None
        room.dj_wait_expired = True
        room.dj_announcement_ready_at = None
        room.dj_announcement = None
        room.dirty = True
        self._resume_countdown_after_dj(room, now)
        return True

    def _release_dj_hold(
        self,
        room: Room,
        now: float | None = None,
        *,
        clip_id: str | None = None,
    ) -> bool:
        if not room.dj_holding:
            return False
        if clip_id is not None and room.dj_hold_clip_id != clip_id:
            return False
        now = self._clock() if now is None else now
        room.dj_holding = False
        room.dj_hold_started_at = None
        room.dj_hold_clip_id = None
        room.dirty = True
        self._resume_countdown_after_dj(room, now)
        return True

    def release_dj_hold(self, room: Room, now: float | None = None) -> bool:
        now = self._clock() if now is None else now
        released = self._release_dj_hold(room, now)
        if self._release_dj_wait(room, now):
            released = True
        return released

    def release_dj_wait_for_failure(
        self,
        room: Room,
        key: str | None = None,
        now: float | None = None,
    ) -> bool:
        if key is not None and room.dj_key != key:
            return False
        now = self._clock() if now is None else now
        return self._release_dj_wait(room, now)

    def _clear_dj_and_resume(self, room: Room, now: float) -> None:
        was_held = room.dj_waiting or room.dj_holding
        self._clear_dj(room)
        if was_held:
            self._resume_countdown_after_dj(room, now)
        room.dirty = True

    def on_tv_dj_state(
        self,
        room: Room,
        clip_id: str,
        state: str,
        now: float | None = None,
    ) -> bool:
        now = self._clock() if now is None else now
        if (
            not room.settings.ai_dj_enabled
            or room.phase not in COUNTDOWN_PHASES
            or room.dj_announcement is None
            or room.dj_announcement.id != clip_id
        ):
            return False
        normalized = (state or "").strip().lower()
        if normalized == "started":
            # Only honor a start while the room is actively waiting for the DJ.
            # A late start after the wait timed out must not pause a running
            # countdown mid-way.
            if room.dj_holding or not room.dj_waiting:
                return False
            room.dj_waiting = False
            room.dj_wait_started_at = None
            room.dj_announcement_ready_at = None
            if room.countdown_deadline is not None:
                room.countdown_remaining = max(0.0, room.countdown_deadline - now)
                room.countdown_deadline = None
            room.dj_holding = True
            room.dj_hold_started_at = now
            room.dj_hold_clip_id = clip_id
            room.dirty = True
            return True
        if normalized == "finished":
            if room.dj_holding:
                return self._release_dj_hold(room, now, clip_id=clip_id)
            return self._release_dj_wait(room, now)
        return False

    def _ai_dj_phase_active(self, room: Room, phase: str) -> bool:
        if not room.settings.ai_dj_enabled or room.muted:
            return False
        mode = room.settings.ai_dj_phases or "both"
        allowed = (
            mode in {"both", "score"}
            if phase == "SCORE"
            else mode in {"both", "countdown"}
        )
        if not allowed:
            return False
        return (
            self.tv_supports_ai_dj is not None
            and self.tv_supports_ai_dj(room)
        )

    def _should_wait_for_dj(self, room: Room, phase: str) -> bool:
        if not self._ai_dj_phase_active(room, phase):
            return False
        ready = self.ai_dj_announcement_ready
        if ready is None:
            return False
        return bool(ready(room))

    def _countdown_seconds(self, room: Room, phase: str) -> int:
        if phase == "NEXT":
            default_seconds = NEXT_SECONDS
            ai_dj_seconds = AI_DJ_NEXT_SECONDS
        else:
            default_seconds = INTRO_SECONDS
            ai_dj_seconds = AI_DJ_INTRO_SECONDS
        countdown_dj = room.settings.ai_dj_phases in {"both", "countdown"}
        tv_ready = (
            self.tv_supports_ai_dj is not None and self.tv_supports_ai_dj(room)
        )
        if room.settings.ai_dj_enabled and countdown_dj and tv_ready:
            return ai_dj_seconds
        return default_seconds

    def _begin_song(self, room: Room, phase: str, now: float) -> None:
        if not room.queue:
            self._stop_to_idle(room)
            return
        song = room.queue.pop(0)
        room.now_playing = song
        room.phase = phase
        room.planned_score = self._generate_score()
        self._clear_dj(room)
        room.playback = "IDLE"
        room.playback_position_ms = 0
        room.playback_duration_ms = max(0, song.duration_seconds * 1000)
        room.playback_error = None
        room.notice = None
        room.score = None
        room.score_stars = None
        countdown = self._countdown_seconds(room, phase)
        room.countdown_total = countdown
        room.countdown_remaining = float(countdown)
        room.countdown_paused = False
        room.last_countdown_display = countdown
        if self._should_wait_for_dj(room, phase):
            room.countdown_deadline = None
            room.dj_waiting = True
            room.dj_wait_started_at = now
            room.dj_announcement_ready_at = None
        else:
            room.countdown_deadline = now + countdown
            room.dj_waiting = False
            room.dj_wait_started_at = None
            room.dj_announcement_ready_at = None
            room.dj_skip_announcement = self._ai_dj_phase_active(room, phase)
        room.outbox.append({"type": "command", "command": "stop"})
        room.dirty = True

    def _enter_playback(self, room: Room) -> None:
        if room.now_playing is None:
            self._stop_to_idle(room)
            return
        room.phase = "PLAYBACK"
        room.playback = "PLAYING"
        self._clear_dj(room)
        room.playback_error = None
        room.notice = None
        room.countdown_remaining = 0.0
        room.countdown_deadline = None
        room.countdown_paused = False
        room.countdown_total = 0
        room.last_countdown_display = 0
        room.playback_position_ms = 0
        room.outbox.append(
            {
                "type": "command",
                "command": "play",
                "video_id": room.now_playing.video_id,
                "position_ms": 0,
            }
        )
        room.dirty = True

    def _begin_score(self, room: Room, now: float) -> None:
        if room.now_playing is None:
            self._stop_to_idle(room)
            return
        score = (
            room.planned_score
            if room.planned_score is not None
            else self._generate_score()
        )
        room.planned_score = None
        room.phase = "SCORE"
        room.playback = "ENDED"
        self._clear_dj(room)
        room.playback_position_ms = room.playback_duration_ms
        room.score = score
        room.score_stars = 3 if score >= 85 else 2 if score >= 55 else 1
        room.countdown_total = SCORE_SECONDS
        room.countdown_remaining = float(SCORE_SECONDS)
        room.countdown_paused = False
        room.last_countdown_display = SCORE_SECONDS
        if self._should_wait_for_dj(room, "SCORE"):
            room.countdown_deadline = None
            room.dj_waiting = True
            room.dj_wait_started_at = now
            room.dj_announcement_ready_at = None
        else:
            room.countdown_deadline = now + SCORE_SECONDS
            room.dj_waiting = False
            room.dj_wait_started_at = None
            room.dj_announcement_ready_at = None
            room.dj_skip_announcement = self._ai_dj_phase_active(room, "SCORE")
        room.playback_error = None
        self._record_history(room, room.now_playing, "completed", score)
        room.outbox.append({"type": "command", "command": "stop"})
        room.dirty = True

    def _generate_score(self) -> int:
        roll = self._rng.random()
        if roll < 0.05:
            return self._rng.randint(1, 29)
        if roll < 0.15:
            return self._rng.randint(30, 54)
        if roll < 0.40:
            return self._rng.randint(55, 79)
        return self._rng.randint(80, 100)

    def _advance(self, room: Room, now: float, next_phase: str) -> None:
        if room.queue:
            self._begin_song(room, next_phase, now)
        else:
            self._stop_to_idle(room)

    def _stop_to_idle(self, room: Room) -> None:
        had_song = room.now_playing is not None or room.phase != "IDLE"
        if room.now_playing is not None:
            self._record_history(room, room.now_playing, "stopped")
        room.now_playing = None
        room.phase = "IDLE"
        room.planned_score = None
        self._clear_dj(room)
        room.playback = "IDLE"
        room.playback_position_ms = 0
        room.playback_duration_ms = 0
        room.playback_error = None
        room.notice = None
        room.score = None
        room.score_stars = None
        room.countdown_total = 0
        room.countdown_remaining = 0.0
        room.countdown_deadline = None
        room.countdown_paused = False
        room.last_countdown_display = 0
        if had_song:
            room.outbox.append({"type": "command", "command": "stop"})
        room.dirty = True

    def skip(self, room: Room, guest: Guest | None, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        if room.now_playing is None or room.phase not in PLAYBACK_PHASES:
            raise RoomError("Nothing is playing", 409)
        if guest is not None and room.now_playing.owner_guest_id != guest.id:
            raise RoomError("You can only skip your own song", 403)
        self._record_history(room, room.now_playing, "skipped")
        self._advance(room, now, "INTRO")

    def _set_countdown_paused(self, room: Room, paused: bool, now: float) -> None:
        if room.phase not in COUNTDOWN_PHASES:
            raise RoomError("No countdown is running", 409)
        if room.countdown_paused == paused:
            return
        if paused:
            if room.countdown_deadline is not None:
                room.countdown_remaining = max(0.0, room.countdown_deadline - now)
            room.countdown_deadline = None
            room.countdown_paused = True
        else:
            room.countdown_paused = False
            if not room.dj_holding and not room.dj_waiting:
                room.countdown_deadline = now + max(0.05, room.countdown_remaining)
        room.dirty = True

    def handle_host_command(self, room: Room, command: HostCommand, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        name = (command.command or "").strip().lower()
        if name == "play":
            if room.phase == "PLAYBACK" and room.now_playing is not None:
                room.playback = "PLAYING"
                room.outbox.append(
                    {
                        "type": "command",
                        "command": "play",
                        "video_id": room.now_playing.video_id,
                        "position_ms": room.playback_position_ms,
                        "resume": True,
                    }
                )
                room.dirty = True
            elif room.phase == "IDLE" and room.now_playing is None and room.queue:
                self._begin_song(room, "INTRO", now)
            elif room.phase == "IDLE":
                raise RoomError("The queue is empty", 409)
            else:
                raise RoomError("Playback is not ready", 409)
        elif name == "pause":
            if room.phase != "PLAYBACK" or room.now_playing is None:
                raise RoomError("Nothing is playing", 409)
            room.playback = "PAUSED"
            room.outbox.append(
                {
                    "type": "command",
                    "command": "pause",
                    "video_id": room.now_playing.video_id,
                    "position_ms": room.playback_position_ms,
                }
            )
            room.dirty = True
        elif name == "continue":
            if room.phase in {"INTRO", "NEXT"}:
                self._enter_playback(room)
            elif room.phase == "SCORE":
                self._advance(room, now, "NEXT")
            elif room.phase == "PLAYBACK" and room.playback == "PAUSED":
                self.handle_host_command(room, HostCommand(command="play"), now)
            else:
                raise RoomError("Nothing to continue", 409)
        elif name == "skip":
            self.skip(room, None, now)
        elif name == "stop":
            self._stop_to_idle(room)
        elif name == "remove":
            if not command.item_id:
                raise RoomError("Missing song id", 400)
            self.host_remove(room, command.item_id)
        elif name == "clear_queue":
            self.host_clear_queue(room)
        elif name == "shuffle":
            self.host_shuffle(room)
        elif name == "set_qr":
            if command.visible is None:
                raise RoomError("Missing visibility value", 400)
            room.settings.qr_visible = command.visible
            room.dirty = True
        elif name == "set_lock":
            if command.locked is None:
                raise RoomError("Missing lock value", 400)
            room.settings.joins_locked = command.locked
            room.dirty = True
        elif name == "set_ad_free":
            if command.ad_free is None:
                raise RoomError("Missing ad-free value", 400)
            room.settings.ad_free = command.ad_free
            room.dirty = True
        elif name == "set_song_limit":
            if command.guest_song_limit is None:
                raise RoomError("Missing song limit value", 400)
            limit = int(command.guest_song_limit)
            if not MIN_SONGS_PER_GUEST <= limit <= MAX_SONGS_PER_GUEST:
                raise RoomError(
                    f"Songs per guest must be between {MIN_SONGS_PER_GUEST} and {MAX_SONGS_PER_GUEST}",
                    400,
                )
            room.settings.guest_song_limit = limit
            room.dirty = True
        elif name == "set_songs_per_turn":
            if command.songs_per_turn is None:
                raise RoomError("Missing songs-per-turn value", 400)
            per_turn = int(command.songs_per_turn)
            if not MIN_SONGS_PER_TURN <= per_turn <= MAX_SONGS_PER_TURN:
                raise RoomError(
                    f"Songs per turn must be between {MIN_SONGS_PER_TURN} and {MAX_SONGS_PER_TURN}",
                    400,
                )
            room.settings.songs_per_turn = per_turn
            room.rotation_locked = False
            self._resequence(room)
            room.dirty = True
        elif name == "set_first_come_first_served":
            if command.first_come_first_served is None:
                raise RoomError("Missing first-come value", 400)
            room.settings.first_come_first_served = command.first_come_first_served
            room.rotation_locked = False
            self._resequence(room)
            room.dirty = True
        elif name == "set_strict_join":
            if command.strict_join is None:
                raise RoomError("Missing join approval value", 400)
            room.settings.strict_join = command.strict_join
            if not command.strict_join:
                self._prune_join_requests(room)
                for request in room.join_requests.values():
                    if request.status != "pending":
                        continue
                    try:
                        guest = self._create_guest(room, request.name)
                    except RoomError:
                        continue
                    request.status = "approved"
                    request.token = guest.token
                    request.decided_at = now
            room.dirty = True
        elif name == "set_muted":
            if command.muted is None:
                raise RoomError("Missing mute value", 400)
            room.muted = command.muted
            if room.muted:
                self._release_dj_wait(room, now)
                self._release_dj_hold(room, now)
            room.dirty = True
        elif name == "set_ai_dj":
            if command.ai_dj_enabled is None:
                raise RoomError("Missing AI DJ value", 400)
            room.settings.ai_dj_enabled = command.ai_dj_enabled
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "set_ai_dj_provider":
            value = (command.ai_dj_provider or "").strip().lower()
            if value not in {"auto", *ALL_PROVIDERS}:
                raise RoomError("Unknown AI DJ provider", 400)
            if (
                value != "auto"
                and self.ai_dj_provider_available is not None
                and not self.ai_dj_provider_available(value)
            ):
                raise RoomError("Selected AI DJ provider is not configured", 400)
            room.settings.ai_dj_provider = value
            if value == "cloudflare" and room.settings.ai_dj_language != "english":
                room.settings.ai_dj_language = "english"
            if (
                value in PROVIDER_GENDERS
                and room.settings.ai_dj_gender not in PROVIDER_GENDERS[value]
            ):
                room.settings.ai_dj_gender = PROVIDER_GENDERS[value][0]
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "set_ai_dj_language":
            value = (command.ai_dj_language or "").strip().lower()
            if value not in LANGUAGES:
                raise RoomError("Unknown AI DJ language", 400)
            provider = room.settings.ai_dj_provider
            if (
                provider in PROVIDER_LANGUAGES
                and value not in PROVIDER_LANGUAGES[provider]
            ):
                raise RoomError(
                    "Selected AI DJ provider does not support this language", 400
                )
            room.settings.ai_dj_language = value
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "set_ai_dj_style":
            value = (command.ai_dj_style or "").strip().lower()
            if value not in STYLE_OPTIONS:
                raise RoomError("Unknown AI DJ style", 400)
            room.settings.ai_dj_style = value
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "set_ai_dj_gender":
            value = (command.ai_dj_gender or "").strip().lower()
            if value not in GENDERS:
                raise RoomError("Unknown AI DJ gender", 400)
            provider = room.settings.ai_dj_provider
            if provider in PROVIDER_GENDERS and value not in PROVIDER_GENDERS[provider]:
                raise RoomError(
                    "Selected AI DJ provider does not support this DJ voice", 400
                )
            room.settings.ai_dj_gender = value
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "set_ai_dj_phases":
            value = (command.ai_dj_phases or "").strip().lower()
            if value not in PHASE_MODES:
                raise RoomError("Unknown AI DJ phases", 400)
            room.settings.ai_dj_phases = value
            self._clear_dj_and_resume(room, now)
            room.dirty = True
        elif name == "clear_guests":
            self.host_clear_guests(room)
        elif name == "pause_countdown":
            paused = command.paused
            if paused is None:
                paused = not room.countdown_paused
            self._set_countdown_paused(room, paused, now)
        else:
            raise RoomError("Unknown host command", 400)

    # --------------------------------------------------------------- TV events
    def pause_for_tv_leave(self, room: Room, now: float | None = None) -> bool:
        if room.phase != "PLAYBACK" or room.now_playing is None or room.playback == "PAUSED":
            return False
        self.handle_host_command(room, HostCommand(command="pause"), now)
        return True

    def on_player_state(self, room: Room, payload: dict[str, Any], now: float | None = None) -> None:
        now = self._clock() if now is None else now
        if room.phase != "PLAYBACK" or room.now_playing is None:
            return
        video_id = payload.get("video_id")
        if video_id and video_id != room.now_playing.video_id:
            return
        raw_state = str(payload.get("state") or "").upper()
        if raw_state in {"BUFFERING", "CUED", "UNSTARTED"}:
            raw_state = "LOADING"
        if raw_state == "ENDED":
            self.on_player_ended(room, video_id, now)
            return
        if raw_state not in {"IDLE", "LOADING", "PLAYING", "PAUSED"}:
            return
        changed = room.playback != raw_state
        room.playback = raw_state
        position = payload.get("position_ms")
        if isinstance(position, (int, float)):
            position_int = max(0, int(position))
            if room.playback_duration_ms > 0:
                position_int = min(position_int, room.playback_duration_ms)
            if position_int != room.playback_position_ms:
                room.playback_position_ms = position_int
                changed = True
        duration = payload.get("duration_ms")
        if isinstance(duration, (int, float)) and duration > 0:
            duration_int = int(duration)
            current_duration = room.playback_duration_ms
            duration_plausible = (
                current_duration <= 0
                or abs(duration_int - current_duration)
                <= max(5000, int(current_duration * 0.25))
            )
            if duration_plausible and duration_int != room.playback_duration_ms:
                room.playback_duration_ms = duration_int
                changed = True
        if changed:
            room.dirty = True

    def on_player_ended(self, room: Room, video_id: str | None, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        if room.phase != "PLAYBACK" or room.now_playing is None:
            return
        if video_id and video_id != room.now_playing.video_id:
            return
        room.playback = "ENDED"
        self._begin_score(room, now)

    def on_player_error(
        self, room: Room, payload: dict[str, Any], now: float | None = None
    ) -> None:
        now = self._clock() if now is None else now
        if room.now_playing is None or room.phase not in PLAYBACK_PHASES:
            return
        video_id = payload.get("video_id")
        if video_id and video_id != room.now_playing.video_id:
            return
        title = room.now_playing.title
        message = str(payload.get("message") or "Could not play this video")
        room.playback = "ERROR"
        room.playback_error = message
        self._record_history(room, room.now_playing, "failed")
        self._advance(room, now, "INTRO")
        room.notice = f"Skipped {title}: {message}"
        room.dirty = True

    # ------------------------------------------------------------------- ticking
    def tick(self, now: float | None = None) -> None:
        now = self._clock() if now is None else now
        for room in self.rooms.values():
            self._tick_room(room, now)

    def _tick_room(self, room: Room, now: float) -> None:
        if room.phase not in COUNTDOWN_PHASES:
            return
        if not room.settings.ai_dj_enabled:
            self._release_dj_wait(room, now)
            self._release_dj_hold(room, now)
        if room.dj_waiting:
            if room.dj_announcement is not None:
                # The announcement is ready; only now start the bounded grace
                # for the TV to download/start it.
                if room.dj_announcement_ready_at is None:
                    room.dj_announcement_ready_at = now
                ready_at = room.dj_announcement_ready_at
                if now - ready_at < DJ_WAIT_MAX_SECONDS:
                    return
                logger.warning(
                    "AI DJ TV-start grace timed out for room %s after %.1fs; resuming countdown",
                    room.code,
                    now - ready_at,
                )
                self._release_dj_wait(room, now)
            else:
                started = room.dj_wait_started_at
                if (
                    started is not None
                    and now - started < DJ_GENERATION_WAIT_MAX_SECONDS
                ):
                    return
                logger.warning(
                    "AI DJ generation wait timed out for room %s after %ss; resuming countdown",
                    room.code,
                    DJ_GENERATION_WAIT_MAX_SECONDS,
                )
                self._release_dj_wait(room, now)
        if room.dj_holding:
            started = room.dj_hold_started_at
            if started is not None and now - started < DJ_HOLD_MAX_SECONDS:
                return
            logger.warning(
                "AI DJ hold timed out for room %s after %.1fs; resuming countdown",
                room.code,
                DJ_HOLD_MAX_SECONDS,
            )
            self._release_dj_hold(room, now)
        if room.countdown_paused or room.countdown_deadline is None:
            return
        remaining = max(0.0, room.countdown_deadline - now)
        room.countdown_remaining = remaining
        display = math.ceil(remaining)
        if display != room.last_countdown_display:
            room.last_countdown_display = display
            room.dirty = True
        if remaining <= 0:
            if room.phase == "SCORE":
                self._advance(room, now, "NEXT")
            else:
                self._enter_playback(room)
