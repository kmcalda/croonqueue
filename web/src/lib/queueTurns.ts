import type { QueueItem, RotationTurn } from '#lib/types';

export interface QueueTurnEntry {
	item: QueueItem;
	index: number;
}

export interface QueueTurnGroup {
	singer: string;
	count: number;
	items: QueueTurnEntry[];
	turnNumber: number;
	hasHeader: boolean;
}

export interface VisibleQueueTurns {
	turns: QueueTurnGroup[];
	shownCount: number;
	hiddenCount: number;
}

export const COLLAPSED_QUEUE_TURNS = 3;
export const COLLAPSED_QUEUE_ITEMS = 8;

/**
 * Groups queue items by rotation turn (or a single headerless group when turn
 * metadata is unavailable), preserving queue indices for numbering.
 */
export function buildQueueTurns(
	queue: QueueItem[],
	rotationTurns?: RotationTurn[] | null
): QueueTurnGroup[] {
	if (!queue.length) return [];
	const hasRotation = Boolean(rotationTurns?.length);
	const turns = hasRotation && rotationTurns?.length
		? rotationTurns
		: [{ singer: '', count: queue.length, song_ids: queue.map((item) => item.id) }];
	const indexById = new Map(queue.map((item, index) => [item.id, index]));
	const result: QueueTurnGroup[] = [];
	for (const turn of turns) {
		const items: QueueTurnEntry[] = [];
		for (const songId of turn.song_ids) {
			const index = indexById.get(songId);
			if (index !== undefined) items.push({ item: queue[index], index });
		}
		if (items.length) {
			result.push({
				singer: turn.singer,
				count: turn.count,
				items,
				turnNumber: result.length + 1,
				hasHeader: hasRotation
			});
		}
	}
	return result;
}

export function buildVisibleQueueTurns(
	queue: QueueItem[],
	rotationTurns: RotationTurn[] | null | undefined,
	maxItems: number,
	maxTurns = Number.POSITIVE_INFINITY
): VisibleQueueTurns {
	const allTurns = buildQueueTurns(queue, rotationTurns);
	if (maxItems <= 0) {
		return { turns: [], shownCount: 0, hiddenCount: queue.length };
	}
	let remaining = maxItems;
	let shownCount = 0;
	const turns: QueueTurnGroup[] = [];
	for (const turn of allTurns.slice(0, maxTurns)) {
		if (remaining <= 0) break;
		const items = turn.items.slice(0, remaining);
		if (!items.length) continue;
		turns.push({ ...turn, items });
		shownCount += items.length;
		remaining -= items.length;
	}
	return {
		turns,
		shownCount,
		hiddenCount: Math.max(0, queue.length - shownCount)
	};
}
