import type { DirectStreamsResponse } from './types';

export type DirectPlaybackState = 'LOADING' | 'PLAYING' | 'PAUSED';

const BUFFER_PAUSE_DELAY_MS = 800;
const STALL_FALLBACK_MS = 30000;

const RATE_DRIFT_ENTER_SECONDS = 0.12;
const RATE_DRIFT_EXIT_SECONDS = 0.04;
const RATE_CORRECTION_GAIN = 0.35;
const MAX_RATE_ADJUSTMENT = 0.12;
const LARGE_DRIFT_SECONDS = 1.5;
const LARGE_DRIFT_SEEK_COOLDOWN_MS = 3000;
const END_AUDIO_TOLERANCE_SECONDS = 0.75;
const STARTUP_BUFFER_GRACE_MS = 3000;

export interface DirectPlayerCallbacks {
	onState: (state: DirectPlaybackState) => void;
	onEnded: (videoId: string) => void;
	onError: (videoId: string, message: string) => void;
	onPreloadError?: (videoId: string, message: string) => void;
}

/**
 * Plays a video-only stream in a muted <video> and the matching audio stream
 * in an <audio> element, keeping both clocks aligned. Used for ad-free direct
 * playback when the local resolver succeeds; the TV page falls back to the
 * YouTube IFrame player on any failure.
 */
export class DirectPlayer {
	private readonly container: HTMLElement;
	private readonly video: HTMLVideoElement;
	private readonly audio: HTMLAudioElement;
	private readonly callbacks: DirectPlayerCallbacks;
	private videoId: string | null = null;
	private loadToken = 0;
	private paused = true;
	private preloading = false;
	private ended = false;
	private started = false;
	private starting = false;
	private videoMetadata = false;
	private audioMetadata = false;
	private startPosition = 0;
	private audioBlocked = false;
	private errorFired = false;
	private muxed = false;
	private muted = false;
	private syncTimer: number | null = null;
	private videoWaiting = false;
	private videoSeeking = false;
	private audioWaiting = false;
	private audioSeeking = false;
	private bufferingPaused = false;
	private resumingFromBuffer = false;
	private stallSince: number | null = null;
	private lastVideoSeekAt = 0;
	private videoRateCorrecting = false;
	private playStartedAt = 0;

	constructor(container: HTMLElement, callbacks: DirectPlayerCallbacks) {
		this.container = container;
		this.callbacks = callbacks;
		const video = document.createElement('video');
		video.className = 'direct-video';
		video.muted = true;
		video.defaultMuted = true;
		video.playsInline = true;
		video.preload = 'auto';
		video.setAttribute('muted', '');
		video.setAttribute('playsinline', '');
		const audio = document.createElement('audio');
		audio.className = 'direct-audio';
		// Only fetch metadata up front; preload="auto" eagerly downloads the
		// whole audio track and starves the video stream on slow connections.
		audio.preload = 'metadata';
		audio.setAttribute('preload', 'metadata');
		this.video = video;
		this.audio = audio;
		this.container.appendChild(video);
		this.container.appendChild(audio);

		video.addEventListener('loadedmetadata', () => {
			if (!this.videoId) return;
			this.videoMetadata = true;
			this.maybeStart();
		});
		video.addEventListener('ended', () => {
			if (!this.videoId || this.ended) return;
			if (this.muxed || this.audioBlocked) {
				this.handleEnded();
				return;
			}
			if (this.isAudioAtEnd()) this.handleEnded();
		});
		audio.addEventListener('loadedmetadata', () => {
			if (!this.videoId || this.muxed) return;
			this.audioMetadata = true;
			this.maybeStart();
		});
		video.addEventListener('error', () => {
			if (!this.videoId || this.errorFired) return;
			this.handleError('video', this.mediaErrorMessage(this.video, 'Video stream could not load'));
		});
		video.addEventListener('timeupdate', () => {
			if (!this.videoId || this.muxed) return;
			if (this.video.readyState >= 3 || this.hasBufferedAhead(this.video)) {
				this.videoWaiting = false;
			}
		});
		video.addEventListener('progress', () => {
			if (!this.videoId || this.muxed) return;
			if (this.hasBufferedAhead(this.video)) this.videoWaiting = false;
		});
		video.addEventListener('waiting', () => {
			if (!this.videoId || this.muxed) return;
			this.videoWaiting = true;
		});
		video.addEventListener('stalled', () => {
			if (!this.videoId || this.muxed) return;
			if (this.video.readyState < 2) this.videoWaiting = true;
		});
		video.addEventListener('playing', () => {
			if (!this.videoId || this.muxed) return;
			this.videoWaiting = false;
			if (!this.paused && !this.ended) this.syncTick();
		});
		video.addEventListener('canplay', () => {
			if (!this.videoId || this.muxed) return;
			if (this.video.readyState >= 3) this.videoWaiting = false;
			if (!this.paused && !this.ended) this.syncTick();
		});
		video.addEventListener('seeking', () => {
			this.videoSeeking = true;
		});
		video.addEventListener('seeked', () => {
			this.videoSeeking = false;
		});
		audio.addEventListener('seeking', () => {
			this.audioSeeking = true;
		});
		audio.addEventListener('seeked', () => {
			this.audioSeeking = false;
		});
		audio.addEventListener('waiting', () => {
			if (!this.videoId || this.muxed) return;
			this.audioWaiting = true;
		});
		audio.addEventListener('stalled', () => {
			if (!this.videoId || this.muxed) return;
			if (this.audio.readyState < 2) this.audioWaiting = true;
		});
		audio.addEventListener('timeupdate', () => {
			if (!this.videoId || this.muxed) return;
			if (this.audio.readyState >= 3 || this.hasBufferedAhead(this.audio)) {
				this.audioWaiting = false;
			}
		});
		audio.addEventListener('progress', () => {
			if (!this.videoId || this.muxed) return;
			if (this.hasBufferedAhead(this.audio)) this.audioWaiting = false;
		});
		audio.addEventListener('playing', () => {
			if (!this.videoId || this.muxed) return;
			this.audioWaiting = false;
			if (!this.paused && !this.ended) this.syncTick();
		});
		audio.addEventListener('canplay', () => {
			if (!this.videoId || this.muxed) return;
			if (this.audio.readyState >= 3) this.audioWaiting = false;
			if (!this.paused && !this.ended) this.syncTick();
		});
		audio.addEventListener('error', () => {
			if (!this.videoId || this.errorFired || this.muxed) return;
			this.handleError('audio', this.mediaErrorMessage(this.audio, 'Audio stream could not load'));
		});
		audio.addEventListener('ended', () => {
			if (!this.videoId || this.ended || this.muxed) return;
			this.handleEnded();
		});
	}

	hasVideo(videoId: string): boolean {
		return this.videoId === videoId;
	}

	isPreloading(): boolean {
		return this.preloading;
	}

	hasPreloadedVideo(videoId: string): boolean {
		return this.videoId === videoId && this.preloading && !this.errorFired;
	}

	/**
	 * Silently load media while a countdown overlay is visible. The elements stay
	 * paused and muted, callbacks are suppressed, and the browser can pre-buffer
	 * initial video data until activatePreloaded() hands off to playback.
	 */
	preload(videoId: string, streams: DirectStreamsResponse): void {
		this.loadMedia(videoId, streams, 0, true, true);
	}

	load(
		videoId: string,
		streams: DirectStreamsResponse,
		startSeconds: number,
		paused: boolean
	): void {
		this.loadMedia(videoId, streams, startSeconds, paused, false);
	}

	private loadMedia(
		videoId: string,
		streams: DirectStreamsResponse,
		startSeconds: number,
		paused: boolean,
		preload: boolean
	): void {
		this.loadToken += 1;
		this.stopSync();
		this.resetSyncState();
		this.preloading = preload;
		this.videoId = videoId;
		this.paused = preload ? true : paused;
		this.ended = false;
		this.started = false;
		this.starting = false;
		this.errorFired = false;
		this.audioBlocked = false;
		this.muxed = Boolean(streams.muxed || streams.video.url === streams.audio.url);
		this.videoMetadata = false;
		this.audioMetadata = false;
		this.startPosition = Math.max(0, Number.isFinite(startSeconds) ? startSeconds : 0);

		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		if (this.muxed) {
			this.video.muted = this.muted;
			this.video.defaultMuted = this.muted;
			if (this.muted) this.video.setAttribute('muted', '');
			else this.video.removeAttribute('muted');
			this.video.src = streams.video.url;
			this.audio.removeAttribute('src');
			this.video.load();
			this.audio.load();
		} else {
			this.video.muted = true;
			this.video.defaultMuted = true;
			this.video.setAttribute('muted', '');
			this.video.src = streams.video.url;
			this.audio.src = streams.audio.url;
			this.video.load();
			this.audio.load();
		}
		this.applyMuteState();
		if (!preload) this.callbacks.onState('LOADING');
	}

	/**
	 * Exit silent preload mode and start (or expose as paused) the already-loaded
	 * media. Returns false when no valid matching preload is present.
	 */
	activatePreloaded(videoId: string, positionSeconds = 0, paused = false): boolean {
		if (!this.hasPreloadedVideo(videoId)) return false;
		this.preloading = false;
		this.paused = paused;
		this.ended = false;
		this.errorFired = false;
		this.audioBlocked = false;
		this.startPosition = Math.max(0, Number.isFinite(positionSeconds) ? positionSeconds : 0);
		this.applyMuteState();
		this.maybeStart();
		return true;
	}

	async resume(positionSeconds = 0): Promise<void> {
		if (!this.videoId) return;
		if (this.preloading) {
			const preloadedId = this.videoId;
			this.activatePreloaded(preloadedId, positionSeconds, false);
			return;
		}
		this.paused = false;
		this.ended = false;
		const current = this.muxed ? this.video.currentTime : this.audio.currentTime;
		if (positionSeconds > 1 && Math.abs(current - positionSeconds) > 2) {
			try {
				this.video.currentTime = positionSeconds;
				if (!this.muxed) this.audio.currentTime = positionSeconds;
			} catch {
				// ignore
			}
		}
		await this.playBoth(this.loadToken);
	}

	pause(): void {
		this.paused = true;
		if (this.preloading) return;
		this.stopSync();
		this.resetSyncState();
		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		this.callbacks.onState('PAUSED');
	}

	setMuted(muted: boolean): void {
		this.muted = muted;
		this.applyMuteState();
	}

	toggleMuted(): boolean {
		this.setMuted(!this.muted);
		return this.muted;
	}

	isMuted(): boolean {
		return this.muted;
	}

	private applyMuteState(): void {
		if (this.preloading) {
			this.video.muted = true;
			this.video.defaultMuted = true;
			this.video.setAttribute('muted', '');
			this.audio.muted = true;
			this.audio.defaultMuted = true;
			this.audio.setAttribute('muted', '');
			return;
		}
		if (this.muxed) {
			this.video.muted = this.muted;
			this.video.defaultMuted = this.muted;
			if (this.muted) this.video.setAttribute('muted', '');
			else this.video.removeAttribute('muted');
			return;
		}
		this.video.muted = true;
		this.video.defaultMuted = true;
		this.video.setAttribute('muted', '');
		this.audio.muted = this.muted;
	}

	unlock(): void {
		if (!this.videoId || this.paused) return;
		if (this.muxed) {
			this.video.muted = this.muted;
			this.video.defaultMuted = this.muted;
			if (this.muted) this.video.setAttribute('muted', '');
			else this.video.removeAttribute('muted');
			this.video
				.play()
				.then(() => {
					if (!this.videoId) return;
					this.audioBlocked = false;
				})
				.catch(() => {
					// Still blocked; user can click again.
				});
			return;
		}
		const target = this.getPositionSeconds();
		if (this.audioBlocked || this.audio.paused) {
			try {
				this.audio.currentTime = target;
			} catch {
				// ignore
			}
			this.audio
				.play()
				.then(() => {
					if (!this.videoId) return;
					this.audioBlocked = false;
					this.startSync(this.loadToken);
				})
				.catch(() => {
					// Still blocked; user can click again.
				});
		}
		if (this.video.paused) {
			this.video.play().catch(() => {
				// ignore
			});
		}
	}

	stop(): void {
		this.loadToken += 1;
		this.videoId = null;
		this.paused = true;
		this.preloading = false;
		this.ended = false;
		this.started = false;
		this.starting = false;
		this.audioBlocked = false;
		this.stopSync();
		this.resetSyncState();
		try {
			this.video.pause();
			this.audio.pause();
			this.video.removeAttribute('src');
			this.audio.removeAttribute('src');
			this.video.load();
			this.audio.load();
		} catch {
			// ignore
		}
	}

	destroy(): void {
		this.stop();
		this.container.replaceChildren();
	}

	hasStartedPlayback(): boolean {
		return this.started && !this.ended && !this.errorFired && Boolean(this.videoId);
	}

	getState(): DirectPlaybackState {
		if (this.preloading || this.ended || this.paused) return 'PAUSED';
		if (!this.started || this.bufferingPaused) return 'LOADING';
		return 'PLAYING';
	}

	getPositionSeconds(): number {
		if (!this.videoId) return 0;
		const useVideoTime =
			this.muxed ||
			this.audioBlocked ||
			this.bufferingPaused ||
			this.audio.readyState <= 0;
		const value = useVideoTime ? this.video.currentTime : this.audio.currentTime;
		return Number.isFinite(value) && value > 0 ? value : 0;
	}

	getPositionMs(): number {
		return Math.round(this.getPositionSeconds() * 1000);
	}

	getBufferAheadSeconds(): number {
		if (!this.videoId) return 0;
		const element = this.video;
		try {
			const position = element.currentTime;
			for (let index = 0; index < element.buffered.length; index += 1) {
				const start = element.buffered.start(index);
				const end = element.buffered.end(index);
				if (position >= start - 0.25 && position <= end + 0.05) {
					return Math.max(0, end - position);
				}
			}
		} catch {
			// ignore
		}
		return 0;
	}

	getDurationMs(): number {
		const candidates = [this.video.duration, this.audio.duration].filter(
			(value) => Number.isFinite(value) && value > 0
		);
		if (candidates.length === 0) return 0;
		return Math.round(Math.max(...candidates) * 1000);
	}

	private maybeStart(): void {
		if (!this.videoId || this.preloading) return;
		const ready = this.muxed
			? this.videoMetadata
			: this.videoMetadata && this.audioMetadata;
		if (!ready) return;
		if (this.starting || this.started) return;
		void this.startWhenReady();
	}

	private async startWhenReady(): Promise<void> {
		if (!this.videoId || this.starting) return;
		this.starting = true;
		const token = this.loadToken;
		try {
			if (this.startPosition > 0.05) {
				if (this.muxed) {
					await this.seekElement(this.video, this.startPosition);
				} else {
					await Promise.all([
						this.seekElement(this.video, this.startPosition),
						this.seekElement(this.audio, this.startPosition)
					]);
				}
			}
		} catch {
			// ignore seek errors
		}
		if (token !== this.loadToken || !this.videoId) return;
		if (this.paused) {
			this.callbacks.onState('PAUSED');
			return;
		}
		await this.playBoth(token);
	}

	private seekElement(element: HTMLMediaElement, seconds: number): Promise<void> {
		return new Promise((resolve) => {
			let settled = false;
			const finish = () => {
				if (settled) return;
				settled = true;
				element.removeEventListener('seeked', finish);
				clearTimeout(timeout);
				resolve();
			};
			const timeout = window.setTimeout(finish, 1500);
			element.addEventListener('seeked', finish);
			try {
				element.currentTime = seconds;
			} catch {
				finish();
			}
		});
	}

	private async playBoth(token: number): Promise<void> {
		if (token !== this.loadToken || !this.videoId || this.errorFired) return;
		this.started = true;
		this.playStartedAt = Date.now();
		this.bufferingPaused = false;
		this.resumingFromBuffer = false;
		this.videoWaiting = false;
		this.audioWaiting = false;
		this.stallSince = null;
		this.videoRateCorrecting = false;
		try {
			this.video.playbackRate = 1;
		} catch {
			// ignore
		}

		if (this.muxed) {
			try {
				await this.video.play();
				if (token !== this.loadToken) return;
				this.audioBlocked = false;
			} catch (err) {
				if (token !== this.loadToken) return;
				const name = err instanceof DOMException ? err.name : '';
				if (name === 'NotAllowedError' || name === 'AbortError') {
					this.audioBlocked = true;
					this.video.muted = true;
					try {
						await this.video.play();
					} catch {
						// stay paused until user interaction
					}
					if (token !== this.loadToken) return;
				} else {
					this.handleError('video', 'Video playback was rejected by the browser');
					return;
				}
			}
			if (token !== this.loadToken || !this.videoId || this.errorFired) return;
			this.paused = false;
			this.playStartedAt = Date.now();
			this.callbacks.onState('PLAYING');
			return;
		}

		const videoPromise = this.video.play().catch(() => {
			if (token === this.loadToken && !this.errorFired) {
				this.handleError('video', 'Video playback was rejected by the browser');
			}
		});
		try {
			await this.audio.play();
			if (token !== this.loadToken) return;
			this.audioBlocked = false;
		} catch (err) {
			if (token !== this.loadToken) return;
			const name = err instanceof DOMException ? err.name : '';
			if (name === 'NotAllowedError' || name === 'AbortError') {
				this.audioBlocked = true;
			} else {
				this.handleError('audio', 'Audio playback was rejected by the browser');
				return;
			}
		}
		await videoPromise;
		if (token !== this.loadToken || !this.videoId || this.errorFired) return;
		this.paused = false;
		this.playStartedAt = Date.now();
		this.callbacks.onState('PLAYING');
		this.startSync(token);
	}

	private startSync(token: number): void {
		this.stopSync();
		if (this.audioBlocked || this.muxed) return;
		this.syncTimer = window.setInterval(() => {
			if (token !== this.loadToken || !this.videoId) return;
			this.syncTick();
		}, 250);
	}

	private stopSync(): void {
		if (this.syncTimer !== null) {
			clearInterval(this.syncTimer);
			this.syncTimer = null;
		}
	}

	private resetSyncState(): void {
		this.videoWaiting = false;
		this.videoSeeking = false;
		this.audioWaiting = false;
		this.audioSeeking = false;
		this.bufferingPaused = false;
		this.resumingFromBuffer = false;
		this.stallSince = null;
		this.lastVideoSeekAt = 0;
		this.videoRateCorrecting = false;
		this.playStartedAt = 0;
		try {
			this.video.playbackRate = 1;
		} catch {
			// ignore
		}
	}

	private isAudioAtEnd(tolerance = END_AUDIO_TOLERANCE_SECONDS): boolean {
		if (this.audio.ended) return true;
		const duration = this.audio.duration;
		if (!Number.isFinite(duration) || duration <= 0) return false;
		return duration - this.audio.currentTime <= tolerance;
	}

	private hasBufferedAhead(element: HTMLMediaElement, minSeconds = 0.2): boolean {
		try {
			const position = element.currentTime;
			for (let index = 0; index < element.buffered.length; index += 1) {
				const start = element.buffered.start(index);
				const end = element.buffered.end(index);
				if (position >= start - 0.25 && position <= end + 0.05) {
					return end - position >= minSeconds;
				}
			}
		} catch {
			// ignore
		}
		return false;
	}

	private isVideoBuffering(): boolean {
		const video = this.video;
		return (
			this.videoSeeking ||
			video.seeking ||
			video.readyState < 2 ||
			(this.videoWaiting &&
				video.readyState < 3 &&
				!this.hasBufferedAhead(video, 0.15))
		);
	}

	private isAudioBuffering(): boolean {
		const audio = this.audio;
		return (
			this.audioSeeking ||
			audio.seeking ||
			audio.readyState < 2 ||
			(this.audioWaiting &&
				audio.readyState < 3 &&
				!this.hasBufferedAhead(audio, 0.15))
		);
	}

	private syncTick(): void {
		if (!this.videoId || this.paused || this.ended || this.audioBlocked || this.muxed) return;
		const video = this.video;
		const audio = this.audio;
		if (video.ended) {
			if (audio.ended || this.isAudioAtEnd(0.5)) this.handleEnded();
			return;
		}
		if (audio.ended) {
			const duration = video.duration;
			if (video.ended || !Number.isFinite(duration) || duration - video.currentTime <= 0.5) {
				this.handleEnded();
				return;
			}
		}
		const now = Date.now();
		const videoBuffering = this.isVideoBuffering();
		const audioBuffering = this.isAudioBuffering();
		if (videoBuffering || audioBuffering) {
			// Give startup a short grace period so a brief initial buffer
			// hiccup doesn't pause and resume audio at the start.
			if (now - this.playStartedAt < STARTUP_BUFFER_GRACE_MS) return;
			if (this.stallSince === null) this.stallSince = now;
			const stalledMs = now - this.stallSince;
			if (!this.bufferingPaused && stalledMs >= BUFFER_PAUSE_DELAY_MS) {
				try {
					// Hold the stream that still has data, but leave the
					// buffering element playing so it keeps fetching (a paused
					// media element may stop loading and never recover).
					if (videoBuffering && !audioBuffering) {
						if (!audio.paused) audio.pause();
					} else if (audioBuffering && !videoBuffering) {
						if (!video.paused) video.pause();
					}
				} catch {
					// ignore
				}
				this.bufferingPaused = true;
				this.callbacks.onState('LOADING');
			}
			if (this.bufferingPaused && stalledMs >= STALL_FALLBACK_MS) {
				const kind =
					videoBuffering && video.readyState < 2 ? 'video' : 'audio';
				this.handleError(
					kind,
					kind === 'video' ? 'Video stream stalled' : 'Audio stream stalled'
				);
				return;
			}
			return;
		}
		this.stallSince = null;
		if (this.bufferingPaused) {
			if (!this.resumingFromBuffer) {
				this.resumingFromBuffer = true;
				void this.resumeAfterBuffering();
			}
			return;
		}
		if (video.paused && !audio.paused) {
			if (this.videoSeeking || this.audioSeeking) return;
			if (now - this.lastVideoSeekAt < LARGE_DRIFT_SEEK_COOLDOWN_MS) return;
			if (video.readyState < 2) return;
			const drift = audio.currentTime - video.currentTime;
			if (Math.abs(drift) > LARGE_DRIFT_SECONDS) {
				try {
					video.currentTime = audio.currentTime;
					this.lastVideoSeekAt = now;
				} catch {
					// ignore
				}
			}
			video.play().catch(() => {
				// ignore
			});
			return;
		}
		if (!video.paused && !audio.paused) {
			if (this.videoSeeking || this.audioSeeking) return;
			if (audio.readyState < 2 || video.readyState < 2) return;
			const drift = audio.currentTime - video.currentTime;
			const absDrift = Math.abs(drift);
			if (absDrift > LARGE_DRIFT_SECONDS) {
				if (
					now - this.lastVideoSeekAt >= LARGE_DRIFT_SEEK_COOLDOWN_MS &&
					video.readyState >= 3
				) {
					try {
						video.currentTime = audio.currentTime;
						this.lastVideoSeekAt = now;
					} catch {
						// ignore
					}
					this.videoRateCorrecting = false;
					this.setVideoPlaybackRate(1);
				}
				return;
			}
			if (!this.videoRateCorrecting && absDrift <= RATE_DRIFT_ENTER_SECONDS) {
				this.setVideoPlaybackRate(1);
				return;
			}
			if (absDrift <= RATE_DRIFT_EXIT_SECONDS) {
				this.videoRateCorrecting = false;
				this.setVideoPlaybackRate(1);
				return;
			}
			this.videoRateCorrecting = true;
			const adjustment = Math.max(
				-MAX_RATE_ADJUSTMENT,
				Math.min(MAX_RATE_ADJUSTMENT, drift * RATE_CORRECTION_GAIN)
			);
			this.setVideoPlaybackRate(1 + adjustment);
			return;
		}
		if (!video.paused && audio.paused) {
			if (this.audioSeeking) return;
			const drift = video.currentTime - audio.currentTime;
			if (Math.abs(drift) > 0.1) {
				try {
					audio.currentTime = video.currentTime;
				} catch {
					// ignore
				}
			}
			audio.play().catch(() => {
				// ignore
			});
		}
	}

	private setVideoPlaybackRate(rate: number): void {
		const rounded = Math.round(rate * 1000) / 1000;
		if (Math.abs(this.video.playbackRate - rounded) > 0.001) {
			try {
				this.video.playbackRate = rounded;
			} catch {
				// ignore
			}
		}
	}

	private async resumeAfterBuffering(): Promise<void> {
		const token = this.loadToken;
		const video = this.video;
		const audio = this.audio;
		if (!this.videoId || this.paused || this.ended || this.errorFired) {
			this.resumingFromBuffer = false;
			return;
		}
		if (this.isVideoBuffering() || this.isAudioBuffering()) {
			this.resumingFromBuffer = false;
			return;
		}
		try {
			const drift = audio.currentTime - video.currentTime;
			if (Math.abs(drift) > 0.15) {
				audio.currentTime = video.currentTime;
			}
			this.videoRateCorrecting = false;
			this.setVideoPlaybackRate(1);
			await Promise.all([video.play(), audio.play()]);
		} catch {
			if (token !== this.loadToken || !this.videoId || this.errorFired) return;
			this.resumingFromBuffer = false;
			if (!this.paused && !this.ended) {
				this.handleError('video', 'Playback could not resume after buffering');
			}
			return;
		}
		if (token !== this.loadToken || !this.videoId || this.errorFired) return;
		this.bufferingPaused = false;
		this.resumingFromBuffer = false;
		this.stallSince = null;
		this.playStartedAt = Date.now();
		if (!this.paused && !this.ended) {
			this.callbacks.onState('PLAYING');
		}
	}

	private mediaErrorMessage(element: HTMLMediaElement, fallback: string): string {
		const error = element.error;
		if (!error) return fallback;
		if (error.message) return error.message;
		return `${fallback} (code ${error.code})`;
	}

	private handleEnded(): void {
		if (!this.videoId || this.preloading) return;
		const endedVideoId = this.videoId;
		this.ended = true;
		this.paused = true;
		this.stopSync();
		this.resetSyncState();
		this.callbacks.onEnded(endedVideoId);
	}

	private handleError(kind: 'video' | 'audio', message: string): void {
		if (!this.videoId || this.errorFired) return;
		this.errorFired = true;
		this.paused = true;
		this.stopSync();
		this.resetSyncState();
		const failedVideoId = this.videoId;
		const fullMessage =
			kind === 'video' ? `Video stream: ${message}` : `Audio stream: ${message}`;
		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		if (this.preloading) {
			this.preloading = false;
			this.callbacks.onPreloadError?.(failedVideoId, fullMessage);
			return;
		}
		this.callbacks.onError(failedVideoId, fullMessage);
	}
}
