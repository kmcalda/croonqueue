// Coordinates pausing the app-wide ambient background animation when a route
// needs the GPU/CPU for playback (for example the TV YouTube iframe player).

type AmbientPauseListener = (paused: boolean) => void;

const pauseTokens = new Set<string>();
const listeners = new Set<AmbientPauseListener>();

export function setAmbientPaused(token: string, paused: boolean): void {
	const wasPaused = pauseTokens.size > 0;
	if (paused) pauseTokens.add(token);
	else pauseTokens.delete(token);
	const nowPaused = pauseTokens.size > 0;
	if (wasPaused === nowPaused) return;
	for (const listener of Array.from(listeners)) listener(nowPaused);
}

export function onAmbientPaused(listener: AmbientPauseListener): () => void {
	listeners.add(listener);
	listener(pauseTokens.size > 0);
	return () => {
		listeners.delete(listener);
	};
}
