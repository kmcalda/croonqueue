import type { SearchMode } from './types';

export interface FavoriteSong {
	video_id: string;
	title: string;
	channel: string;
	thumbnail_url: string;
	duration_seconds: number;
	added_at: number;
	mode?: SearchMode;
}

const STORAGE_KEY = 'croonqueue.favorites';
const MAX_FAVORITES = 100;

function validFavorite(value: unknown): value is FavoriteSong {
	if (!value || typeof value !== 'object') return false;
	const item = value as Record<string, unknown>;
	return (
		typeof item.video_id === 'string' &&
		typeof item.title === 'string' &&
		typeof item.channel === 'string' &&
		typeof item.thumbnail_url === 'string'
	);
}

export function getFavorites(): FavoriteSong[] {
	if (typeof localStorage === 'undefined') return [];
	try {
		const raw = localStorage.getItem(STORAGE_KEY);
		if (!raw) return [];
		const parsed: unknown = JSON.parse(raw);
		if (!Array.isArray(parsed)) return [];
		return parsed.filter(validFavorite).slice(0, MAX_FAVORITES);
	} catch {
		return [];
	}
}

function saveFavorites(favorites: FavoriteSong[]): FavoriteSong[] {
	const trimmed = favorites.slice(0, MAX_FAVORITES);
	if (typeof localStorage !== 'undefined') {
		try {
			localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
		} catch {
			// Storage may be unavailable; keep the in-memory list working.
		}
	}
	return trimmed;
}

export function addFavorite(
	song: Omit<FavoriteSong, 'added_at'>,
	existing = getFavorites()
): FavoriteSong[] {
	const favorite: FavoriteSong = {
		video_id: song.video_id,
		title: song.title,
		channel: song.channel,
		thumbnail_url: song.thumbnail_url,
		duration_seconds: song.duration_seconds,
		added_at: Date.now(),
		mode: song.mode ?? 'karaoke'
	};
	return saveFavorites([favorite, ...existing.filter((item) => item.video_id !== favorite.video_id)]);
}

export function removeFavorite(videoId: string, existing = getFavorites()): FavoriteSong[] {
	return saveFavorites(existing.filter((item) => item.video_id !== videoId));
}

export function clearFavorites(): FavoriteSong[] {
	return saveFavorites([]);
}
