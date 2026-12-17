from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import uuid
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
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from .embeddable import EmbeddableChecker
from .errors import RoomError
from .models import (
    AddSongRequest,
    CreateRoomResponse,
    DirectStreamsResponse,
    EmbeddableResponse,
    HostCommand,
    HostState,
    JoinRequest,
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
from .room_service import Guest, Room, RoomService
from .search import InnerTubeSearchProvider, SearchProvider

logger = logging.getLogger("croonqueue.main")
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

STATIC_DIR_DEFAULT = Path(__file__).resolve().parents[2] / "web" / "build"


@dataclass(eq=False)
class WsClient:
    websocket: WebSocket
    role: str
    token: str | None
    guest: Guest | None = None


class Hub:
    def __init__(self, service: RoomService):
        self.service = service
        self.connections: dict[str, set[WsClient]] = {}
        self._background_tasks: set[asyncio.Task[Any]] = set()

    def add(self, code: str, client: WsClient) -> None:
        self.connections.setdefault(code, set()).add(client)

    def remove(self, code: str, client: WsClient) -> None:
        clients = self.connections.get(code)
        if clients is None:
            return
        clients.discard(client)
        if not clients:
            self.connections.pop(code, None)

    def tv_connected(self, code: str) -> bool:
        clients = self.connections.get(code, set())
        return any(client.role == "tv" for client in clients)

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
                snapshot = self.service.snapshot_for(room)
            snapshot = snapshot.model_copy(
                update={"tv_connected": self.tv_connected(room.code)}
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


def _join_url(request: Request, code: str) -> str:
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured:
        return f"{configured}/join/{code}"
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}/join/{code}"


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
) -> FastAPI:
    provider = search_provider or InnerTubeSearchProvider()
    service = RoomService(provider)
    hub = Hub(service)
    resolver = PlaybackResolver()
    relay_resolver = public_resolver or PublicResolver()
    embeddable = embeddable_checker or EmbeddableChecker()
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
                service.tick()
                for code, room in list(service.rooms.items()):
                    if room.dirty:
                        await hub.broadcast_room(code)

        task = asyncio.create_task(ticker())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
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
    app.state.service = service
    app.state.hub = hub
    app.state.resolver = resolver
    app.state.public_resolver = relay_resolver
    app.state.embeddable_checker = embeddable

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

    @app.post("/api/rooms/{code}/join", response_model=JoinResponse)
    async def join_room(code: str, body: JoinRequest) -> JoinResponse:
        room = service.require_room(code)
        result = service.join_guest(room, body.name)
        await hub.broadcast_room(room.code)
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
            host_pin=room.host_pin,
            join_url=_join_url(request, room.code),
            tv_connected=hub.tv_connected(room.code),
            direct_playback=direct_playback_enabled(),
            browser_resolver=browser_resolver_enabled(),
            public_relay=public_relay_enabled(),
            iframe_first=iframe_first_enabled(),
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

    @app.get("/api/rooms/{code}/tv/state", response_model=HostState)
    async def tv_state(code: str, request: Request) -> HostState:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        return HostState(
            room=service.snapshot_for(room),
            host_pin=room.host_pin,
            join_url=_join_url(request, room.code),
            tv_connected=hub.tv_connected(room.code),
            direct_playback=direct_playback_enabled(),
            browser_resolver=browser_resolver_enabled(),
            public_relay=public_relay_enabled(),
            iframe_first=iframe_first_enabled(),
        )

    @app.post("/api/rooms/{code}/tv/pause", status_code=204)
    async def tv_pause(code: str, request: Request) -> Response:
        room = service.require_room(code)
        service.require_tv(room, _tv_token(request))
        if service.pause_for_tv_leave(room):
            await hub.broadcast_room(room.code)
        return Response(status_code=204)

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

    @app.websocket("/ws/rooms/{code}")
    async def room_websocket(
        websocket: WebSocket,
        code: str,
        role: str = Query(default="guest"),
        token: str | None = Query(default=None),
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
            await websocket.close(code=4401)
            return

        client = WsClient(websocket=websocket, role=role, token=token, guest=guest)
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
                if role == "tv":
                    if message_type == "player_state":
                        service.on_player_state(room, data)
                    elif message_type == "ended":
                        service.on_player_ended(room, data.get("video_id"))
                    elif message_type == "player_error":
                        service.on_player_error(room, data)
                    else:
                        continue
                    await hub.broadcast_room(room.code)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            hub.remove(room.code, client)
            if role == "tv" and service.rooms.get(room.code) is not None:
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
                media_type = "font/woff2" if candidate.suffix.lower() == ".woff2" else None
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
