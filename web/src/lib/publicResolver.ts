import { resolveInvidiousStreams } from './invidious';
import { resolvePipedStreams } from './piped';
import type { ResolvedStreamsResult } from './types';

export type { ResolvedStreamsResult };

/**
 * Tries the public browser resolvers in parallel and returns the first
 * playable result. Each provider maintains its own per-instance cooldowns
 * and stream cache; `force` clears the cached result before retrying.
 */
export async function resolvePublicStreams(
	videoId: string,
	options: { force?: boolean } = {}
): Promise<ResolvedStreamsResult> {
	const attempts = [
		resolveInvidiousStreams(videoId, options),
		resolvePipedStreams(videoId, options)
	];
	try {
		return await Promise.any(attempts);
	} catch {
		throw new Error('Public resolvers unavailable');
	}
}
