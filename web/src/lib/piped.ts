import type {
	DirectMedia,
	DirectStreamsResponse,
	ResolveStreamsOptions,
	ResolvedStreamsResult
} from './types';

const PIPED_INSTANCES = [
	'https://api.piped.private.coffee',
	'https://pipedapi.ducks.party'
];
const RESOLVE_TTL_MS = 5 * 60 * 1000;
const INSTANCE_COOLDOWN_MS = 30 * 1000;
const FETCH_TIMEOUT_MS = 5000;
const DEFAULT_MAX_HEIGHT = 1080;

interface CachedVideo {
	expiresAt: number;
	data: PipedVideo;
	instance: string;
}

interface PipedStream {
	url?: string;
	proxyUrl?: string;
	mimeType?: string;
	format?: string;
	quality?: string | number | null;
	bitrate?: string | number | null;
	videoOnly?: boolean;
	codec?: string | null;
	itag?: string | number | null;
	height?: number | string | null;
}

interface PipedVideo {
	title?: string;
	duration?: number | string;
	videoStreams?: PipedStream[];
	audioStreams?: PipedStream[];
	error?: string;
	message?: string;
}

const streamCache = new Map<string, CachedVideo>();
const instanceCooldowns = new Map<string, number>();

async function fetchWithTimeout(
	input: RequestInfo | URL,
	init: RequestInit,
	timeoutMs: number
): Promise<Response> {
	return fetch(input, { ...init, signal: AbortSignal.timeout(timeoutMs) });
}

function isHttpUrl(value: unknown): value is string {
	return typeof value === 'string' && (value.startsWith('https://') || value.startsWith('http://'));
}

function streamUrl(stream: PipedStream): string | null {
	if (isHttpUrl(stream.url)) return stream.url;
	if (isHttpUrl(stream.proxyUrl)) return stream.proxyUrl;
	return null;
}

function parseHeight(stream: PipedStream): number {
	const height = Number(stream.height);
	if (Number.isFinite(height) && height > 0) return height;
	const label = String(stream.quality || '');
	const match = label.match(/(\d+)/);
	return match ? Number(match[1]) : 0;
}

function parseBitrate(stream: PipedStream): number {
	const value = Number(stream.bitrate);
	return Number.isFinite(value) ? value : 0;
}

function isMp4Video(stream: PipedStream, url: string): boolean {
	const mime = String(stream.mimeType || '').toLowerCase();
	const format = String(stream.format || '').toLowerCase();
	const quality = String(stream.quality || '').toLowerCase();
	if (!mime.startsWith('video/mp4') && format !== 'mp4' && format !== 'mpeg_4') return false;
	if (format.includes('hls') || mime.includes('mpegurl') || quality.includes('hls')) return false;
	if (quality.includes('lbry') || url.includes('odycdn.com')) return false;
	return true;
}

function isMp4Audio(stream: PipedStream, url: string): boolean {
	const mime = String(stream.mimeType || '').toLowerCase();
	const format = String(stream.format || '').toLowerCase();
	if (url.includes('odycdn.com')) return false;
	return mime.startsWith('audio/mp4') || mime.includes('mp4a') || format === 'm4a' || format === 'mp4';
}

function mediaUrl(url: string, mimeType: string): DirectMedia {
	return { url, mime_type: mimeType };
}

function pickMuxed(
	videoStreams: PipedStream[],
	maxHeight: number
): { stream: PipedStream; url: string; height: number } | null {
	const candidates: Array<{ stream: PipedStream; url: string; height: number }> = [];
	for (const stream of videoStreams) {
		if (stream.videoOnly === true) continue;
		const url = streamUrl(stream);
		if (!url || !isMp4Video(stream, url)) continue;
		const height = parseHeight(stream);
		if (height > 0 && height > maxHeight) continue;
		candidates.push({ stream, url, height });
	}
	if (candidates.length === 0) return null;
	// Muxed streams on Piped are usually 360p; prefer the highest available.
	candidates.sort((a, b) => b.height - a.height);
	return candidates[0];
}

export function parsePipedVideo(
	videoId: string,
	data: PipedVideo,
	options: Pick<ResolveStreamsOptions, 'maxHeight' | 'allowMuxed'> = {}
): { streams: DirectStreamsResponse; height: number; muxed: boolean } {
	if (data.error) throw new Error(`Piped resolver error: ${data.error}`);
	const maxHeight = options.maxHeight ?? DEFAULT_MAX_HEIGHT;
	const allowMuxed = options.allowMuxed !== false;
	const videoStreams = Array.isArray(data.videoStreams) ? data.videoStreams : [];
	const audioStreams = Array.isArray(data.audioStreams) ? data.audioStreams : [];

	const adaptiveVideo: Array<{ stream: PipedStream; url: string; height: number; bitrate: number; avc: number }> = [];
	for (const stream of videoStreams) {
		if (stream.videoOnly !== true) continue;
		const url = streamUrl(stream);
		if (!url || !isMp4Video(stream, url)) continue;
		const height = parseHeight(stream);
		if (height > 0 && height > maxHeight) continue;
		const codec = String(stream.codec || '').toLowerCase();
		const type = `${stream.mimeType || ''} ${stream.format || ''}`.toLowerCase();
		const avc = codec.includes('avc') || type.includes('avc1') ? 1 : 0;
		adaptiveVideo.push({
			stream,
			url,
			height,
			bitrate: parseBitrate(stream),
			avc
		});
	}

	const adaptiveAudio: Array<{ stream: PipedStream; url: string; bitrate: number }> = [];
	for (const stream of audioStreams) {
		const url = streamUrl(stream);
		if (!url || !isMp4Audio(stream, url)) continue;
		adaptiveAudio.push({ stream, url, bitrate: parseBitrate(stream) });
	}

	const length = Number(data.duration);
	const durationMs = Number.isFinite(length) && length > 0 ? Math.round(length * 1000) : 0;
	const title = String(data.title || '');

	if (adaptiveVideo.length > 0 && adaptiveAudio.length > 0) {
		adaptiveVideo.sort((a, b) => b.avc - a.avc || b.height - a.height || b.bitrate - a.bitrate);
		adaptiveAudio.sort((a, b) => b.bitrate - a.bitrate);
		const video = adaptiveVideo[0];
		const audio = adaptiveAudio[0];
		return {
			streams: {
				video_id: videoId,
				title,
				duration_ms: durationMs,
				video: mediaUrl(video.url, 'video/mp4'),
				audio: mediaUrl(audio.url, 'audio/mp4')
			},
			height: video.height,
			muxed: false
		};
	}

	if (allowMuxed) {
		const muxed = pickMuxed(videoStreams, maxHeight);
		if (muxed) {
			return {
				streams: {
					video_id: videoId,
					title,
					duration_ms: durationMs,
					video: mediaUrl(muxed.url, 'video/mp4'),
					audio: mediaUrl(muxed.url, 'audio/mp4'),
					muxed: true
				},
				height: muxed.height,
				muxed: true
			};
		}
	}

	throw new Error('Piped resolver did not return playable MP4 streams');
}

function buildResult(
	videoId: string,
	cached: CachedVideo,
	options: ResolveStreamsOptions
): ResolvedStreamsResult {
	const { streams, height, muxed } = parsePipedVideo(videoId, cached.data, options);
	return {
		streams,
		provider: 'piped',
		instance: cached.instance,
		height,
		muxed
	};
}

export async function resolvePipedStreams(
	videoId: string,
	options: ResolveStreamsOptions = {}
): Promise<ResolvedStreamsResult> {
	const now = Date.now();
	if (options.force) {
		streamCache.delete(videoId);
	} else {
		const cached = streamCache.get(videoId);
		if (cached && cached.expiresAt > now) return buildResult(videoId, cached, options);
		if (cached) streamCache.delete(videoId);
	}

	const healthy = PIPED_INSTANCES.filter(
		(instance) => (instanceCooldowns.get(instance) ?? 0) <= Date.now()
	);
	const candidates = healthy.length > 0 ? healthy : PIPED_INSTANCES;

	const attempts = candidates.map(async (instance) => {
		try {
			const response = await fetchWithTimeout(
				`${instance}/streams/${encodeURIComponent(videoId)}`,
				{ headers: { Accept: 'application/json' }, cache: 'no-store' },
				FETCH_TIMEOUT_MS
			);
			if (!response.ok) throw new Error(`HTTP ${response.status}`);
			const data = (await response.json()) as PipedVideo;
			const cached: CachedVideo = {
				expiresAt: Date.now() + RESOLVE_TTL_MS,
				data,
				instance
			};
			const result = buildResult(videoId, cached, options);
			streamCache.set(videoId, cached);
			instanceCooldowns.delete(instance);
			return result;
		} catch (error) {
			instanceCooldowns.set(instance, Date.now() + INSTANCE_COOLDOWN_MS);
			throw error;
		}
	});

	try {
		return await Promise.any(attempts);
	} catch {
		throw new Error('Public Piped resolver unavailable');
	}
}
