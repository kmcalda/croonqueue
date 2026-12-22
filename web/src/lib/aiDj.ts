export interface AiDjSpeechOptions {
	language: string;
	style: string;
	gender: string;
}

export interface AiDjSpeechCallbacks {
	onStart: () => void;
	onFinish: () => void;
}

export interface AiDjSpeechControl {
	stop: () => void;
}

export interface SpeechSynthesisSupport {
	english: boolean;
	taglish: boolean;
}

const FEMALE_VOICE_HINTS = [
	'female',
	'woman',
	'samantha',
	'victoria',
	'karen',
	'moira',
	'tessa',
	'fiona',
	'zira',
	'aria',
	'jenny',
	'michelle',
	'sonia',
	'ava',
	'blessica',
	'emma',
	'ana',
	'allison',
	'susan',
	'hazel',
	'serena',
	'google us english',
	'google uk english female'
];

const MALE_VOICE_HINTS = [
	'male',
	'man',
	'david',
	'mark',
	'guy',
	'alex',
	'daniel',
	'george',
	'rishi',
	'thomas',
	'oliver',
	'andrew',
	'angelo',
	'brian',
	'christopher',
	'eric',
	'james',
	'roger',
	'steffan',
	'tony',
	'google uk english male'
];

function speechSynthesisSupported(): boolean {
	return (
		typeof window !== 'undefined' &&
		'speechSynthesis' in window &&
		typeof window.SpeechSynthesisUtterance === 'function'
	);
}

function getSpeechVoices(): SpeechSynthesisVoice[] {
	if (!speechSynthesisSupported()) return [];
	try {
		return window.speechSynthesis.getVoices() ?? [];
	} catch {
		return [];
	}
}

function speechSupportFor(voices: SpeechSynthesisVoice[]): SpeechSynthesisSupport {
	return {
		english: voices.some((voice) => languageRank(voice.lang || '', 'english') !== null),
		taglish: voices.some((voice) => languageRank(voice.lang || '', 'taglish') !== null)
	};
}

export function getSpeechSynthesisSupport(): SpeechSynthesisSupport {
	return speechSupportFor(getSpeechVoices());
}

/**
 * Report browser TTS language support and keep watching until voices load
 * (the Web Speech voice list is asynchronous in Chromium-based browsers).
 */
export function watchSpeechSynthesis(
	onChange: (support: SpeechSynthesisSupport) => void
): () => void {
	if (!speechSynthesisSupported()) {
		onChange({ english: false, taglish: false });
		return () => {};
	}
	const synth = window.speechSynthesis;
	let lastEnglish: boolean | null = null;
	let lastTaglish: boolean | null = null;
	let stopped = false;
	const check = () => {
		if (stopped) return;
		const support = speechSupportFor(getSpeechVoices());
		if (support.english === lastEnglish && support.taglish === lastTaglish) return;
		lastEnglish = support.english;
		lastTaglish = support.taglish;
		onChange(support);
	};
	const listener = () => check();
	let usingEventListener = false;
	let previousHandler: ((this: SpeechSynthesis, ev: Event) => unknown) | null = null;
	try {
		if (typeof synth.addEventListener === 'function') {
			synth.addEventListener('voiceschanged', listener);
			usingEventListener = true;
		} else {
			previousHandler = synth.onvoiceschanged;
			synth.onvoiceschanged = listener;
		}
	} catch {
		// Voice loading still gets checked by the timers below.
	}
	const timers = [100, 400, 1200].map((ms) => setTimeout(check, ms));
	check();
	return () => {
		if (stopped) return;
		stopped = true;
		for (const timer of timers) clearTimeout(timer);
		try {
			if (usingEventListener && typeof synth.removeEventListener === 'function') {
				synth.removeEventListener('voiceschanged', listener);
			} else if (!usingEventListener && synth.onvoiceschanged === listener) {
				synth.onvoiceschanged = previousHandler;
			}
		} catch {
			// ignore
		}
	};
}

function languageOrder(language: string): string[] {
	return language === 'taglish'
		? ['fil-ph', 'fil', 'tl-ph', 'tl', 'en-ph']
		: ['en-us', 'en-gb', 'en-au', 'en-ca', 'en-in', 'en-ph', 'en'];
}

function languageRank(voiceLang: string, language: string): number | null {
	const normalized = voiceLang.toLowerCase().replace('_', '-');
	const order = languageOrder(language);
	for (let index = 0; index < order.length; index += 1) {
		const prefix = order[index];
		if (normalized === prefix || normalized.startsWith(`${prefix}-`)) {
			return index;
		}
	}
	return null;
}

function voiceChoice(voice: SpeechSynthesisVoice, language: string, gender: string): number | null {
	const rank = languageRank(voice.lang || '', language);
	if (rank === null) return null;
	let score = 1000 - rank * 20;
	const name = (voice.name || '').toLowerCase();
	const prefersFemale = gender !== 'male';
	const femaleHint = FEMALE_VOICE_HINTS.some((hint) => name.includes(hint));
	const maleHint = MALE_VOICE_HINTS.some((hint) => name.includes(hint));
	if (prefersFemale && femaleHint && !maleHint) score += 60;
	if (!prefersFemale && maleHint && !femaleHint) score += 60;
	if (voice.default) score += 8;
	if (voice.localService) score += 2;
	return score;
}

function pickVoice(
	voices: SpeechSynthesisVoice[],
	language: string,
	gender: string
): SpeechSynthesisVoice | null {
	let best: SpeechSynthesisVoice | null = null;
	let bestScore = -1;
	for (const voice of voices) {
		const score = voiceChoice(voice, language, gender);
		if (score === null) continue;
		if (score > bestScore) {
			bestScore = score;
			best = voice;
		}
	}
	return best;
}

function defaultLanguageTag(language: string): string {
	return language === 'taglish' ? 'fil-PH' : 'en-US';
}

function styleRate(style: string): number {
	switch (style) {
		case 'hype':
			return 1.16;
		case 'chill':
			return 0.9;
		case 'roast':
			return 1.06;
		default:
			return 0.98;
	}
}

function stylePitch(style: string): number {
	switch (style) {
		case 'hype':
			return 1.16;
		case 'chill':
			return 0.92;
		case 'roast':
			return 0.86;
		default:
			return 0.96;
	}
}

export function resumeSpeechSynthesis(): void {
	if (!speechSynthesisSupported()) return;
	try {
		if (window.speechSynthesis.paused) window.speechSynthesis.resume();
	} catch {
		// ignore
	}
}

export function speakAiDjAnnouncement(
	text: string,
	options: AiDjSpeechOptions,
	callbacks: AiDjSpeechCallbacks
): AiDjSpeechControl | null {
	if (!speechSynthesisSupported()) return null;
	const voices = getSpeechVoices();
	if (voices.length === 0) return null;
	const synth = window.speechSynthesis;
	const utterance = new SpeechSynthesisUtterance(text);
	const voice = pickVoice(voices, options.language, options.gender);
	if (!voice) return null;
	utterance.voice = voice;
	utterance.lang = voice.lang || defaultLanguageTag(options.language);
	utterance.rate = styleRate(options.style);
	utterance.pitch = stylePitch(options.style);
	utterance.volume = 1;
	let started = false;
	let stopped = false;
	utterance.onstart = () => {
		if (stopped || started) return;
		started = true;
		callbacks.onStart();
	};
	const finish = () => {
		if (stopped) return;
		stopped = true;
		callbacks.onFinish();
	};
	utterance.onend = finish;
	utterance.onerror = finish;
	try {
		synth.cancel();
		resumeSpeechSynthesis();
		synth.speak(utterance);
	} catch {
		stopped = true;
		return null;
	}
	return {
		stop: () => {
			if (stopped) return;
			stopped = true;
			try {
				synth.cancel();
			} catch {
				// ignore
			}
		}
	};
}
