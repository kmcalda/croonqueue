from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import secrets
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import qrcode
import qrcode.image.svg
from fastapi import (
    BackgroundTasks,
    FastAPI,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .admin import (
    ADMIN_COOKIE,
    STATE_COOKIE,
    AdminAuth,
    AdminAuthError,
    AdminConnections,
    AdminGuest,
    AdminIdentity,
    AdminMe,
    AdminOverview,
    AdminRoomDetail,
    AdminRoomSummary,
    AdminTotals,
)
from .ai_dj import (
    DEFAULT_PROVIDER,
    DEVICE_PROVIDER,
    AiDjService,
    TtsSynthesizer,
    default_synthesizers,
)
from .embeddable import EmbeddableChecker
from .errors import RoomError
from .models import (
    AddSongRequest,
    CreateRoomResponse,
    DirectStreamsResponse,
    EmbeddableResponse,
    HostCommand,
    HostLoginRequest,
    HostState,
    JoinPendingResponse,
    JoinRequest,
    JoinRequestStatusResponse,
    JoinResponse,
    PublicResolveResponse,
    RoomSnapshot,
    SearchPageResponse,
    SuggestResponse,
)
from .playback import (
    PlaybackResolveError,
    PlaybackResolver,
    browser_resolver_enabled,
    direct_playback_enabled,
    iframe_first_enabled,
)
from .public_resolve import (
    PublicResolveError,
    PublicResolver,
    public_relay_enabled,
)
from .room_idle import IdleRoomSweeper, idle_room_timeout_seconds
from .room_service import MAX_GUESTS, Guest, Room, RoomService
from .search import InnerTubeSearchProvider, SearchProvider

logger = logging.getLogger("croonqueue.main")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
DJ_CLIP_ID_RE = re.compile(r"^[0-9a-f]{16,64}$")
TV_PLAYER_COMMANDS = {
    "play",
    "pause",
    "continue",
    "skip",
    "stop",
    "set_muted",
}

STATIC_DIR_DEFAULT = Path(__file__).resolve().parents[2] / "web" / "build"


@dataclass(eq=False)
class WsClient:
    websocket: WebSocket
    role: str
    token: str | None
    guest: Guest | None = None
    ai_dj_clips: bool = False
    device_tts: bool = False
    device_tts_taglish: bool = False


class Hub:
    def __init__(self, service: RoomService):
        self.service = service
        self.connections: dict[str, set[WsClient]] = {}
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._connection_listener: Callable[[str, int], None] | None = None

    def set_connection_listener(self, listener: Callable[[str, int], None]) -> None:
        self._connection_listener = listener

    def _notify_connections(self, code: str) -> None:
        if self._connection_listener is not None:
            self._connection_listener(
                code, len(self.connections.get(code, ()))
            )

    def add(self, code: str, client: WsClient) -> None:
        self.connections.setdefault(code, set()).add(client)
        self._notify_connections(code)

    def remove(self, code: str, client: WsClient) -> None:
        clients = self.connections.get(code)
        if clients is None:
            return
        clients.discard(client)
        if not clients:
            self.connections.pop(code, None)
        self._notify_connections(code)

    def tv_connected(self, code: str) -> bool:
        clients = self.connections.get(code, set())
        return any(client.role == "tv" for client in clients)

    def tv_supports_ai_dj(
        self,
        code: str,
        *,
        device_tts: bool = False,
        taglish: bool = False,
    ) -> bool:
        clients = self.connections.get(code, set())
        if device_tts:
            if taglish:
                return any(
                    client.role == "tv" and client.device_tts_taglish
                    for client in clients
                )
            return any(
                client.role == "tv" and client.device_tts for client in clients
            )
        return any(client.role == "tv" and client.ai_dj_clips for client in clients)

    def host_connected(self, code: str) -> bool:
        clients = self.connections.get(code, set())
        return any(client.role == "host" for client in clients)

    async def disconnect_role(
        self,
        code: str,
        role: str,
        *,
        close_code: int = 4401,
        reason: str = "Session revoked",
    ) -> int:
        clients = [
            client
            for client in list(self.connections.get(code, set()))
            if client.role == role
        ]

        async def close_one(client: WsClient) -> None:
            self.remove(code, client)
            with suppress(Exception):
                await asyncio.wait_for(
                    client.websocket.send_json({"type": "error", "error": reason}),
                    timeout=1.0,
                )
            with suppress(Exception):
                await asyncio.wait_for(
                    client.websocket.close(code=close_code, reason=reason),
                    timeout=1.0,
                )

        if clients:
            await asyncio.gather(*(close_one(client) for client in clients))
        return len(clients)

    async def send_client(self, client: WsClient, room: Room) -> bool:
        try:
            if client.role == "guest":
                guest = room.guests.get(client.token or "")
                if guest is None:
                    await asyncio.wait_for(
                        client.websocket.close(
                            code=4401, reason="Guest session expired"
                        ),
                        timeout=1.0,
                    )
                    return False
                client.guest = guest
                snapshot = self.service.snapshot_for(room, guest)
            elif client.role == "host":
                snapshot = self.service.snapshot_for(room, host=True)
            else:
                snapshot = self.service.snapshot_for(
                    room, tv=(client.role == "tv")
                )
            snapshot = snapshot.model_copy(
                update={
                    "tv_connected": self.tv_connected(room.code),
                    "host_connected": self.host_connected(room.code),
                }
            )
            await asyncio.wait_for(
                client.websocket.send_json(
                    {"type": "snapshot", "room": snapshot.model_dump(mode="json")}
                ),
                timeout=2.0,
            )
            return True
        except Exception:
            return False

    def close_room(self, code: str) -> None:
        """Remove and close room sockets without waiting for close handshakes."""
        clients = list(self.connections.pop(code, set()))
        if not clients:
            return
        task = asyncio.create_task(self._close_clients(clients))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def _close_clients(self, clients: list[WsClient]) -> None:
        async def close_one(client: WsClient) -> None:
            with suppress(Exception):
                await asyncio.wait_for(
                    client.websocket.send_json(
                        {"type": "room_closed", "reason": "Room ended"}
                    ),
                    timeout=1.0,
                )
            with suppress(Exception):
                await client.websocket.close(code=4404, reason="Room not found")

        await asyncio.gather(*(close_one(client) for client in clients), return_exceptions=True)

    async def broadcast_room(self, code: str) -> None:
        room = self.service.rooms.get(code)
        clients = list(self.connections.get(code, set()))
        if room is None:
            self.close_room(code)
            return
        commands = room.outbox[:]
        room.outbox.clear()
        room.dirty = False

        async def send_to(client: WsClient) -> None:
            ok = await self.send_client(client, room)
            if not ok:
                self.remove(code, client)
                return
            if client.role == "tv" and commands:
                try:
                    for command in commands:
                        await asyncio.wait_for(
                            client.websocket.send_json(command), timeout=2.0
                        )
                except Exception:
                    self.remove(code, client)

        await asyncio.gather(*(send_to(client) for client in clients), return_exceptions=True)

    async def broadcast_activity(
        self,
        code: str,
        activity: dict[str, Any],
        *,
        roles: set[str] | None = None,
    ) -> None:
        sorted_clients = list(self.connections.get(code, set()))
        payload = {"type": "activity", "activity": activity}
        for client in sorted_clients:
            if roles is not None and client.role not in roles:
                continue
            try:
                await client.websocket.send_json(payload)
            except Exception:
                self.remove(code, client)


def _activity_event(
    kind: str, message: str, *, actor: str, title: str | None = None
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "kind": kind,
        "message": message,
        "actor": actor,
    }
    if title is not None:
        event["title"] = title
    return event


def _guest_token(request: Request) -> str | None:
    token = request.headers.get("x-guest-token")
    if token:
        return token
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _host_pin(request: Request) -> str | None:
    return request.headers.get("x-host-pin") or request.query_params.get("pin")


def _tv_token(request: Request) -> str | None:
    return request.headers.get("x-tv-token")


def _public_base_url(request: Request) -> str:
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def _request_is_https(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return proto.split(",")[0].strip().lower() == "https"


def _join_url(request: Request, code: str) -> str:
    return f"{_public_base_url(request)}/join/{code}"


def _host_invite_url(request: Request, code: str, pin: str) -> str:
    return f"{_public_base_url(request)}/host/{code}#pin={pin}"


def _admin_callback_url(request: Request) -> str:
    configured = os.environ.get("GITHUB_OAUTH_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return f"{_public_base_url(request)}/api/admin/auth/github/callback"


def _qr_svg(data: str) -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    return buffer.getvalue()


def create_app(
    search_provider: SearchProvider | None = None,
    static_dir: Path | str | None = None,
    public_resolver: PublicResolver | None = None,
    embeddable_checker: EmbeddableChecker | None = None,
    ai_dj_synthesizer: TtsSynthesizer | None = None,
    ai_dj_synthesizers: dict[str, TtsSynthesizer] | None = None,
) -> FastAPI:
    provider = search_provider or InnerTubeSearchProvider()
    service = RoomService(provider)
    hub = Hub(service)
    idle_sweeper = IdleRoomSweeper(
        service,
        hub,
        timeout_seconds=idle_room_timeout_seconds(),
    )
    hub.set_connection_listener(idle_sweeper.on_connections_changed)
    resolver = PlaybackResolver()
    relay_resolver = public_resolver or PublicResolver()
    embeddable = embeddable_checker or EmbeddableChecker()
    if ai_dj_synthesizers is not None:
        synthesizer_map = dict(ai_dj_synthesizers)
    elif ai_dj_synthesizer is not None:
        synthesizer_map = {"gemini": ai_dj_synthesizer}
    else:
        synthesizer_map = default_synthesizers()
    ai_dj_service = AiDjService(synthesizer_map)
    service.ai_dj_provider_available = ai_dj_service.provider_available
    service.ai_dj_announcement_ready = ai_dj_service.announcement_ready
    ai_dj_service.on_generation_failed = service.release_dj_wait_for_failure

    def tv_supports_ai_dj(room: Room) -> bool:
        needs_device_tts = (
            room.settings.ai_dj_provider or DEFAULT_PROVIDER
        ) == DEVICE_PROVIDER
        if not needs_device_tts:
            return hub.tv_supports_ai_dj(room.code)
        return hub.tv_supports_ai_dj(
            room.code,
            device_tts=True,
            taglish=room.settings.ai_dj_language == "taglish",
        )

    service.tv_supports_ai_dj = tv_supports_ai_dj
    prefetch_inflight: set[tuple[str, str]] = set()

    def prefetch_relevant(room: Room, video_id: str) -> bool:
        if room.now_playing is not None and room.now_playing.video_id == video_id:
            return True
        return bool(room.queue and room.queue[0].video_id == video_id)

    async def prefetch_video_task(room: Room, video_id: str) -> None:
        key = (room.code, video_id)
        try:
            value = await app.state.embeddable_checker.check(video_id)
            service.set_embeddable(room, video_id, value)
            if not room.settings.ad_free and value is not False:
                return
            if not prefetch_relevant(room, video_id):
                return
            warmed = False
            if direct_playback_enabled():
                try:
                    await run_in_threadpool(app.state.resolver.resolve, video_id)
                    warmed = True
                except Exception as exc:  # noqa: BLE001
                    logger.info("Prefetch direct resolve failed for %s: %s", video_id, exc)
            if (
                not warmed
                and public_relay_enabled()
                and browser_resolver_enabled()
            ):
                try:
                    await app.state.public_resolver.resolve(
                        video_id, max_height=1080, allow_muxed=True
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.info("Prefetch public resolve failed for %s: %s", video_id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.info("Prefetch failed for %s: %s", video_id, exc)
        finally:
            prefetch_inflight.discard(key)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def ticker() -> None:
            while True:
                await asyncio.sleep(0.25)
                idle_sweeper.sweep()
                service.tick()
                for code, room in list(service.rooms.items()):
                    ai_dj_service.ensure_room(room)
                    if room.dirty:
                        await hub.broadcast_room(code)

        task = asyncio.create_task(ticker())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await ai_dj_service.close()
            close = getattr(provider, "close", None)
            if close is not None:
                await close()
            relay_close = getattr(relay_resolver, "close", None)
            if relay_close is not None:
                await relay_close()
            embeddable_close = getattr(embeddable, "close", None)
            if embeddable_close is not None:
                await embeddable_close()

    app = FastAPI(title="CroonQueue", lifespan=lifespan)
    admin_auth = AdminAuth()
    app.state.service = service
    app.state.hub = hub
    app.state.idle_sweeper = idle_sweeper
    app.state.admin_auth = admin_auth
    app.state.resolver = resolver
    app.state.public_resolver = relay_resolver
    app.state.embeddable_checker = embeddable
    app.state.ai_dj = ai_dj_service

    @app.exception_handler(RoomError)
    async def room_error_handler(_request: Request, exc: RoomError) -> JSONResponse:
        return JSONResponse({"error": exc.message}, status_code=exc.code)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/rooms", response_model=CreateRoomResponse)
    async def create_room() -> CreateRoomResponse:
        room = service.create_room()
        return CreateRoomResponse(
            code=room.code,
            tv_token=room.tv_token,
            host_pin=room.host_pin,
            room=service.snapshot_for(room),
        )

    @app.get("/api/rooms/{code}", response_model=RoomSnapshot)
    async def get_room(code: str, request: Request) -> RoomSnapshot:
        room = service.require_room(code)
        token = _guest_token(request)
        guest = service.require_guest(room, token) if token else None
        return service.snapshot_for(room, guest)

    @app.post("/api/rooms/{code}/join", response_model=JoinResponse | JoinPendingResponse)
    async def join_room(code: str, body: JoinRequest) -> JoinResponse | JoinPendingResponse:
        room = service.require_room(code)
        result = service.request_join(room, body.name)
        await hub.broadcast_room(room.code)
        if isinstance(result, JoinResponse):
            guest_name = result.room.guest_name or body.name.strip()[:24]
            await hub.broadcast_activity(
                room.code,
                _activity_event(
                    "guest_joined",
                    f"{guest_name} joined the room",
                    actor=guest_name,
                ),
                roles={"tv", "host"},
            )
        return result

    @app.get(
        "/api/rooms/{code}/join-requests/{request_id}",
        response_model=JoinRequestStatusResponse,
    )
    async def join_request_status(
        code: str, request_id: str
    ) -> JoinRequestStatusResponse:
        room = service.require_room(code)
        return service.join_request_status(room, request_id)

    @app.delete("/api/rooms/{code}/join-requests/{request_id}", status_code=204)
    async def cancel_join_request(code: str, request_id: str) -> Response:
        room = service.require_room(code)
        service.cancel_join_request(room, request_id)
        await hub.broadcast_room(room.code)
        return Response(status_code=204)

    @app.delete("/api/rooms/{code}/guest", status_code=204)
    async def leave_room(
        code: str, request: Request, background_tasks: BackgroundTasks
    ) -> Response:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        service.leave_guest(room, guest)
        background_tasks.add_task(hub.broadcast_room, room.code)
        return Response(status_code=204)

    @app.delete("/api/rooms/{code}", status_code=204)
    async def close_room(code: str, request: Request) -> Response:
        room = service.require_room(code)
        tv_token = _tv_token(request)
        host_pin = _host_pin(request)
        if tv_token is not None:
            service.require_tv(room, tv_token)
        elif host_pin is not None:
            service.require_host(room, host_pin)
        else:
            raise RoomError("TV session or host PIN required", 401)
        service.close_room(room.code)
        hub.close_room(room.code)
        return Response(status_code=204)

    @app.get("/api/rooms/{code}/search", response_model=SearchPageResponse)
    async def guest_search(
        code: str,
        request: Request,
        q: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        mode: str = Query(default="karaoke"),
    ) -> SearchPageResponse:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        return await service.guest_search(room, guest, q, cursor, mode)

    @app.get("/api/rooms/{code}/suggest", response_model=SuggestResponse)
    async def guest_suggest(
        code: str,
        request: Request,
        q: str = Query(default=""),
    ) -> SuggestResponse:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        return SuggestResponse(suggestions=await service.guest_suggest(room, guest, q))

    @app.post("/api/rooms/{code}/queue", response_model=RoomSnapshot)
    async def add_guest_song(
        code: str, body: AddSongRequest, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        song = service.add_song(room, guest, body.video_id)
        await hub.broadcast_room(room.code)
        await hub.broadcast_activity(
            room.code,
            _activity_event(
                "song_added",
                f"{guest.name} added “{song.title}”",
                actor=guest.name,
                title=song.title,
            ),
            roles={"tv", "host"},
        )
        return service.snapshot_for(room, guest)

    @app.delete("/api/rooms/{code}/queue/{item_id}", response_model=RoomSnapshot)
    async def remove_guest_song(code: str, item_id: str, request: Request) -> RoomSnapshot:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        service.remove_own_song(room, guest, item_id)
        await hub.broadcast_room(room.code)
        return service.snapshot_for(room, guest)

    @app.post("/api/rooms/{code}/skip", response_model=RoomSnapshot)
    async def guest_skip(code: str, request: Request) -> RoomSnapshot:
        room = service.require_room(code)
        guest = service.require_guest(room, _guest_token(request))
        service.skip(room, guest)
        await hub.broadcast_room(room.code)
        return service.snapshot_for(room, guest)

    @app.get("/api/rooms/{code}/qr.svg")
    async def room_qr(code: str, request: Request) -> Response:
        room = service.require_room(code)
        join_url = _join_url(request, room.code)
        return Response(
            content=_qr_svg(join_url),
            media_type="image/svg+xml",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/rooms/{code}/host/state", response_model=HostState)
    async def host_state(code: str, request: Request) -> HostState:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        return HostState(
            room=service.snapshot_for(room, host=True),
            host_pin=room.host_pin if room.host_login_enabled else None,
            join_url=_join_url(request, room.code),
            tv_connected=hub.tv_connected(room.code),
            host_connected=hub.host_connected(room.code),
            direct_playback=direct_playback_enabled(),
            browser_resolver=browser_resolver_enabled(),
            public_relay=public_relay_enabled(),
            iframe_first=iframe_first_enabled(),
            ai_dj_available=ai_dj_service.available,
            ai_dj_capabilities=ai_dj_service.capabilities(),
        )

    @app.get("/api/rooms/{code}/host/search", response_model=SearchPageResponse)
    async def host_search(
        code: str,
        request: Request,
        q: str | None = Query(default=None),
        cursor: str | None = Query(default=None),
        mode: str = Query(default="karaoke"),
    ) -> SearchPageResponse:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        return await service.host_search(room, q, cursor, mode)

    @app.get("/api/rooms/{code}/host/suggest", response_model=SuggestResponse)
    async def host_suggest(
        code: str,
        request: Request,
        q: str = Query(default=""),
    ) -> SuggestResponse:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        return SuggestResponse(suggestions=await service.host_suggest(room, q))

    @app.post("/api/rooms/{code}/host/queue", response_model=RoomSnapshot)
    async def host_add_song(
        code: str, body: AddSongRequest, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        song = service.host_add_song(room, body.video_id)
        await hub.broadcast_room(room.code)
        await hub.broadcast_activity(
            room.code,
            _activity_event(
                "song_added",
                f"Host added “{song.title}”",
                actor="Host",
                title=song.title,
            ),
            roles={"tv"},
        )
        return service.snapshot_for(room, host=True)

    @app.post("/api/rooms/{code}/host/command", response_model=RoomSnapshot)
    async def host_command(
        code: str, body: HostCommand, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        tv_token = _tv_token(request)
        if tv_token is not None:
            service.require_tv(room, tv_token)
            command_name = (body.command or "").strip().lower()
            if command_name not in TV_PLAYER_COMMANDS:
                raise RoomError("This command requires host access", 403)
        else:
            service.require_host(room, _host_pin(request))
        service.handle_host_command(room, body)
        await hub.broadcast_room(room.code)
        return service.snapshot_for(room, host=True)

    @app.delete("/api/rooms/{code}/host/guests/{guest_id}", response_model=RoomSnapshot)
    async def host_kick_guest(
        code: str, guest_id: str, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        service.host_kick_guest(room, guest_id)
        await hub.broadcast_room(room.code)
        return service.snapshot_for(room, host=True)

    @app.post(
        "/api/rooms/{code}/join-requests/{request_id}/approve",
        response_model=RoomSnapshot,
    )
    async def host_approve_join(
        code: str, request_id: str, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        guest = service.approve_join_request(room, request_id)
        await hub.broadcast_room(room.code)
        await hub.broadcast_activity(
            room.code,
            _activity_event(
                "guest_joined",
                f"{guest.name} joined the room",
                actor=guest.name,
            ),
            roles={"tv", "host"},
        )
        return service.snapshot_for(room, host=True)

    @app.post(
        "/api/rooms/{code}/join-requests/{request_id}/deny",
        response_model=RoomSnapshot,
    )
    async def host_deny_join(
        code: str, request_id: str, request: Request
    ) -> RoomSnapshot:
        room = service.require_room(code)
        service.require_host(room, _host_pin(request))
        service.deny_join_request(room, request_id)
        await hub.broadcast_room(room.code)
        return service.snapshot_for(room, host=True)

    @app.get("/api/rooms/{code}/tv/state", response_model=HostState)
    async def tv_state(code: str, request: Request) -> HostState:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        return HostState(
            room=service.snapshot_for(room, tv=True),
            host_pin=room.host_pin if room.host_login_enabled else None,
            join_url=_join_url(request, room.code),
            tv_connected=hub.tv_connected(room.code),
            host_connected=hub.host_connected(room.code),
            direct_playback=direct_playback_enabled(),
            browser_resolver=browser_resolver_enabled(),
            public_relay=public_relay_enabled(),
            iframe_first=iframe_first_enabled(),
            ai_dj_available=ai_dj_service.available,
            ai_dj_capabilities=ai_dj_service.capabilities(),
        )

    @app.post("/api/rooms/{code}/tv/pause", status_code=204)
    async def tv_pause(code: str, request: Request) -> Response:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if service.pause_for_tv_leave(room):
            await hub.broadcast_room(room.code)
        return Response(status_code=204)

    @app.get("/api/rooms/{code}/dj/{clip_id}.{ext}")
    async def dj_audio(code: str, clip_id: str, ext: str, request: Request) -> Response:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if not DJ_CLIP_ID_RE.fullmatch(clip_id) or ext not in {"wav", "mp3"}:
            raise RoomError("Announcement not found", 404)
        clip = ai_dj_service.get_clip(clip_id)
        if clip is None or clip.format != ext:
            raise RoomError("Announcement not found", 404)
        media_type = "audio/wav" if clip.format == "wav" else "audio/mpeg"
        return Response(
            content=clip.data,
            media_type=media_type,
            headers={"Cache-Control": "private, max-age=300"},
        )

    @app.get(
        "/api/rooms/{code}/embeddable/{video_id}",
        response_model=EmbeddableResponse,
    )
    async def check_embeddable(
        code: str, video_id: str, request: Request
    ) -> EmbeddableResponse:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if not VIDEO_ID_RE.fullmatch(video_id):
            raise RoomError("Invalid video", 400)
        value = await app.state.embeddable_checker.check(video_id)
        service.set_embeddable(room, video_id, value)
        return EmbeddableResponse(video_id=video_id, embeddable=value)

    @app.post("/api/rooms/{code}/prefetch/{video_id}", status_code=202)
    async def prefetch_video(
        code: str,
        video_id: str,
        request: Request,
        background_tasks: BackgroundTasks,
    ) -> Response:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if not VIDEO_ID_RE.fullmatch(video_id):
            raise RoomError("Invalid video", 400)
        key = (room.code, video_id)
        if key not in prefetch_inflight:
            prefetch_inflight.add(key)
            background_tasks.add_task(prefetch_video_task, room, video_id)
        return Response(status_code=202)

    @app.get(
        "/api/rooms/{code}/resolve/{video_id}",
        response_model=DirectStreamsResponse,
    )
    async def resolve_direct_streams(
        code: str, video_id: str, request: Request
    ) -> DirectStreamsResponse:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if not VIDEO_ID_RE.fullmatch(video_id):
            raise RoomError("Invalid video", 400)
        if not direct_playback_enabled():
            raise RoomError("Direct playback is disabled", 503)
        try:
            return await run_in_threadpool(app.state.resolver.resolve, video_id)
        except PlaybackResolveError as exc:
            logger.warning("Direct playback unavailable for %s: %s", video_id, exc)
            raise RoomError("Direct playback unavailable", 502) from exc

    @app.get(
        "/api/rooms/{code}/resolve-public/{video_id}",
        response_model=PublicResolveResponse,
    )
    async def resolve_public_streams(
        code: str,
        video_id: str,
        request: Request,
        maxHeight: int = Query(default=1080),
        force: bool = Query(default=False),
    ) -> PublicResolveResponse:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if not VIDEO_ID_RE.fullmatch(video_id):
            raise RoomError("Invalid video", 400)
        if not public_relay_enabled() or not browser_resolver_enabled():
            raise RoomError("Public resolver relay is disabled", 503)
        height = max(144, min(1080, maxHeight))
        try:
            return await app.state.public_resolver.resolve(
                video_id,
                max_height=height,
                allow_muxed=True,
                force=force,
            )
        except PublicResolveError as exc:
            logger.warning("Public resolve relay failed for %s: %s", video_id, exc)
            raise RoomError("Public resolver unavailable", 502) from exc

    # ------------------------------------------------------------------ admin
    def _require_admin(request: Request) -> dict[str, Any]:
        if not admin_auth.enabled:
            raise RoomError("Admin login is not configured", 503)
        session = admin_auth.verify_session(request.cookies.get(ADMIN_COOKIE))
        if session is None:
            raise RoomError("Admin login required", 401)
        return session

    def _admin_connections(code: str) -> tuple[AdminConnections, list[WsClient]]:
        clients = list(hub.connections.get(code, set()))
        counts = AdminConnections()
        for client in clients:
            if client.role == "tv":
                counts.tv += 1
            elif client.role == "host":
                counts.host += 1
            elif client.role == "guest":
                counts.guest += 1
        return counts, clients

    def _admin_room_summary(room: Room) -> AdminRoomSummary:
        counts, _ = _admin_connections(room.code)
        return AdminRoomSummary(
            code=room.code,
            created_at=room.created_at,
            phase=room.phase,
            playback=room.playback,
            now_playing_title=room.now_playing.title if room.now_playing else None,
            now_playing_singer=room.now_playing.added_by if room.now_playing else None,
            queue_count=len(room.queue),
            guest_count=len(room.guests),
            max_guests=MAX_GUESTS,
            muted=room.muted,
            host_login_enabled=room.host_login_enabled,
            tv_connected=counts.tv > 0,
            host_connected=counts.host > 0,
            tv_connections=counts.tv,
            host_connections=counts.host,
            guest_connections=counts.guest,
            settings=room.settings.model_copy(deep=True),
        )

    def _admin_room_detail(room: Room, request: Request) -> AdminRoomDetail:
        counts, clients = _admin_connections(room.code)
        connected_guest_ids: set[str] = set()
        for client in clients:
            if client.role != "guest":
                continue
            guest = client.guest or room.guests.get(client.token or "")
            if guest is not None:
                connected_guest_ids.add(guest.id)
        guests = [
            AdminGuest(
                id=guest.id,
                name=guest.name,
                queued=sum(
                    1 for song in room.queue if song.owner_guest_id == guest.id
                ),
                singing=(
                    room.now_playing is not None
                    and room.now_playing.owner_guest_id == guest.id
                ),
                connected=guest.id in connected_guest_ids,
            )
            for guest in room.guests.values()
        ]
        return AdminRoomDetail(
            code=room.code,
            created_at=room.created_at,
            host_pin=room.host_pin,
            join_url=_join_url(request, room.code),
            host_url=_host_invite_url(request, room.code, room.host_pin),
            connected=bool(clients),
            tv_connected=counts.tv > 0,
            host_connected=counts.host > 0,
            connections=counts,
            guests=guests,
            room=service.snapshot_for(room, host=True),
            ai_dj_available=ai_dj_service.available,
            ai_dj_capabilities=ai_dj_service.capabilities(),
        )

    @app.get("/api/admin/me", response_model=AdminMe)
    async def admin_me(request: Request) -> AdminMe:
        if not admin_auth.enabled:
            return AdminMe(enabled=False)
        session = admin_auth.verify_session(request.cookies.get(ADMIN_COOKIE))
        if session is None:
            return AdminMe(enabled=True, authenticated=False)
        return AdminMe(
            enabled=True,
            authenticated=True,
            login=str(session.get("login") or ""),
            github_id=str(session.get("id") or "") or None,
        )

    @app.get("/api/admin/auth/github/start")
    async def admin_auth_start(request: Request) -> Response:
        if not admin_auth.enabled:
            raise RoomError("Admin login is not configured", 503)
        state = admin_auth.new_state()
        response = RedirectResponse(
            admin_auth.authorize_url(_admin_callback_url(request), state),
            status_code=302,
        )
        response.set_cookie(
            STATE_COOKIE,
            state,
            max_age=600,
            httponly=True,
            samesite="lax",
            secure=_request_is_https(request),
            path="/api/admin",
        )
        return response

    @app.get("/api/admin/auth/github/callback")
    async def admin_auth_callback(
        request: Request,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
    ) -> Response:
        if not admin_auth.enabled:
            raise RoomError("Admin login is not configured", 503)
        if error:
            return RedirectResponse("/admin?error=github", status_code=302)
        expected = request.cookies.get(STATE_COOKIE)
        if (
            not code
            or not state
            or not expected
            or not secrets.compare_digest(state, expected)
        ):
            raise RoomError("Invalid GitHub login state", 400)
        try:
            user = await admin_auth.fetch_github_user(
                code, _admin_callback_url(request)
            )
        except AdminAuthError as exc:
            raise RoomError(str(exc), 502) from exc
        if not admin_auth.is_super_admin(user):
            response = RedirectResponse("/admin?error=forbidden", status_code=302)
            response.delete_cookie(STATE_COOKIE, path="/api/admin")
            return response
        session_token = admin_auth.create_session(user)
        response = RedirectResponse("/admin", status_code=302)
        response.delete_cookie(STATE_COOKIE, path="/api/admin")
        response.set_cookie(
            ADMIN_COOKIE,
            session_token,
            max_age=admin_auth.session_ttl,
            httponly=True,
            samesite="lax",
            secure=_request_is_https(request),
            path="/",
        )
        return response

    @app.post("/api/admin/auth/logout", status_code=204)
    async def admin_logout() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(ADMIN_COOKIE, path="/")
        return response

    @app.get("/api/admin/overview", response_model=AdminOverview)
    async def admin_overview(request: Request) -> AdminOverview:
        session = _require_admin(request)
        rooms = sorted(
            service.rooms.values(), key=lambda room: room.created_at, reverse=True
        )
        summaries = [_admin_room_summary(room) for room in rooms]
        totals = AdminTotals(
            rooms=len(summaries),
            guests=sum(item.guest_count for item in summaries),
            queued_songs=sum(item.queue_count for item in summaries),
            hosts_connected=sum(item.host_connections for item in summaries),
            tvs_connected=sum(item.tv_connections for item in summaries),
            guest_connections=sum(item.guest_connections for item in summaries),
        )
        return AdminOverview(
            admin=AdminIdentity(
                login=str(session.get("login") or ""),
                github_id=str(session.get("id") or "") or None,
            ),
            totals=totals,
            rooms=summaries,
        )

    @app.get("/api/admin/rooms/{code}/host-qr.svg")
    async def admin_host_qr(code: str, request: Request) -> Response:
        _require_admin(request)
        room = service.require_room(code)
        if not room.host_login_enabled:
            raise RoomError("Host login is disabled", 409)
        invite_url = _host_invite_url(request, room.code, room.host_pin)
        return Response(
            content=_qr_svg(invite_url),
            media_type="image/svg+xml",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/admin/rooms/{code}", response_model=AdminRoomDetail)
    async def admin_room_detail(code: str, request: Request) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        return _admin_room_detail(room, request)

    @app.post("/api/admin/rooms/{code}/command", response_model=AdminRoomDetail)
    async def admin_room_command(
        code: str, body: HostCommand, request: Request
    ) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        service.handle_host_command(room, body)
        await hub.broadcast_room(room.code)
        return _admin_room_detail(room, request)

    @app.post(
        "/api/admin/rooms/{code}/join-requests/{request_id}/approve",
        response_model=AdminRoomDetail,
    )
    async def admin_approve_join(
        code: str, request_id: str, request: Request
    ) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        guest = service.approve_join_request(room, request_id)
        await hub.broadcast_room(room.code)
        await hub.broadcast_activity(
            room.code,
            _activity_event(
                "guest_joined",
                f"{guest.name} joined the room",
                actor=guest.name,
            ),
            roles={"tv", "host"},
        )
        return _admin_room_detail(room, request)

    @app.post(
        "/api/admin/rooms/{code}/join-requests/{request_id}/deny",
        response_model=AdminRoomDetail,
    )
    async def admin_deny_join(
        code: str, request_id: str, request: Request
    ) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        service.deny_join_request(room, request_id)
        await hub.broadcast_room(room.code)
        return _admin_room_detail(room, request)

    @app.delete(
        "/api/admin/rooms/{code}/guests/{guest_id}",
        response_model=AdminRoomDetail,
    )
    async def admin_kick_guest(
        code: str, guest_id: str, request: Request
    ) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        service.host_kick_guest(room, guest_id)
        await hub.broadcast_room(room.code)
        return _admin_room_detail(room, request)

    @app.delete("/api/admin/rooms/{code}/host", response_model=AdminRoomDetail)
    async def admin_kick_host(code: str, request: Request) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        service.rotate_host_pin(room)
        await hub.disconnect_role(
            room.code,
            "host",
            close_code=4401,
            reason="Host session revoked",
        )
        await hub.broadcast_room(room.code)
        return _admin_room_detail(room, request)

    @app.post("/api/admin/rooms/{code}/host-login", response_model=AdminRoomDetail)
    async def admin_set_host_login(
        code: str, body: HostLoginRequest, request: Request
    ) -> AdminRoomDetail:
        _require_admin(request)
        room = service.require_room(code)
        service.set_host_login(room, body.enabled)
        if not body.enabled:
            await hub.disconnect_role(
                room.code,
                "host",
                close_code=4403,
                reason="Host login is disabled by admin",
            )
        await hub.broadcast_room(room.code)
        return _admin_room_detail(room, request)

    @app.delete("/api/admin/rooms/{code}", status_code=204)
    async def admin_end_room(code: str, request: Request) -> Response:
        _require_admin(request)
        room = service.require_room(code)
        service.close_room(room.code)
        hub.close_room(room.code)
        return Response(status_code=204)

    @app.websocket("/ws/rooms/{code}")
    async def room_websocket(
        websocket: WebSocket,
        code: str,
        role: str = Query(default="guest"),
        token: str | None = Query(default=None),
        ai_dj: bool = Query(default=False),
        device_tts: bool = Query(default=False),
        device_tts_taglish: bool = Query(default=False),
    ) -> None:
        await websocket.accept()
        try:
            room = service.require_room(code)
        except RoomError as exc:
            await websocket.send_json({"type": "error", "error": exc.message})
            await websocket.close(code=4404 if exc.code == 404 else 4400)
            return

        guest: Guest | None = None
        try:
            if role == "guest":
                guest = service.require_guest(room, token)
            elif role == "host":
                service.require_host(room, token)
            elif role == "tv":
                service.require_tv(room, token)
            else:
                await websocket.send_json({"type": "error", "error": "Unknown role"})
                await websocket.close(code=4400)
                return
        except RoomError as exc:
            await websocket.send_json({"type": "error", "error": exc.message})
            await websocket.close(code=4403 if exc.code == 403 else 4401)
            return

        if role == "host" and hub.host_connected(room.code):
            await websocket.send_json(
                {
                    "type": "error",
                    "error": "Host panel is already active on another device",
                }
            )
            await websocket.close(code=4409, reason="Host panel already active")
            return

        client = WsClient(
            websocket=websocket,
            role=role,
            token=token,
            guest=guest,
            ai_dj_clips=role == "tv" and ai_dj,
            device_tts=role == "tv" and device_tts,
            device_tts_taglish=role == "tv" and device_tts_taglish,
        )
        hub.add(room.code, client)
        if not await hub.send_client(client, room):
            hub.remove(room.code, client)
            return
        # If this is a TV reconnecting mid-song, tell the browser to sync its player.
        if role == "tv" and room.now_playing is not None:
            with suppress(Exception):
                await websocket.send_json(
                    {
                        "type": "sync",
                        "phase": room.phase,
                        "playback": room.playback,
                        "video_id": room.now_playing.video_id,
                        "position_ms": room.playback_position_ms,
                    }
                )
        await hub.broadcast_room(room.code)

        try:
            while True:
                data: Any = await websocket.receive_json()
                if not isinstance(data, dict):
                    continue
                message_type = data.get("type")
                if message_type == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue
                if role == "tv" and message_type == "capabilities":
                    if "ai_dj" in data:
                        client.ai_dj_clips = bool(data.get("ai_dj"))
                    if "device_tts" in data:
                        client.device_tts = bool(data.get("device_tts"))
                    if "device_tts_taglish" in data:
                        client.device_tts_taglish = bool(
                            data.get("device_tts_taglish")
                        )
                    continue
                if role == "tv":
                    if message_type == "player_state":
                        service.on_player_state(room, data)
                    elif message_type == "ended":
                        service.on_player_ended(room, data.get("video_id"))
                    elif message_type == "player_error":
                        service.on_player_error(room, data)
                    elif message_type == "dj_state":
                        service.on_tv_dj_state(
                            room,
                            str(data.get("id") or ""),
                            str(data.get("state") or ""),
                        )
                    else:
                        continue
                    await hub.broadcast_room(room.code)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            hub.remove(room.code, client)
            room_still_open = service.rooms.get(room.code) is not None
            if role == "tv" and room_still_open:
                service.release_dj_hold(room)
            if role in {"tv", "host"} and room_still_open:
                with suppress(Exception):
                    await hub.broadcast_room(room.code)

    static_root = Path(static_dir) if static_dir is not None else STATIC_DIR_DEFAULT

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> Response:
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            return JSONResponse({"error": "Not found"}, status_code=404)
        root = static_root.resolve()
        if root.exists():
            candidate = (root / full_path).resolve() if full_path else root
            try:
                candidate.relative_to(root)
                inside = True
            except ValueError:
                inside = False
            if inside and candidate.is_file():
                if full_path.startswith("_app/immutable/") or (
                    full_path.startswith("fonts/") and full_path.endswith(".woff2")
                ):
                    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
                else:
                    headers = {"Cache-Control": "no-cache"}
                suffix = candidate.suffix.lower()
                if suffix == ".woff2":
                    media_type = "font/woff2"
                elif suffix == ".webmanifest":
                    media_type = "application/manifest+json"
                else:
                    media_type = None
                return FileResponse(candidate, headers=headers, media_type=media_type)
            if full_path.startswith("_app/") or (
                full_path and "." in Path(full_path).name
            ):
                return JSONResponse({"error": "Not found"}, status_code=404)
            for name in ("200.html", "index.html"):
                fallback = root / name
                if fallback.is_file():
                    return FileResponse(fallback, headers={"Cache-Control": "no-cache"})
        return JSONResponse(
            {"error": "Frontend build not found. Run `npm run build` in web/."},
            status_code=404,
        )

    return app


app = create_app()
