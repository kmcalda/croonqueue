import { resolveInvidiousStreams } from './invidious';
import { resolvePipedStreams } from './piped';
import type { ResolvedStreamsResult, ResolveStreamsOptions } from './types';

export type { ResolvedStreamsResult, ResolveStreamsOptions };

const QUALITY_GRACE_MS = 1200;
const DEFAULT_MAX_HEIGHT = 720;

/**
 * Tries the public browser resolvers in parallel and returns the best
 * playable result. Adaptive streams rank above muxed streams, and higher
 * resolution ranks above lower resolution. After a lower-quality result
 * arrives, waits briefly for the other provider before settling so a fast
 * 360p muxed response does not beat a 720p adaptive one.
 */
export async function resolvePublicStreams(
	videoId: string,
	options: ResolveStreamsOptions = {}
): Promise<ResolvedStreamsResult> {
	const maxHeight = options.maxHeight ?? DEFAULT_MAX_HEIGHT;
	const attempts = [
		resolveInvidiousStreams(videoId, options),
		resolvePipedStreams(videoId, options)
	];

	return new Promise<ResolvedStreamsResult>((resolve, reject) => {
		let settled = false;
		let pending = attempts.length;
		let best: ResolvedStreamsResult | null = null;
		let graceTimer: ReturnType<typeof setTimeout> | null = null;

		const finish = () => {
			if (settled) return;
			settled = true;
			if (graceTimer !== null) clearTimeout(graceTimer);
			if (best) resolve(best);
			else reject(new Error('Public resolvers unavailable'));
		};

		const onSuccess = (result: ResolvedStreamsResult) => {
			if (settled) return;
			pending -= 1;
			if (!best || streamQuality(result) > streamQuality(best)) best = result;
			const topQuality = !best.muxed && best.height >= maxHeight;
			if (topQuality || pending === 0) {
				finish();
				return;
			}
			if (graceTimer === null) graceTimer = setTimeout(finish, QUALITY_GRACE_MS);
		};

		const onFailure = () => {
			if (settled) return;
			pending -= 1;
			if (pending === 0) finish();
		};

		for (const attempt of attempts) {
			attempt.then(onSuccess).catch(onFailure);
		}
	});
}

function streamQuality(result: ResolvedStreamsResult): number {
	return (result.muxed ? 0 : 1_000_000) + (result.height || 0);
}
