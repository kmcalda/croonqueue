const APPLAUSE_URL = '/audio/score-applause.mp3';
const CHIME_URL = '/audio/score-chime.wav';
const TICK_URL = '/audio/score-tick.wav';
const APPLAUSE_VOLUME = 0.62;
const CHIME_VOLUME = 0.32;
const TICK_VOLUME = 0.45;

let audioContext: AudioContext | null = null;
let applauseBuffer: AudioBuffer | null = null;
let chimeBuffer: AudioBuffer | null = null;
let tickBuffer: AudioBuffer | null = null;
let loadPromise: Promise<void> | null = null;
let activeApplause: AudioBufferSourceNode | null = null;
let activeApplauseGain: GainNode | null = null;
let activeChime: AudioBufferSourceNode | null = null;

function getContext(): AudioContext | null {
	if (typeof window === 'undefined') return null;
	const Ctor =
		window.AudioContext ??
		(window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
	if (!Ctor) return null;
	if (!audioContext) {
		try {
			audioContext = new Ctor();
		} catch {
			return null;
		}
	}
	return audioContext;
}

async function decodeAudio(context: AudioContext, url: string): Promise<AudioBuffer | null> {
	try {
		const response = await fetch(url);
		if (!response.ok) return null;
		const data = await response.arrayBuffer();
		return await context.decodeAudioData(data);
	} catch {
		return null;
	}
}

async function ensureBuffers(): Promise<void> {
	const context = getContext();
	if (!context) return;
	if (applauseBuffer && chimeBuffer && tickBuffer) return;
	if (!loadPromise) {
		loadPromise = Promise.all([
			applauseBuffer ? Promise.resolve(applauseBuffer) : decodeAudio(context, APPLAUSE_URL),
			chimeBuffer ? Promise.resolve(chimeBuffer) : decodeAudio(context, CHIME_URL),
			tickBuffer ? Promise.resolve(tickBuffer) : decodeAudio(context, TICK_URL)
		]).then(([applause, chime, tick]) => {
			applauseBuffer = applause;
			chimeBuffer = chime;
			tickBuffer = tick;
			if (!applauseBuffer && !chimeBuffer && !tickBuffer) loadPromise = null;
		});
	}
	await loadPromise;
}

function stopSource(
	source: AudioBufferSourceNode | null,
	gain: GainNode | null,
	context: AudioContext,
	fadeSeconds: number
) {
	if (!source) return;
	if (gain) {
		try {
			const now = context.currentTime;
			const current = gain.gain.value;
			gain.gain.cancelScheduledValues(now);
			gain.gain.setValueAtTime(current, now);
			gain.gain.linearRampToValueAtTime(0, now + fadeSeconds);
		} catch {
			// fall through to stop
		}
	}
	const delay = Math.max(0, fadeSeconds * 1000 + 30);
	setTimeout(() => {
		try {
			source.stop();
		} catch {
			// already stopped
		}
	}, delay);
}

export function unlockScoreSounds(): void {
	const context = getContext();
	if (!context) return;
	void context.resume().catch(() => {});
	void ensureBuffers();
}

export function preloadScoreSounds(): void {
	void ensureBuffers();
}

export function playCountdownTick(): void {
	const context = getContext();
	if (!context || context.state !== 'running' || !tickBuffer) return;
	try {
		const source = context.createBufferSource();
		source.buffer = tickBuffer;
		const gain = context.createGain();
		gain.gain.value = TICK_VOLUME;
		source.connect(gain).connect(context.destination);
		source.start();
	} catch {
		// ignore playback errors
	}
}

export function stopScoreSounds(): void {
	const context = getContext();
	if (!context) return;
	const applause = activeApplause;
	const applauseGain = activeApplauseGain;
	const chime = activeChime;
	activeApplause = null;
	activeApplauseGain = null;
	activeChime = null;
	stopSource(applause, applauseGain, context, 0.4);
	stopSource(chime, null, context, 0.12);
}

export async function playScoreSounds(volumeScale = 1): Promise<void> {
	const context = getContext();
	if (!context) return;
	try {
		await context.resume();
	} catch {
		return;
	}
	await ensureBuffers();
	if (context.state !== 'running') return;

	stopScoreSounds();
	const startAt = context.currentTime;
	const scale = Math.max(0, Math.min(1, Number.isFinite(volumeScale) ? volumeScale : 1));

	if (applauseBuffer) {
		const source = context.createBufferSource();
		source.buffer = applauseBuffer;
		const gain = context.createGain();
		gain.gain.value = APPLAUSE_VOLUME * scale;
		source.connect(gain).connect(context.destination);
		source.onended = () => {
			if (activeApplause === source) {
				activeApplause = null;
				activeApplauseGain = null;
			}
		};
		source.start(startAt);
		activeApplause = source;
		activeApplauseGain = gain;
	}

	if (chimeBuffer) {
		const source = context.createBufferSource();
		source.buffer = chimeBuffer;
		const gain = context.createGain();
		gain.gain.value = CHIME_VOLUME * scale;
		source.connect(gain).connect(context.destination);
		source.onended = () => {
			if (activeChime === source) activeChime = null;
		};
		source.start(startAt);
		activeChime = source;
	}
}
