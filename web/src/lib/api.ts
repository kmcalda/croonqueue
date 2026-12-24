import type {
	AdminMe,
	AdminOverview,
	AdminRoomDetail,
	CreateRoomResponse,
	DirectStreamsResponse,
	EmbeddableResponse,
	HostCommand,
	HostState,
	JoinPendingResponse,
	JoinRequestStatusResponse,
	JoinResponse,
	PublicResolveResponse,
	ResolvedStreamsResult,
	RoomSnapshot,
	SearchMode,
	SearchPageResponse,
	SuggestResponse
} from './types';

export class ApiError extends Error {
	status: number;

	constructor(message: string, status: number) {
		super(message);
		this.name = 'ApiError';
		this.status = status;
	}
}

async function request<T>(
	path: string,
	options: RequestInit = {},
	headers: Record<string, string> = {}
): Promise<T> {
	let response: Response;
	try {
		response = await fetch(path, {
			...options,
			headers: {
				'Content-Type': 'application/json',
				...headers,
				...(options.headers as Record<string, string> | undefined)
			}
		});
	} catch {
		throw new ApiError('Network error. Check your connection and try again.', 0);
	}
	if (response.status === 204) {
		return undefined as T;
	}
	let payload: unknown = null;
	try {
		payload = await response.json();
	} catch {
		payload = null;
	}
	if (!response.ok) {
		const message =
			payload && typeof payload === 'object' && 'error' in payload
				? String((payload as { error: unknown }).error)
				: `Request failed (${response.status})`;
		throw new ApiError(message, response.status);
	}
	return payload as T;
}

export function createRoom(): Promise<CreateRoomResponse> {
	return request<CreateRoomResponse>('/api/rooms', { method: 'POST' });
}

export function getRoom(code: string, guestToken?: string | null): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}`,
		{},
		guestToken ? { 'X-Guest-Token': guestToken } : {}
	);
}

export function joinRoom(
	code: string,
	name: string
): Promise<JoinResponse | JoinPendingResponse> {
	return request<JoinResponse | JoinPendingResponse>(
		`/api/rooms/${encodeURIComponent(code)}/join`,
		{
			method: 'POST',
			body: JSON.stringify({ name })
		}
	);
}

export function joinRequestStatus(
	code: string,
	requestId: string
): Promise<JoinRequestStatusResponse> {
	return request<JoinRequestStatusResponse>(
		`/api/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}`
	);
}

export function cancelJoinRequest(code: string, requestId: string): Promise<void> {
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}`,
		{ method: 'DELETE' }
	);
}

export function leaveRoom(
	code: string,
	token: string,
	options: { keepalive?: boolean } = {}
): Promise<void> {
	const init: RequestInit = { method: 'DELETE' };
	if (options.keepalive) init.keepalive = true;
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}/guest`,
		init,
		{ 'X-Guest-Token': token }
	);
}

export function closeRoom(code: string, tvToken: string): Promise<void> {
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}`,
		{ method: 'DELETE' },
		{ 'X-TV-Token': tvToken }
	);
}

export function hostKickGuest(
	code: string,
	pin: string,
	guestId: string
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/host/guests/${encodeURIComponent(guestId)}`,
		{ method: 'DELETE' },
		{ 'X-Host-Pin': pin }
	);
}

export function closeRoomWithHostPin(code: string, pin: string): Promise<void> {
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}`,
		{ method: 'DELETE' },
		{ 'X-Host-Pin': pin }
	);
}

export function pauseTvRoom(code: string, tvToken: string): Promise<void> {
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}/tv/pause`,
		{ method: 'POST', keepalive: true },
		{ 'X-TV-Token': tvToken }
	);
}

export async function downloadDjClip(
	code: string,
	tvToken: string,
	clipId: string,
	audioFormat = 'wav'
): Promise<Blob> {
	const format = audioFormat === 'mp3' ? 'mp3' : 'wav';
	let response: Response;
	try {
		response = await fetch(
			`/api/rooms/${encodeURIComponent(code)}/dj/${encodeURIComponent(clipId)}.${format}`,
			{ headers: { 'X-TV-Token': tvToken } }
		);
	} catch {
		throw new ApiError('Network error. Check your connection and try again.', 0);
	}
	if (!response.ok) {
		let message = `Request failed (${response.status})`;
		try {
			const payload: unknown = await response.json();
			if (payload && typeof payload === 'object' && 'error' in payload) {
				message = String((payload as { error: unknown }).error);
			}
		} catch {
			// keep the status-based message
		}
		throw new ApiError(message, response.status);
	}
	return response.blob();
}

export function guestSearch(
	code: string,
	token: string,
	query: string,
	cursor: string | null,
	mode: SearchMode = 'karaoke'
): Promise<SearchPageResponse> {
	const params = new URLSearchParams();
	if (query) params.set('q', query);
	if (cursor) params.set('cursor', cursor);
	params.set('mode', mode);
	return request<SearchPageResponse>(
		`/api/rooms/${encodeURIComponent(code)}/search?${params.toString()}`,
		{},
		{ 'X-Guest-Token': token }
	);
}

export async function guestSuggest(
	code: string,
	token: string,
	query: string
): Promise<string[]> {
	const params = new URLSearchParams({ q: query });
	const response = await request<SuggestResponse>(
		`/api/rooms/${encodeURIComponent(code)}/suggest?${params.toString()}`,
		{},
		{ 'X-Guest-Token': token }
	);
	return response.suggestions ?? [];
}

export function guestAddSong(code: string, token: string, videoId: string): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/queue`,
		{ method: 'POST', body: JSON.stringify({ video_id: videoId }) },
		{ 'X-Guest-Token': token }
	);
}

export function guestRemoveSong(
	code: string,
	token: string,
	itemId: string
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/queue/${encodeURIComponent(itemId)}`,
		{ method: 'DELETE' },
		{ 'X-Guest-Token': token }
	);
}

export function guestSkip(code: string, token: string): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/skip`,
		{ method: 'POST' },
		{ 'X-Guest-Token': token }
	);
}

export function getTvState(code: string, tvToken: string): Promise<HostState> {
	return request<HostState>(
		`/api/rooms/${encodeURIComponent(code)}/tv/state`,
		{},
		{ 'X-TV-Token': tvToken }
	);
}

export async function checkEmbeddable(
	code: string,
	tvToken: string,
	videoId: string
): Promise<boolean | null> {
	const body = await request<EmbeddableResponse>(
		`/api/rooms/${encodeURIComponent(code)}/embeddable/${encodeURIComponent(videoId)}`,
		{},
		{ 'X-TV-Token': tvToken }
	);
	return body.embeddable ?? null;
}

export function prefetchVideo(
	code: string,
	tvToken: string,
	videoId: string
): Promise<void> {
	return request<void>(
		`/api/rooms/${encodeURIComponent(code)}/prefetch/${encodeURIComponent(videoId)}`,
		{ method: 'POST' },
		{ 'X-TV-Token': tvToken }
	).then(() => undefined);
}

export function resolveDirectStreams(
	code: string,
	tvToken: string,
	videoId: string
): Promise<DirectStreamsResponse> {
	return request<DirectStreamsResponse>(
		`/api/rooms/${encodeURIComponent(code)}/resolve/${encodeURIComponent(videoId)}`,
		{},
		{ 'X-TV-Token': tvToken }
	);
}

export async function resolvePublicStreamsViaServer(
	code: string,
	tvToken: string,
	videoId: string,
	options: { force?: boolean; maxHeight?: number } = {}
): Promise<ResolvedStreamsResult> {
	const params = new URLSearchParams();
	if (options.maxHeight) params.set('maxHeight', String(options.maxHeight));
	if (options.force) params.set('force', 'true');
	const body = await request<PublicResolveResponse>(
		`/api/rooms/${encodeURIComponent(code)}/resolve-public/${encodeURIComponent(videoId)}?${params.toString()}`,
		{},
		{ 'X-TV-Token': tvToken }
	);
	return {
		streams: {
			video_id: body.video_id,
			title: body.title,
			duration_ms: body.duration_ms,
			video: body.video,
			audio: body.audio,
			muxed: Boolean(body.muxed)
		},
		provider: body.provider === 'piped' ? 'piped' : 'invidious',
		instance: body.instance,
		height: body.height,
		muxed: Boolean(body.muxed),
		relayed: true
	};
}

export function getHostState(code: string, pin: string): Promise<HostState> {
	return request<HostState>(
		`/api/rooms/${encodeURIComponent(code)}/host/state`,
		{},
		{ 'X-Host-Pin': pin }
	);
}

export function hostSearch(
	code: string,
	pin: string,
	query: string,
	cursor: string | null,
	mode: SearchMode = 'karaoke'
): Promise<SearchPageResponse> {
	const params = new URLSearchParams();
	if (query) params.set('q', query);
	if (cursor) params.set('cursor', cursor);
	params.set('mode', mode);
	return request<SearchPageResponse>(
		`/api/rooms/${encodeURIComponent(code)}/host/search?${params.toString()}`,
		{},
		{ 'X-Host-Pin': pin }
	);
}

export async function hostSuggest(
	code: string,
	pin: string,
	query: string
): Promise<string[]> {
	const params = new URLSearchParams({ q: query });
	const response = await request<SuggestResponse>(
		`/api/rooms/${encodeURIComponent(code)}/host/suggest?${params.toString()}`,
		{},
		{ 'X-Host-Pin': pin }
	);
	return response.suggestions ?? [];
}

export function hostAddSong(code: string, pin: string, videoId: string): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/host/queue`,
		{ method: 'POST', body: JSON.stringify({ video_id: videoId }) },
		{ 'X-Host-Pin': pin }
	);
}

export function hostCommand(
	code: string,
	pin: string,
	command: HostCommand
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/host/command`,
		{ method: 'POST', body: JSON.stringify(command) },
		{ 'X-Host-Pin': pin }
	);
}

export function tvHostCommand(
	code: string,
	tvToken: string,
	command: HostCommand
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/host/command`,
		{ method: 'POST', body: JSON.stringify(command) },
		{ 'X-TV-Token': tvToken }
	);
}

export function hostApproveJoin(
	code: string,
	pin: string,
	requestId: string
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}/approve`,
		{ method: 'POST' },
		{ 'X-Host-Pin': pin }
	);
}

export function hostDenyJoin(
	code: string,
	pin: string,
	requestId: string
): Promise<RoomSnapshot> {
	return request<RoomSnapshot>(
		`/api/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}/deny`,
		{ method: 'POST' },
		{ 'X-Host-Pin': pin }
	);
}

export function wsUrl(path: string): string {
	const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
	return `${scheme}//${window.location.host}${path}`;
}

export function adminMe(): Promise<AdminMe> {
	return request<AdminMe>('/api/admin/me');
}

export function adminLogout(): Promise<void> {
	return request<void>('/api/admin/auth/logout', { method: 'POST' });
}

export function adminOverview(): Promise<AdminOverview> {
	return request<AdminOverview>('/api/admin/overview');
}

export function adminRoom(code: string): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(`/api/admin/rooms/${encodeURIComponent(code)}`);
}

export function adminCommand(code: string, command: HostCommand): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(`/api/admin/rooms/${encodeURIComponent(code)}/command`, {
		method: 'POST',
		body: JSON.stringify(command)
	});
}

export function adminKickGuest(code: string, guestId: string): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(
		`/api/admin/rooms/${encodeURIComponent(code)}/guests/${encodeURIComponent(guestId)}`,
		{ method: 'DELETE' }
	);
}

export function adminKickHost(code: string): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(`/api/admin/rooms/${encodeURIComponent(code)}/host`, {
		method: 'DELETE'
	});
}

export function adminSetHostLogin(code: string, enabled: boolean): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(
		`/api/admin/rooms/${encodeURIComponent(code)}/host-login`,
		{
			method: 'POST',
			body: JSON.stringify({ enabled })
		}
	);
}

export function adminApproveJoin(code: string, requestId: string): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(
		`/api/admin/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}/approve`,
		{ method: 'POST' }
	);
}

export function adminDenyJoin(code: string, requestId: string): Promise<AdminRoomDetail> {
	return request<AdminRoomDetail>(
		`/api/admin/rooms/${encodeURIComponent(code)}/join-requests/${encodeURIComponent(requestId)}/deny`,
		{ method: 'POST' }
	);
}

export function adminEndRoom(code: string): Promise<void> {
	return request<void>(`/api/admin/rooms/${encodeURIComponent(code)}`, { method: 'DELETE' });
}
