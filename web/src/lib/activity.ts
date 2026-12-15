import type { ActivityEvent, WsMessage } from './types';

export function parseActivity(message: WsMessage): ActivityEvent | null {
	const raw: unknown = message.activity;
	if (!raw || typeof raw !== 'object') return null;
	const value = raw as Record<string, unknown>;
	const id = typeof value.id === 'string' ? value.id : '';
	const kind =
		value.kind === 'guest_joined' || value.kind === 'song_added' ? value.kind : null;
	const text = typeof value.message === 'string' ? value.message.trim() : '';
	if (!id || !kind || !text) return null;
	return {
		id,
		kind,
		message: text,
		actor: typeof value.actor === 'string' ? value.actor : undefined,
		title: typeof value.title === 'string' ? value.title : undefined
	};
}
