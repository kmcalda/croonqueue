export interface RoomSettings {
	qr_visible: boolean;
	joins_locked: boolean;
	strict_join?: boolean;
	ad_free?: boolean;
	guest_song_limit?: number;
	songs_per_turn?: number;
	first_come_first_served?: boolean;
	ai_dj_enabled?: boolean;
	ai_dj_provider?: string;
	ai_dj_language?: string;
	ai_dj_style?: string;
	ai_dj_gender?: string;
	ai_dj_phases?: string;
}

export interface AiDjProviderCapability {
	id: string;
	label: string;
	available: boolean;
	languages: string[];
	genders: string[];
	quota_blocked?: boolean;
}

export interface AiDjCapabilities {
	providers: AiDjProviderCapability[];
	languages: string[];
	styles: string[];
	genders: string[];
	phases: string[];
}

export interface JoinRequestInfo {
	id: string;
	name: string;
}

export interface JoinPendingResponse {
	status: 'pending';
	request_id: string;
	name: string;
}

export interface JoinRequestStatusResponse {
	status: 'pending' | 'approved' | 'denied' | 'expired' | string;
	request_id: string;
	token?: string | null;
	room?: RoomSnapshot | null;
}

export interface GuestInfo {
	id: string;
	name: string;
	queued: number;
	singing: boolean;
}

export interface QueueItem {
	id: string;
	video_id: string;
	title: string;
	channel: string;
	thumbnail_url: string;
	duration_seconds: number;
	added_by: string;
	can_remove: boolean;
	owned_by_viewer: boolean;
	embeddable?: boolean | null;
}

export interface RotationTurn {
	singer: string;
	count: number;
	song_ids: string[];
}

export interface HistoryEntry {
	id: string;
	video_id: string;
	title: string;
	channel: string;
	thumbnail_url: string;
	duration_seconds: number;
	added_by: string;
	reason: string;
	score?: number | null;
}

export interface RoomSnapshot {
	code: string;
	now_playing: QueueItem | null;
	queue: QueueItem[];
	rotation_turns?: RotationTurn[];
	history?: HistoryEntry[] | null;
	join_requests?: JoinRequestInfo[] | null;
	settings: RoomSettings;
	muted?: boolean;
	guest_count: number;
	max_guests: number;
	guests?: GuestInfo[] | null;
	host_login_enabled?: boolean;
	host_pin?: string | null;
	tv_connected: boolean;
	host_connected?: boolean;
	can_skip: boolean;
	playback: string | null;
	playback_position_ms: number;
	playback_duration_ms: number;
	guest_is_singing: boolean;
	guest_songs_ahead: number | null;
	guest_name?: string | null;
	phase: 'IDLE' | 'INTRO' | 'PLAYBACK' | 'SCORE' | 'NEXT';
	countdown_seconds: number;
	countdown_total: number;
	countdown_paused: boolean;
	countdown_waiting_for_dj?: boolean;
	score: number | null;
	score_stars: number | null;
	playback_error: string | null;
	notice: string | null;
	dj_announcement?: {
		id: string;
		phase: string;
		text: string;
		audio_format?: string;
	} | null;
}

export interface CreateRoomResponse {
	code: string;
	tv_token: string;
	host_pin: string;
	room: RoomSnapshot;
}

export interface JoinResponse {
	token: string;
	room: RoomSnapshot;
}

export type SearchMode = 'karaoke' | 'lyrics' | 'music_video';

export interface SearchResult {
	video_id: string;
	title: string;
	channel: string;
	thumbnail_url: string;
	duration_seconds: number;
}

export interface SearchPageResponse {
	results: SearchResult[];
	next_cursor: string | null;
}

export interface SuggestResponse {
	suggestions: string[];
}

export interface DirectMedia {
	url: string;
	mime_type: string;
}

export interface DirectStreamsResponse {
	video_id: string;
	title: string;
	duration_ms: number;
	video: DirectMedia;
	audio: DirectMedia;
	muxed?: boolean;
}

export type PublicResolveResponse = DirectStreamsResponse & {
	provider: 'invidious' | 'piped';
	instance: string;
	height: number;
	muxed: boolean;
	proxied?: boolean;
};

export interface EmbeddableResponse {
	video_id: string;
	embeddable: boolean | null;
}

export interface ResolveStreamsOptions {
	force?: boolean;
	maxHeight?: number;
	allowMuxed?: boolean;
}

export interface ResolvedStreamsResult {
	streams: DirectStreamsResponse;
	provider: 'invidious' | 'piped';
	instance: string;
	height: number;
	muxed: boolean;
	relayed?: boolean;
}

export interface HostState {
	room: RoomSnapshot;
	host_pin?: string | null;
	join_url: string;
	tv_connected: boolean;
	direct_playback: boolean;
	browser_resolver: boolean;
	public_relay: boolean;
	iframe_first?: boolean;
	ai_dj_available?: boolean;
	ai_dj_capabilities?: AiDjCapabilities | null;
}

export type HostCommandName =
	| 'play'
	| 'pause'
	| 'continue'
	| 'skip'
	| 'stop'
	| 'remove'
	| 'clear_queue'
	| 'shuffle'
	| 'set_qr'
	| 'set_lock'
	| 'set_ad_free'
	| 'set_song_limit'
	| 'set_songs_per_turn'
	| 'set_first_come_first_served'
	| 'set_strict_join'
	| 'set_muted'
	| 'set_ai_dj'
	| 'set_ai_dj_provider'
	| 'set_ai_dj_language'
	| 'set_ai_dj_style'
	| 'set_ai_dj_gender'
	| 'set_ai_dj_phases'
	| 'clear_guests'
	| 'pause_countdown';

export interface HostCommand {
	command: HostCommandName;
	item_id?: string | null;
	video_id?: string | null;
	visible?: boolean | null;
	locked?: boolean | null;
	paused?: boolean | null;
	ad_free?: boolean | null;
	guest_song_limit?: number | null;
	songs_per_turn?: number | null;
	first_come_first_served?: boolean | null;
	strict_join?: boolean | null;
	muted?: boolean | null;
	ai_dj_enabled?: boolean | null;
	ai_dj_provider?: string | null;
	ai_dj_language?: string | null;
	ai_dj_style?: string | null;
	ai_dj_gender?: string | null;
	ai_dj_phases?: string | null;
}

export interface AdminMe {
	enabled: boolean;
	authenticated: boolean;
	login?: string | null;
	github_id?: string | null;
}

export interface AdminIdentity {
	login: string;
	github_id?: string | null;
}

export interface AdminTotals {
	rooms: number;
	guests: number;
	queued_songs: number;
	hosts_connected: number;
	tvs_connected: number;
	guest_connections: number;
}

export interface AdminRoomSummary {
	code: string;
	created_at: number;
	phase: string;
	playback: string;
	now_playing_title: string | null;
	now_playing_singer: string | null;
	queue_count: number;
	guest_count: number;
	max_guests: number;
	muted: boolean;
	host_login_enabled?: boolean;
	tv_connected: boolean;
	host_connected: boolean;
	tv_connections: number;
	host_connections: number;
	guest_connections: number;
	settings: RoomSettings;
}

export interface AdminOverview {
	admin: AdminIdentity;
	totals: AdminTotals;
	rooms: AdminRoomSummary[];
}

export interface AdminGuest {
	id: string;
	name: string;
	queued: number;
	singing: boolean;
	connected: boolean;
}

export interface AdminRoomDetail {
	code: string;
	created_at: number;
	host_pin: string;
	join_url: string;
	host_url: string;
	connected: boolean;
	tv_connected: boolean;
	host_connected: boolean;
	connections: { tv: number; host: number; guest: number };
	guests: AdminGuest[];
	room: RoomSnapshot;
	ai_dj_available?: boolean;
	ai_dj_capabilities?: AiDjCapabilities | null;
}

export interface ActivityEvent {
	id: string;
	kind: 'guest_joined' | 'song_added';
	message: string;
	actor?: string;
	title?: string;
}

export interface WsMessage {
	type: string;
	room?: RoomSnapshot;
	activity?: ActivityEvent;
	command?: string;
	video_id?: string | null;
	position_ms?: number;
	state?: string;
	phase?: string;
	playback?: string;
	message?: string;
	error?: string;
	reason?: string;
	[key: string]: unknown;
}
