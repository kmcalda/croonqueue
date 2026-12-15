import type { DirectStreamsResponse } from './types';

export type DirectPlaybackState = 'LOADING' | 'PLAYING' | 'PAUSED';

export interface DirectPlayerCallbacks {
	onState: (state: DirectPlaybackState) => void;
	onEnded: (videoId: string) => void;
	onError: (videoId: string, message: string) => void;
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
	private ended = false;
	private started = false;
	private starting = false;
	private videoMetadata = false;
	private audioMetadata = false;
	private startPosition = 0;
	private audioBlocked = false;
	private errorFired = false;
	private syncTimer: number | null = null;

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
		audio.preload = 'auto';
		audio.setAttribute('preload', 'auto');
		this.video = video;
		this.audio = audio;
		this.container.appendChild(video);
		this.container.appendChild(audio);

		video.addEventListener('loadedmetadata', () => {
			if (!this.videoId) return;
			this.videoMetadata = true;
			this.maybeStart();
		});
		audio.addEventListener('loadedmetadata', () => {
			if (!this.videoId) return;
			this.audioMetadata = true;
			this.maybeStart();
		});
		video.addEventListener('error', () => {
			if (!this.videoId || this.errorFired) return;
			this.handleError('video', this.video.error?.message || 'Video stream could not load');
		});
		audio.addEventListener('error', () => {
			if (!this.videoId || this.errorFired) return;
			this.handleError('audio', this.audio.error?.message || 'Audio stream could not load');
		});
		audio.addEventListener('ended', () => {
			if (!this.videoId || this.ended) return;
			this.handleEnded();
		});
		video.addEventListener('ended', () => {
			if (!this.videoId || this.ended) return;
			if (this.audioBlocked) this.handleEnded();
		});
	}

	hasVideo(videoId: string): boolean {
		return this.videoId === videoId;
	}

	load(
		videoId: string,
		streams: DirectStreamsResponse,
		startSeconds: number,
		paused: boolean
	): void {
		this.loadToken += 1;
		this.stopSync();
		this.videoId = videoId;
		this.paused = paused;
		this.ended = false;
		this.started = false;
		this.starting = false;
		this.errorFired = false;
		this.audioBlocked = false;
		this.videoMetadata = false;
		this.audioMetadata = false;
		this.startPosition = Math.max(0, Number.isFinite(startSeconds) ? startSeconds : 0);

		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		this.video.src = streams.video.url;
		this.audio.src = streams.audio.url;
		this.video.load();
		this.audio.load();
		this.callbacks.onState('LOADING');
	}

	async resume(positionSeconds = 0): Promise<void> {
		if (!this.videoId) return;
		this.paused = false;
		this.ended = false;
		if (positionSeconds > 1 && Math.abs(this.audio.currentTime - positionSeconds) > 2) {
			try {
				this.video.currentTime = positionSeconds;
				this.audio.currentTime = positionSeconds;
			} catch {
				// ignore
			}
		}
		await this.playBoth(this.loadToken);
	}

	pause(): void {
		this.paused = true;
		this.stopSync();
		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		this.callbacks.onState('PAUSED');
	}

	unlock(): void {
		if (!this.videoId || this.paused) return;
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
		this.ended = false;
		this.started = false;
		this.starting = false;
		this.audioBlocked = false;
		this.stopSync();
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

	getState(): DirectPlaybackState {
		if (this.ended || this.paused) return 'PAUSED';
		if (!this.started || this.video.readyState < 2) return 'LOADING';
		return 'PLAYING';
	}

	getPositionSeconds(): number {
		if (!this.videoId) return 0;
		const value =
			!this.audioBlocked && this.audio.readyState > 0
				? this.audio.currentTime
				: this.video.currentTime;
		return Number.isFinite(value) && value > 0 ? value : 0;
	}

	getPositionMs(): number {
		return Math.round(this.getPositionSeconds() * 1000);
	}

	getDurationMs(): number {
		const candidates = [this.video.duration, this.audio.duration].filter(
			(value) => Number.isFinite(value) && value > 0
		);
		if (candidates.length === 0) return 0;
		return Math.round(Math.max(...candidates) * 1000);
	}

	private maybeStart(): void {
		if (!this.videoMetadata || !this.audioMetadata) return;
		if (this.starting || this.started) return;
		void this.startWhenReady();
	}

	private async startWhenReady(): Promise<void> {
		if (!this.videoId || this.starting) return;
		this.starting = true;
		const token = this.loadToken;
		try {
			if (this.startPosition > 0.05) {
				await Promise.all([
					this.seekElement(this.video, this.startPosition),
					this.seekElement(this.audio, this.startPosition)
				]);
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
		this.callbacks.onState('PLAYING');
		this.startSync(token);
	}

	private startSync(token: number): void {
		this.stopSync();
		if (this.audioBlocked) return;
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

	private syncTick(): void {
		if (!this.videoId || this.paused || this.ended || this.audioBlocked) return;
		const video = this.video;
		const audio = this.audio;
		if (video.paused && !audio.paused) {
			const drift = audio.currentTime - video.currentTime;
			if (Math.abs(drift) > 0.5) {
				try {
					video.currentTime = audio.currentTime;
				} catch {
					// ignore
				}
			}
			video.play().catch(() => {
				// ignore
			});
		} else if (!video.paused && !audio.paused) {
			const drift = video.currentTime - audio.currentTime;
			if (Math.abs(drift) > 0.5) {
				try {
					video.currentTime = audio.currentTime;
				} catch {
					// ignore
				}
			}
		} else if (!video.paused && audio.paused) {
			const drift = video.currentTime - audio.currentTime;
			if (Math.abs(drift) > 0.5) {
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

	private handleEnded(): void {
		if (!this.videoId) return;
		const endedVideoId = this.videoId;
		this.ended = true;
		this.paused = true;
		this.stopSync();
		this.callbacks.onEnded(endedVideoId);
	}

	private handleError(kind: 'video' | 'audio', message: string): void {
		if (!this.videoId || this.errorFired) return;
		this.errorFired = true;
		this.paused = true;
		this.stopSync();
		const failedVideoId = this.videoId;
		try {
			this.video.pause();
			this.audio.pause();
		} catch {
			// ignore
		}
		this.callbacks.onError(
			failedVideoId,
			kind === 'video' ? `Video stream: ${message}` : `Audio stream: ${message}`
		);
	}
}
