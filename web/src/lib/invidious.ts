import type {
	DirectMedia,
	DirectStreamsResponse,
	ResolveStreamsOptions,
	ResolvedStreamsResult
} from './types';

const DEFAULT_INSTANCES = [
	'https://yt.chocolatemoo53.com',
	'https://eu.yt.chocolatemoo53.com'
];
const INSTANCES_LIST_URL = 'https://api.invidious.io/instances.json?sort_by=type,users';
const RESOLVE_TTL_MS = 5 * 60 * 1000;
const INSTANCES_TTL_MS = 60 * 60 * 1000;
const INSTANCE_COOLDOWN_MS = 30 * 1000;
const FETCH_TIMEOUT_MS = 5000;
const PROBE_TIMEOUT_MS = 5000;
const DEFAULT_MAX_HEIGHT = 1080;
const COMPANION_BASE_URL = 'https://yt.chocolatemoo53.com';

interface CachedVideo {
	expiresAt: number;
	data: InvidiousVideo;
	instance: string;
}

interface InvidiousFormat {
	itag?: string | number;
	type?: string;
	qualityLabel?: string | null;
	height?: number | string | null;
	bitrate?: string | number | null;
	url?: string;
}

interface InvidiousVideo {
	title?: string;
	lengthSeconds?: number | string;
	adaptiveFormats?: InvidiousFormat[];
}

const streamCache = new Map<string, CachedVideo>();
let instanceListCache: { expiresAt: number; instances: string[] } | null = null;
let instanceListPromise: Promise<string[]> | null = null;
const instanceCooldowns = new Map<string, number>();

async function fetchWithTimeout(
	input: RequestInfo | URL,
	init: RequestInit,
	timeoutMs: number
): Promise<Response> {
	return fetch(input, { ...init, signal: AbortSignal.timeout(timeoutMs) });
}

async function discoverInstances(): Promise<string[]> {
	const now = Date.now();
	if (instanceListCache && instanceListCache.expiresAt > now) {
		return instanceListCache.instances;
	}
	// Never block playback on the third-party instance directory: start with
	// the known instances and merge discovered ones in the background.
	if (!instanceListPromise) {
		instanceListPromise = (async () => {
			const discovered: string[] = [];
			try {
				const response = await fetchWithTimeout(
					INSTANCES_LIST_URL,
					{ headers: { Accept: 'application/json' } },
					3000
				);
				if (response.ok) {
					const payload: unknown = await response.json();
					if (Array.isArray(payload)) {
						for (const entry of payload) {
							if (!Array.isArray(entry) || entry.length < 2) continue;
							const info = entry[1] as Record<string, unknown> | null;
							if (
								!info ||
								info.type !== 'https' ||
								info.api !== true ||
								info.cors !== true ||
								typeof info.uri !== 'string'
							) {
								continue;
							}
							const uri = info.uri.replace(/\/+$/, '');
							if (!discovered.includes(uri)) discovered.push(uri);
						}
					}
				}
			} catch {
				// Fall back to known instances below.
			}
			const merged: string[] = [];
			for (const instance of [...DEFAULT_INSTANCES, ...discovered]) {
				if (!merged.includes(instance)) merged.push(instance);
			}
			instanceListCache = {
				expiresAt: Date.now() + INSTANCES_TTL_MS,
				instances: merged
			};
			return merged;
		})().finally(() => {
			instanceListPromise = null;
		});
	}
	return DEFAULT_INSTANCES;
}

async function probeMediaUrl(url: string): Promise<string | null> {
	try {
		// Use the same open-ended Range media elements send, then return the
		// final redirected URL so the video/audio requests hit the exact node
		// that passed this browser-side probe.
		const response = await fetchWithTimeout(
			url,
			{ headers: { Range: 'bytes=0-' }, cache: 'no-store' },
			PROBE_TIMEOUT_MS
		);
		const ok = response.status === 200 || response.status === 206;
		try {
			await response.body?.cancel();
		} catch {
			// ignore
		}
		return ok ? response.url : null;
	} catch {
		return null;
	}
}

async function probeStreams(
	streams: DirectStreamsResponse,
	muxed: boolean
): Promise<{ video: string; audio: string } | null> {
	const shared = muxed || streams.video.url === streams.audio.url;
	const [videoUrl, audioUrl] = await Promise.all([
		probeMediaUrl(streams.video.url),
		shared ? Promise.resolve(null) : probeMediaUrl(streams.audio.url)
	]);
	if (!videoUrl) return null;
	if (shared) return { video: videoUrl, audio: videoUrl };
	if (!audioUrl) return null;
	return { video: videoUrl, audio: audioUrl };
}

function isHttpUrl(value: unknown): value is string {
	return typeof value === 'string' && (value.startsWith('https://') || value.startsWith('http://'));
}

function isGooglevideoUrl(value: unknown): value is string {
	if (!isHttpUrl(value)) return false;
	try {
		const host = new URL(value).hostname.toLowerCase();
		return host === 'googlevideo.com' || host.endsWith('.googlevideo.com');
	} catch {
		return false;
	}
}

function isProxyUrl(value: unknown): value is string {
	if (!isHttpUrl(value)) return false;
	if (isGooglevideoUrl(value)) return false;
	try {
		return new URL(value).pathname.toLowerCase().includes('/videoplayback');
	} catch {
		return false;
	}
}

function isCompanionUrl(value: unknown): value is string {
	if (!isHttpUrl(value)) return false;
	try {
		return new URL(value).pathname.toLowerCase().includes('/companion/');
	} catch {
		return false;
	}
}

function preferPlayable<T extends { url?: string }>(formats: T[]): T[] {
	// The Invidious /videoplayback proxy supports Range requests and full
	// playback; companion SABR URLs can stop serving around ~60 seconds.
	const proxy = formats.filter((format) => isProxyUrl(format.url));
	if (proxy.length > 0) return proxy;
	const companion = formats.filter((format) => isCompanionUrl(format.url));
	return companion.length > 0 ? companion : formats;
}

function mediaUrl(
	videoId: string,
	format: InvidiousFormat,
	kind: 'video' | 'audio'
): string {
	const rawUrl = String(format.url);
	if (isGooglevideoUrl(rawUrl) || isProxyUrl(rawUrl) || isCompanionUrl(rawUrl)) return rawUrl;
	const params = new URLSearchParams({
		video_id: videoId,
		itag: String(format.itag ?? ''),
		is_audio: kind === 'audio' ? '1' : '0',
		sabr_url: rawUrl,
		mime: String(format.type || (kind === 'video' ? 'video/mp4' : 'audio/mp4'))
	});
	return `${COMPANION_BASE_URL}/companion/sabr-segment?${params.toString()}`;
}

function parseHeight(format: InvidiousFormat): number {
	const label = String(format.qualityLabel || '');
	const match = label.match(/(\d+)/);
	if (match) return Number(match[1]);
	const height = Number(format.height);
	return Number.isFinite(height) && height > 0 ? height : 0;
}

function parseBitrate(format: InvidiousFormat): number {
	const value = Number(format.bitrate);
	return Number.isFinite(value) ? value : 0;
}

function mimeType(format: InvidiousFormat, fallback: string): string {
	const raw = String(format.type || fallback);
	return raw.split(';')[0].trim() || fallback;
}

export function parseInvidiousVideo(
	videoId: string,
	data: InvidiousVideo,
	options: Pick<ResolveStreamsOptions, 'maxHeight'> = {}
): { streams: DirectStreamsResponse; height: number } {
	const formats = Array.isArray(data.adaptiveFormats) ? data.adaptiveFormats : [];
	if (formats.length === 0) {
		throw new Error('No adaptive formats from public resolver');
	}
	const maxHeight = options.maxHeight ?? DEFAULT_MAX_HEIGHT;
	const videoCandidates = preferPlayable(
		formats.filter(
			(format) => isHttpUrl(format.url) && String(format.type || '').startsWith('video/')
		)
	);
	const audioCandidates = preferPlayable(
		formats.filter(
			(format) => isHttpUrl(format.url) && String(format.type || '').startsWith('audio/')
		)
	);
	if (videoCandidates.length === 0 || audioCandidates.length === 0) {
		throw new Error('Public resolver did not return video and audio streams');
	}

	const withinCap = videoCandidates.filter((format) => {
		const height = parseHeight(format);
		return height === 0 || height <= maxHeight;
	});
	const videoPool = withinCap.length > 0 ? withinCap : videoCandidates;

	function videoScore(format: InvidiousFormat): [number, number, number] {
		const type = String(format.type || '').toLowerCase();
		const h264 = type.includes('avc1') && type.includes('mp4') ? 1 : 0;
		return [h264, parseHeight(format), parseBitrate(format)];
	}

	function audioScore(format: InvidiousFormat): [number, number] {
		const type = String(format.type || '').toLowerCase();
		const m4a = type.includes('audio/mp4') || type.includes('mp4a') ? 1 : 0;
		return [m4a, parseBitrate(format)];
	}

	videoPool.sort((a, b) => {
		const sa = videoScore(a);
		const sb = videoScore(b);
		return sb[0] - sa[0] || sb[1] - sa[1] || sb[2] - sa[2];
	});
	audioCandidates.sort((a, b) => {
		const sa = audioScore(a);
		const sb = audioScore(b);
		return sb[0] - sa[0] || sb[1] - sa[1];
	});
	const video = videoPool[0];
	const audio = audioCandidates[0];
	const length = Number(data.lengthSeconds);
	const durationMs = Number.isFinite(length) && length > 0 ? Math.round(length * 1000) : 0;

	const toMedia = (format: InvidiousFormat, kind: 'video' | 'audio'): DirectMedia => ({
		url: mediaUrl(videoId, format, kind),
		mime_type: mimeType(format, kind === 'video' ? 'video/mp4' : 'audio/mp4')
	});

	return {
		streams: {
			video_id: videoId,
			title: String(data.title || ''),
			duration_ms: durationMs,
			video: toMedia(video, 'video'),
			audio: toMedia(audio, 'audio')
		},
		height: parseHeight(video)
	};
}

function buildResult(
	videoId: string,
	cached: CachedVideo,
	options: ResolveStreamsOptions
): ResolvedStreamsResult {
	const { streams, height } = parseInvidiousVideo(videoId, cached.data, options);
	return {
		streams,
		provider: 'invidious',
		instance: cached.instance,
		height,
		muxed: false
	};
}

export async function resolveInvidiousStreams(
	videoId: string,
	options: ResolveStreamsOptions = {}
): Promise<ResolvedStreamsResult> {
	const now = Date.now();
	if (options.force) {
		streamCache.delete(videoId);
	} else {
		const cached = streamCache.get(videoId);
		if (cached && cached.expiresAt <= now) streamCache.delete(videoId);
	}

	const instances = await discoverInstances();
	const healthy = instances.filter((instance) => (instanceCooldowns.get(instance) ?? 0) <= Date.now());
	const candidates = healthy.length > 0 ? healthy : instances;
	const cachedEntry = streamCache.get(videoId);
	if (cachedEntry && cachedEntry.expiresAt > Date.now()) {
		const cachedResult = buildResult(videoId, cachedEntry, options);
		const probed = await probeStreams(cachedResult.streams, cachedResult.muxed);
		if (probed) {
			return {
				...cachedResult,
				streams: {
					...cachedResult.streams,
					video: { ...cachedResult.streams.video, url: probed.video },
					audio: { ...cachedResult.streams.audio, url: probed.audio }
				}
			};
		}
		streamCache.delete(videoId);
	}

	const attempts = candidates.map(async (instance) => {
		try {
			const response = await fetchWithTimeout(
				`${instance}/api/v1/videos/${encodeURIComponent(videoId)}?local=true`,
				{ headers: { Accept: 'application/json' }, cache: 'no-store' },
				FETCH_TIMEOUT_MS
			);
			if (!response.ok) throw new Error(`HTTP ${response.status}`);
			const data = (await response.json()) as InvidiousVideo;
			const cached: CachedVideo = {
				expiresAt: Date.now() + RESOLVE_TTL_MS,
				data,
				instance
			};
			const result = buildResult(videoId, cached, options);
			const probed = await probeStreams(result.streams, result.muxed);
			if (!probed) {
				throw new Error('Public media URL unavailable');
			}
			streamCache.set(videoId, cached);
			instanceCooldowns.delete(instance);
			return {
				...result,
				streams: {
					...result.streams,
					video: { ...result.streams.video, url: probed.video },
					audio: { ...result.streams.audio, url: probed.audio }
				}
			};
		} catch (err) {
			instanceCooldowns.set(instance, Date.now() + INSTANCE_COOLDOWN_MS);
			throw err;
		}
	});

	try {
		return await Promise.any(attempts);
	} catch {
		throw new Error('Public Invidious resolver unavailable');
	}
}
