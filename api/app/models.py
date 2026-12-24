from pydantic import BaseModel, Field


class RoomSettings(BaseModel):
    qr_visible: bool = True
    joins_locked: bool = False
    strict_join: bool = False
    ad_free: bool = False
    guest_song_limit: int = 10
    songs_per_turn: int = 2
    first_come_first_served: bool = False
    ai_dj_enabled: bool = False
    ai_dj_provider: str = "fish"
    ai_dj_language: str = "taglish"
    ai_dj_style: str = "random"
    ai_dj_gender: str = "female"
    ai_dj_phases: str = "both"


class DjAnnouncement(BaseModel):
    id: str
    phase: str
    text: str
    audio_format: str = "wav"


class AiDjProviderCapability(BaseModel):
    id: str
    label: str
    available: bool = False
    languages: list[str] = Field(default_factory=list)
    genders: list[str] = Field(default_factory=list)
    quota_blocked: bool = False


class AiDjCapabilities(BaseModel):
    providers: list[AiDjProviderCapability] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    styles: list[str] = Field(default_factory=list)
    genders: list[str] = Field(default_factory=list)
    phases: list[str] = Field(default_factory=list)


class GuestInfo(BaseModel):
    id: str
    name: str
    queued: int = 0
    singing: bool = False


class QueueItem(BaseModel):
    id: str
    video_id: str
    title: str
    channel: str
    thumbnail_url: str
    duration_seconds: int
    added_by: str
    can_remove: bool = False
    owned_by_viewer: bool = False
    embeddable: bool | None = None


class RotationTurn(BaseModel):
    singer: str
    count: int
    song_ids: list[str] = Field(default_factory=list)


class HistoryEntry(BaseModel):
    id: str
    video_id: str
    title: str
    channel: str
    thumbnail_url: str
    duration_seconds: int
    added_by: str
    reason: str
    score: int | None = None


class JoinRequestInfo(BaseModel):
    id: str
    name: str


class RoomSnapshot(BaseModel):
    code: str
    now_playing: QueueItem | None = None
    queue: list[QueueItem] = Field(default_factory=list)
    rotation_turns: list[RotationTurn] = Field(default_factory=list)
    history: list[HistoryEntry] | None = None
    join_requests: list[JoinRequestInfo] | None = None
    settings: RoomSettings = Field(default_factory=RoomSettings)
    muted: bool = False
    guest_count: int = 0
    max_guests: int = 20
    guests: list[GuestInfo] | None = None
    host_login_enabled: bool = True
    host_pin: str | None = None
    tv_connected: bool = False
    host_connected: bool = False
    can_skip: bool = False
    playback: str | None = None
    playback_position_ms: int = 0
    playback_duration_ms: int = 0
    guest_is_singing: bool = False
    guest_songs_ahead: int | None = None
    guest_name: str | None = None
    phase: str = "IDLE"
    countdown_seconds: int = 0
    countdown_total: int = 0
    countdown_paused: bool = False
    countdown_waiting_for_dj: bool = False
    score: int | None = None
    score_stars: int | None = None
    playback_error: str | None = None
    notice: str | None = None
    dj_announcement: DjAnnouncement | None = None


class CreateRoomResponse(BaseModel):
    code: str
    tv_token: str
    host_pin: str
    room: RoomSnapshot


class JoinRequest(BaseModel):
    name: str


class JoinResponse(BaseModel):
    status: str = "joined"
    token: str
    room: RoomSnapshot


class JoinPendingResponse(BaseModel):
    status: str = "pending"
    request_id: str
    name: str


class JoinRequestStatusResponse(BaseModel):
    status: str
    request_id: str
    token: str | None = None
    room: RoomSnapshot | None = None


class SearchResult(BaseModel):
    video_id: str
    title: str
    channel: str
    thumbnail_url: str
    duration_seconds: int


class SearchPageResponse(BaseModel):
    results: list[SearchResult] = Field(default_factory=list)
    next_cursor: str | None = None


class SuggestResponse(BaseModel):
    suggestions: list[str] = Field(default_factory=list)


class AddSongRequest(BaseModel):
    video_id: str


class EmbeddableResponse(BaseModel):
    video_id: str
    embeddable: bool | None = None


class HostCommand(BaseModel):
    command: str
    item_id: str | None = None
    video_id: str | None = None
    visible: bool | None = None
    locked: bool | None = None
    paused: bool | None = None
    ad_free: bool | None = None
    guest_song_limit: int | None = None
    songs_per_turn: int | None = None
    first_come_first_served: bool | None = None
    strict_join: bool | None = None
    muted: bool | None = None
    ai_dj_enabled: bool | None = None
    ai_dj_provider: str | None = None
    ai_dj_language: str | None = None
    ai_dj_style: str | None = None
    ai_dj_gender: str | None = None
    ai_dj_phases: str | None = None


class HostLoginRequest(BaseModel):
    enabled: bool


class HostState(BaseModel):
    room: RoomSnapshot
    host_pin: str | None = None
    join_url: str
    tv_connected: bool = False
    host_connected: bool = False
    direct_playback: bool = True
    browser_resolver: bool = True
    public_relay: bool = True
    iframe_first: bool = False
    ai_dj_available: bool = False
    ai_dj_capabilities: AiDjCapabilities | None = None


class DirectMedia(BaseModel):
    url: str
    mime_type: str


class DirectStreamsResponse(BaseModel):
    video_id: str
    title: str = ""
    duration_ms: int = 0
    video: DirectMedia
    audio: DirectMedia


class PublicResolveResponse(DirectStreamsResponse):
    provider: str
    instance: str
    height: int = 0
    muxed: bool = False
    proxied: bool = False


class ApiError(BaseModel):
    error: str
