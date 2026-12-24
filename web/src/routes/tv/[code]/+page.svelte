<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import { parseActivity } from '#lib/activity';
	import {
		resumeSpeechSynthesis,
		speakAiDjAnnouncement,
		watchSpeechSynthesis,
		type AiDjSpeechControl
	} from '#lib/aiDj';
	import { setAmbientPaused } from '#lib/ambient';
	import ActivityToasts from '#lib/components/ActivityToasts.svelte';
	import ConfettiBurst from '#lib/components/ConfettiBurst.svelte';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import { DirectPlayer, type DirectPlaybackState } from '#lib/directPlayer';
	import { copyText, formatMs } from '#lib/format';
	import { buildVisibleQueueTurns } from '#lib/queueTurns';
	import { resolvePublicStreams } from '#lib/publicResolver';
	import {
		playCountdownTick,
		playScoreSounds,
		preloadScoreSounds,
		stopScoreSounds,
		unlockScoreSounds
	} from '#lib/scoreSounds';
	import { clearRoomSessions, getTvToken } from '#lib/session';
	import type {
		ActivityEvent,
		DirectStreamsResponse,
		ResolvedStreamsResult,
		ResolveStreamsOptions,
		RoomSnapshot,
		WsMessage
	} from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';
	import { loadYouTubeApi, youtubeErrorMessage } from '#lib/youtube';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let room = $state<RoomSnapshot | null>(null);
	let hostPin = $state('');
	let joinUrl = $state('');
	let fatal = $state('');
	let status = $state<SocketStatus>('connecting');
	let soundUnlocked = $state(false);
	let tvMuted = $state(false);
	let pendingMuteValue: boolean | null = null;
	let pendingMuteUntil = 0;
	let muteRequestToken = 0;
	let localNotice = $state('');
	let copiedCode = $state(false);
	let playerReady = $state(false);
	let engine = $state<'iframe' | 'direct' | null>(null);
	let directPlaybackEnabled = $state(true);
	let browserResolverEnabled = $state(true);
	let publicRelayEnabled = $state(true);
	let iframeFirst = $state(false);
	let hudVisible = $state(true);
	let hudTimer: ReturnType<typeof setTimeout> | null = null;
	let hudPointerHeld = false;
	let hudFocusHeld = false;
	let lastHudPlaybackKey = '';
	let tvBusy = $state(false);
	let isFullscreen = $state(false);
	let leavePauseSent = false;
	let displayScore = $state(0);
	let starsRevealed = $state(0);
	let showScoreBadge = $state(false);
	let scoreTimers: ReturnType<typeof setTimeout>[] = [];
	let scoreRaf: number | null = null;
	let lastCountdownSeconds = 0;
	let lastCountdownPhase = '';
	let lastCountdownSong = '';

	let tvToken = $state('');
	let socket: RoomSocket | null = null;
	let player: any = null;
	let playerInitializing = false;
	let pendingIframePlay: {
		videoId: string;
		positionMs: number;
		resume: boolean;
		paused: boolean;
	} | null = null;
	let captionsSuppressedVideoId: string | null = null;
	let directPlayer: DirectPlayer | null = null;
	let currentVideoId: string | null = null;
	let loadedIframeVideoId: string | null = null;
	let pendingPauseAfterLoad = false;
	let errorSentFor: string | null = null;
	let endedSentFor: string | null = null;
	let progressTimer: ReturnType<typeof setInterval> | null = null;
	let currentPhase = 'IDLE';
	let localNoticeTimer: ReturnType<typeof setTimeout> | null = null;
	let playRequestToken = 0;
	let forceIframeFor: string | null = null;
	let directFailureCount = 0;
	let directSessionDisabled = false;
	let activeResolverSource: 'server' | 'invidious' | 'piped' | null = null;
	let activeResolverRelayed = false;
	const RETRY_MAX_HEIGHTS = [720];
	let requestMaxHeight = 1080;
	let preferredMaxHeight = 1080;
	let playbackAttemptVideoId: string | null = null;
	let directRetryStep = 0;
	let iframeRetryUsedFor: string | null = null;
	let relayRetryAttemptedFor: string | null = null;
	let browserRetryUsedFor: string | null = null;
	let browser720RetryUsedFor: string | null = null;
	let iframeTrackerVideoId: string | null = null;
	let iframeTrackedPositionMs = 0;
	let iframeExpectedDurationMs = 0;
	let displayPositionMs = $state(0);
	let displayDurationMs = $state(0);
	let clockAnchorPositionMs = 0;
	let clockAnchorAt = 0;
	let clockDurationMs = 0;
	let clockIsPlaying = false;
	let clockLastSnapshotPositionMs = -1;
	let clockLastPlaybackState = '';
	let clockUnchangedSince: number | null = null;
	let displayClockTimer: ReturnType<typeof setInterval> | null = null;
	const PREFETCH_TTL_MS = 180_000;
	const PREFETCH_DEBOUNCE_MS = 750;
	const HUD_HIDE_DELAY_MS = 6000;
	const AI_DJ_SCORE_VOLUME_SCALE = 0.7;
	const embeddableByVideo = new Map<string, boolean>();
	const pendingEmbeddable = new Set<string>();
	const prefetchedAt = new Map<string, number>();
	const browserPrefetchedAt = new Map<string, number>();
	let trackedNowPlayingId: string | null = null;
	let nextPrefetchTimer: ReturnType<typeof setTimeout> | null = null;
	let nextPrefetchVideoId: string | null = null;
	type ResolvedDirectSource = {
		streams: DirectStreamsResponse;
		source: 'server' | 'invidious' | 'piped';
		relayed: boolean;
	};
	type PendingDirectPlay = {
		token: number;
		videoId: string;
		positionMs: number;
		paused: boolean;
	};
	let preloadToken = 0;
	let preloadTargetVideoId: string | null = null;
	let preloadPhase: 'idle' | 'resolving' | 'ready' | 'failed' = 'idle';
	let preloadResult: ResolvedDirectSource | null = null;
	let preloadFailedVideoId: string | null = null;
	let pendingDirectPlay: PendingDirectPlay | null = null;
	let roomMenuDialog: HTMLDialogElement | null = $state(null);
	let roomMenuError = $state('');
	let endingRoom = $state(false);
	let endConfirmOpen = $state(false);
	let activityToasts = $state<ActivityEvent[]>([]);
	const activityTimers = new Map<string, ReturnType<typeof setTimeout>>();
	let countdownHold = $state(false);
	let countdownExiting = $state(false);
	let countdownExitTimer: ReturnType<typeof setTimeout> | null = null;
	let countdownPlayTimer: ReturnType<typeof setTimeout> | null = null;
	let heldCountdownLabel = $state<'First singer' | 'Next singer'>('First singer');
	let browserTtsAvailable = false;
	let browserTtsTaglish = false;
	let stopSpeechWatch: (() => void) | null = null;
	let djContextKey = '';
	let djPlayedId: string | null = null;
	let djPlayback: { clipId: string; started: boolean; stop: () => void } | null = null;
	let djPlayToken = 0;
	let djSpeaking = $state(false);

	const joinLink = $derived(
		joinUrl || (typeof window !== 'undefined' ? `${window.location.origin}/join/${code}` : '')
	);
	const hostPanelLink = $derived(
		typeof window !== 'undefined' ? `${window.location.origin}/host/${code}` : ''
	);
	const showWaiting = $derived(!!room && room.phase === 'IDLE');
	const showCountdownHold = $derived(!!room && room.phase === 'PLAYBACK' && countdownHold);
	const showCountdownExit = $derived(!!room && room.phase === 'PLAYBACK' && countdownExiting);
	const countdownDjSpeaking = $derived(
		!!room &&
			room.settings.ai_dj_enabled &&
			djSpeaking &&
			!showCountdownHold &&
			!showCountdownExit
	);
	const showIntro = $derived(
		!!room &&
			(room.phase === 'INTRO' ||
				room.phase === 'NEXT' ||
				showCountdownHold ||
				showCountdownExit)
	);
	const showScore = $derived(!!room && room.phase === 'SCORE');
	const scoreFinal = $derived(room?.score ?? 0);
	const scoreSongKey = $derived(room?.now_playing?.id ?? room?.now_playing?.video_id ?? '');
	const showPlayback = $derived(!!room && room.phase === 'PLAYBACK' && !showCountdownHold);
	const playbackForAmbient = $derived(room?.phase === 'PLAYBACK' || room?.phase === 'SCORE');
	const showIframeLayer = $derived(!!room && engine === 'iframe' && room.phase === 'PLAYBACK');
	const showDirectLayer = $derived(!!room && engine === 'direct' && room.phase === 'PLAYBACK');
	const countdownTotal = $derived(Math.max(1, room?.countdown_total ?? 10));
	const countdownProgress = $derived(
		Math.min(1, Math.max(0, (room?.countdown_seconds ?? 0) / countdownTotal))
	);
	const countdownOffset = $derived(2 * Math.PI * 54 * (1 - countdownProgress));
	const shownPositionMs = $derived(
		room && room.phase === 'PLAYBACK' ? displayPositionMs : (room?.playback_position_ms ?? 0)
	);
	const shownDurationMs = $derived(
		room && room.phase === 'PLAYBACK' && displayDurationMs > 0
			? displayDurationMs
			: (room?.playback_duration_ms ?? 0)
	);
	const progressPercent = $derived(
		room && shownDurationMs > 0
			? Math.min(100, (shownPositionMs / shownDurationMs) * 100)
			: 0
	);
	const remainingMs = $derived(room ? Math.max(0, shownDurationMs - shownPositionMs) : 0);
	const showEndPanel = $derived(
		!!room &&
			room.phase === 'PLAYBACK' &&
			!showCountdownHold &&
			remainingMs > 0 &&
			remainingMs <= 15000
	);
	const waitingQueueTurns = $derived(
		buildVisibleQueueTurns(room?.queue ?? [], room?.rotation_turns, 4, 3)
	);
	const upNextQueueTurns = $derived(
		buildVisibleQueueTurns(room?.queue ?? [], room?.rotation_turns, 6, 3)
	);
	const visibleNotice = $derived(room?.notice || localNotice);

	$effect(() => {
		const playbackState = room?.playback ?? '';
		const hudKey = `${showPlayback}:${playbackState}`;
		if (hudKey === lastHudPlaybackKey) return;
		lastHudPlaybackKey = hudKey;
		if (!showPlayback) {
			hudPointerHeld = false;
			hudFocusHeld = false;
			hudVisible = true;
			clearHudTimer();
		} else if (playbackState === 'PAUSED') {
			hudVisible = true;
			clearHudTimer();
		} else {
			hudVisible = false;
			clearHudTimer();
		}
	});

	$effect(() => {
		if (showPlayback) syncFullscreen();
	});

	$effect(() => {
		// The full-screen ambient canvas is hidden behind the opaque player or
		// score overlay; stop its animation there so it does not compete with
		// video decode, score animations, or the confetti canvas.
		if (!playbackForAmbient) return;
		setAmbientPaused('tv-playback', true);
		return () => setAmbientPaused('tv-playback', false);
	});

	$effect(() => {
		const inScore = showScore;
		const finalScore = scoreFinal;
		const songKey = scoreSongKey;
		if (!inScore) {
			clearScoreEffects();
			stopScoreSounds();
			return;
		}
		startScoreEffects(finalScore, songKey);
		if (untrack(() => soundUnlocked)) {
			const scale = untrack(() =>
				room?.settings.ai_dj_enabled ? AI_DJ_SCORE_VOLUME_SCALE : 1
			);
			void playScoreSounds(scale);
		}
		return () => {
			clearScoreEffects();
			stopScoreSounds();
		};
	});

	$effect(() => {
		const active = !!room && (room.phase === 'INTRO' || room.phase === 'NEXT');
		const phase = room?.phase ?? '';
		const songId = room?.now_playing?.id ?? room?.now_playing?.video_id ?? '';
		const seconds = room?.countdown_seconds ?? 0;
		const paused = room?.countdown_paused ?? false;

		if (!active || !room?.now_playing) {
			lastCountdownSeconds = 0;
			lastCountdownPhase = phase;
			lastCountdownSong = songId;
			return;
		}

		const isNewCountdown = phase !== lastCountdownPhase || songId !== lastCountdownSong;
		if (isNewCountdown) {
			lastCountdownPhase = phase;
			lastCountdownSong = songId;
			lastCountdownSeconds = seconds;
			return;
		}

		if (!paused && seconds > 0 && seconds < lastCountdownSeconds) {
			if (untrack(() => soundUnlocked)) playCountdownTick();
		}
		lastCountdownSeconds = seconds;
	});

	onMount(() => {
		const token = getTvToken(code);
		if (!token) {
			fatal = 'TV session not found in this browser. Start a new room from the home page.';
			return;
		}
		tvToken = token;
		let cancelled = false;
		stopSpeechWatch = watchSpeechSynthesis((support) => {
			browserTtsAvailable = support.english;
			browserTtsTaglish = support.taglish;
			socket?.send({
				type: 'capabilities',
				ai_dj: true,
				device_tts: support.english,
				device_tts_taglish: support.taglish
			});
			if (room) syncDjAnnouncement(room);
		});
		api
			.getTvState(code, token)
			.then((state) => {
				if (cancelled) return;
				hostPin = state.host_pin ?? '';
				joinUrl = state.join_url;
				directPlaybackEnabled = state.direct_playback !== false;
				browserResolverEnabled = state.browser_resolver !== false;
				publicRelayEnabled = state.public_relay !== false;
				iframeFirst = state.iframe_first === true;
				room = state.room;
				syncMuteFromServer(Boolean(state.room.muted), false);
				currentPhase = state.room.phase;
				syncDisplayClock(state.room);
				maybeSchedulePrefetch(state.room);
				maybePreloadCountdown(state.room);
			})
			.catch((err) => {
				if (cancelled) return;
				if (err instanceof api.ApiError && (err.status === 404 || err.status === 401)) {
					fatal =
						err.status === 404
							? 'This room no longer exists. Start a new room from the home page.'
							: 'TV session expired. Start a new room from the home page.';
				}
			});

		initDirectPlayer();
		displayClockTimer = setInterval(updateDisplayClock, 200);

		const wsParams = new URLSearchParams({ role: 'tv', token, ai_dj: '1' });
		if (browserTtsAvailable) wsParams.set('device_tts', '1');
		if (browserTtsTaglish) wsParams.set('device_tts_taglish', '1');
		socket = new RoomSocket(
			api.wsUrl(`/ws/rooms/${encodeURIComponent(code)}?${wsParams.toString()}`),
			{
				onMessage: handleMessage,
				onStatus: (next) => {
					status = next;
					if (next === 'open') {
						socket?.send({
							type: 'capabilities',
							ai_dj: true,
							device_tts: browserTtsAvailable,
							device_tts_taglish: browserTtsTaglish
						});
					}
				},
				onFatal: (closeCode) => {
					fatal =
						closeCode === 4404
							? 'This room has ended or the server restarted. Start a new room from the home page.'
							: 'TV session is no longer valid. Start a new room from the home page.';
					stopPlayback();
				}
			}
		);
		socket.connect();

		window.addEventListener('pointermove', handleWindowPointerMove);
		window.addEventListener('click', handlePlayerSurfaceClick, true);
		window.addEventListener('keydown', handleWindowKeydown);
		window.addEventListener('pagehide', pauseTvOnLeave);
		document.addEventListener('fullscreenchange', syncFullscreen);
		document.addEventListener('webkitfullscreenchange', syncFullscreen);
		const orientationQuery = window.matchMedia('(orientation: landscape)');
		const coarsePointerQuery = window.matchMedia('(pointer: coarse)');
		let lastLandscape = orientationQuery.matches;
		const handleOrientationChange = () => {
			const landscape = orientationQuery.matches;
			if (landscape === lastLandscape) return;
			lastLandscape = landscape;
			if (!coarsePointerQuery.matches) return;
			if (landscape) void tryAutoFullscreenOnLandscape();
			else void exitFullscreenOnPortrait();
		};
		if (typeof orientationQuery.addEventListener === 'function') {
			orientationQuery.addEventListener('change', handleOrientationChange);
		} else if (typeof orientationQuery.addListener === 'function') {
			orientationQuery.addListener(handleOrientationChange);
		}
		syncFullscreen();

		return () => {
			cancelled = true;
			stopSpeechWatch?.();
			stopSpeechWatch = null;
			stopDjPlayback();
			pauseTvOnLeave();
			socket?.close();
			stopProgress();
			if (displayClockTimer !== null) {
				clearInterval(displayClockTimer);
				displayClockTimer = null;
			}
			clearNextPrefetchTimer();
			clearScoreEffects();
			stopScoreSounds();
			clearHudTimer();
			window.removeEventListener('pointermove', handleWindowPointerMove);
			window.removeEventListener('click', handlePlayerSurfaceClick, true);
			window.removeEventListener('keydown', handleWindowKeydown);
			window.removeEventListener('pagehide', pauseTvOnLeave);
			document.removeEventListener('fullscreenchange', syncFullscreen);
			document.removeEventListener('webkitfullscreenchange', syncFullscreen);
			if (typeof orientationQuery.removeEventListener === 'function') {
				orientationQuery.removeEventListener('change', handleOrientationChange);
			} else if (typeof orientationQuery.removeListener === 'function') {
				orientationQuery.removeListener(handleOrientationChange);
			}
			if (localNoticeTimer) clearTimeout(localNoticeTimer);
			clearCountdownExit();
			clearActivityToasts();
			cancelPreload();
			pendingDirectPlay = null;
			preloadFailedVideoId = null;
			if (directPlayer) {
				directPlayer.destroy();
				directPlayer = null;
			}
			if (player && typeof player.destroy === 'function') {
				try {
					player.destroy();
				} catch {
					// ignore
				}
			}
			player = null;
		};
	});

	function clearHudTimer() {
		if (hudTimer) {
			clearTimeout(hudTimer);
			hudTimer = null;
		}
	}

	function clearCountdownPlayTimer() {
		if (countdownPlayTimer) {
			clearTimeout(countdownPlayTimer);
			countdownPlayTimer = null;
		}
	}

	function clearCountdownExit() {
		clearCountdownPlayTimer();
		if (countdownExitTimer) {
			clearTimeout(countdownExitTimer);
			countdownExitTimer = null;
		}
		countdownExiting = false;
	}

	function notePlaybackPlaying() {
		if (!countdownHold || countdownExiting || countdownPlayTimer) return;
		countdownPlayTimer = setTimeout(() => {
			countdownPlayTimer = null;
			releaseCountdownHold();
		}, 2000);
	}

	function releaseCountdownHold() {
		if (!countdownHold) return;
		countdownHold = false;
		const reduced =
			typeof window !== 'undefined' &&
			window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		if (reduced) {
			clearCountdownExit();
			return;
		}
		clearCountdownExit();
		countdownExiting = true;
		countdownExitTimer = setTimeout(() => {
			countdownExitTimer = null;
			countdownExiting = false;
		}, 430);
	}

	function scheduleHudHide() {
		clearHudTimer();
		if (
			!showPlayback ||
			room?.playback === 'PAUSED' ||
			hudPointerHeld ||
			hudFocusHeld
		) {
			return;
		}
		hudTimer = setTimeout(() => {
			hudTimer = null;
			hudVisible = false;
		}, HUD_HIDE_DELAY_MS);
	}

	function handleHudPointerEnter(event: PointerEvent) {
		if (event.pointerType === 'touch') return;
		hudPointerHeld = true;
		clearHudTimer();
	}

	function handleHudPointerLeave(event: PointerEvent) {
		if (event.pointerType === 'touch') return;
		hudPointerHeld = false;
		scheduleHudHide();
	}

	function handleHudFocusIn(event: FocusEvent) {
		hudVisible = true;
		const target = event.target;
		let keyboardFocus = false;
		if (target instanceof HTMLElement) {
			try {
				keyboardFocus = target.matches(':focus-visible');
			} catch {
				keyboardFocus = true;
			}
		}
		if (keyboardFocus) {
			hudFocusHeld = true;
			clearHudTimer();
		}
	}

	function handleHudFocusOut() {
		hudFocusHeld = false;
		scheduleHudHide();
	}

	function pauseTvOnLeave() {
		if (leavePauseSent || !tvToken || fatal || currentPhase !== 'PLAYBACK') return;
		leavePauseSent = true;
		void api.pauseTvRoom(code, tvToken).catch(() => {
			// Leaving the page; the server keeps the last known playback state on failure.
		});
	}

	function handleWindowPointerMove(event: PointerEvent) {
		if (event.pointerType === 'touch') return;
		revealHud();
	}

	function hideHudNow() {
		const active = document.activeElement;
		if (active instanceof HTMLElement && active.closest('.tv-controls, .tv-corner-actions')) {
			active.blur();
		}
		clearHudTimer();
		hudPointerHeld = false;
		hudFocusHeld = false;
		hudVisible = false;
	}

	function handlePlayerSurfaceClick(event: MouseEvent) {
		if (!showPlayback) return;
		const target = event.target;
		if (!(target instanceof Element)) return;
		if (
			target.closest(
				'button, a, input, select, textarea, dialog, .tv-controls, .tv-corner-actions, .tv-upnext, .tv-overlay'
			)
		) {
			return;
		}
		if (hudVisible) {
			hideHudNow();
		} else {
			revealHud();
		}
	}

	function revealHud() {
		if (!showPlayback) return;
		hudVisible = true;
		scheduleHudHide();
	}

	function applyMuteState() {
		if (directPlayer) directPlayer.setMuted(tvMuted);
		if (player && playerReady) {
			try {
				if (tvMuted) player.mute();
				else player.unMute();
			} catch {
				// ignore
			}
		}
	}

	function suppressIframeCaptions(force = false) {
		if (!player || !playerReady) return;
		if (!force && currentVideoId && captionsSuppressedVideoId === currentVideoId) return;
		if (currentVideoId) captionsSuppressedVideoId = currentVideoId;
		try {
			if (typeof player.setOption === 'function') {
				player.setOption('captions', 'track', {});
			}
		} catch {
			// ignore
		}
		try {
			if (typeof player.unloadModule === 'function') {
				player.unloadModule('captions');
				player.unloadModule('cc');
			}
		} catch {
			// ignore
		}
	}

	function syncMuteFromServer(serverMuted: boolean, hadRoom: boolean) {
		if (pendingMuteValue !== null) {
			if (serverMuted === pendingMuteValue) {
				pendingMuteValue = null;
			} else if (Date.now() < pendingMuteUntil) {
				return;
			} else {
				pendingMuteValue = null;
			}
		}
		if (serverMuted === tvMuted) return;
		tvMuted = serverMuted;
		applyMuteState();
		if (hadRoom) {
			showLocalNotice(tvMuted ? 'Muted' : 'Sound on', 1600);
		}
	}

	async function toggleMute() {
		if (!room || fatal) return;
		if (!tvToken) {
			showLocalNotice('TV session is unavailable', 2000);
			return;
		}
		const next = !tvMuted;
		tvMuted = next;
		applyMuteState();
		if (next) {
			showLocalNotice('Muted', 1600);
		} else {
			showLocalNotice(soundUnlocked ? 'Sound on' : 'Sound on — tap to enable sound', 1600);
		}
		const token = ++muteRequestToken;
		pendingMuteValue = next;
		pendingMuteUntil = Date.now() + 2500;
		try {
			await api.tvHostCommand(code, tvToken, { command: 'set_muted', muted: next });
			if (token === muteRequestToken) pendingMuteValue = null;
		} catch (err) {
			if (token !== muteRequestToken) return;
			pendingMuteValue = null;
			tvMuted = !next;
			applyMuteState();
			showLocalNotice(err instanceof Error ? err.message : 'Could not update mute', 3000);
		}
	}

	function handleWindowKeydown(event: KeyboardEvent) {
		revealHud();
		if (event.defaultPrevented || event.repeat) return;
		if (event.metaKey || event.ctrlKey || event.altKey) return;
		if (roomMenuDialog?.open || endConfirmOpen) return;
		const target = event.target;
		if (target instanceof HTMLElement) {
			if (target.isContentEditable) return;
			const tag = target.tagName;
			if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
		}
		if (event.code === 'Space' || event.key === ' ') {
			if (!room || !showPlayback) return;
			event.preventDefault();
			if (!tvToken || tvBusy) return;
			void runPlayerCommand(room.playback === 'PAUSED' ? 'play' : 'pause');
			return;
		}
		const key = event.key.toLowerCase();
		if (key === 's') {
			if (!room || !showPlayback) return;
			event.preventDefault();
			void runPlayerCommand('skip');
			return;
		}
		if (key === 'f') {
			if (fatal) return;
			event.preventDefault();
			void toggleFullscreen();
			return;
		}
		if (key === 'm') {
			if (!room || fatal) return;
			event.preventDefault();
			void toggleMute();
		}
	}

	function openRoomMenu() {
		roomMenuError = '';
		if (roomMenuDialog && !roomMenuDialog.open) roomMenuDialog.showModal();
	}

	function closeRoomMenu() {
		if (roomMenuDialog?.open) roomMenuDialog.close();
	}

	function leaveTvRoom() {
		closeRoomMenu();
		pauseTvOnLeave();
		socket?.close();
		stopPlayback();
		void goto('/', { replaceState: true });
	}

	function confirmEndRoom() {
		closeRoomMenu();
		endConfirmOpen = true;
	}

	async function endRoom() {
		if (!tvToken || endingRoom) return;
		endingRoom = true;
		showLocalNotice('Ending room…');
		try {
			await api.closeRoom(code, tvToken);
			leavePauseSent = true;
			clearRoomSessions(code);
			socket?.close();
			stopPlayback();
			await goto('/', { replaceState: true });
		} catch (err) {
			if (err instanceof api.ApiError && (err.status === 404 || err.status === 401)) {
				leavePauseSent = true;
				clearRoomSessions(code);
				socket?.close();
				stopPlayback();
				await goto('/', { replaceState: true });
			} else {
				showLocalNotice(err instanceof Error ? err.message : 'Could not end room');
			}
		} finally {
			endingRoom = false;
		}
	}

	async function runPlayerCommand(command: 'play' | 'pause' | 'skip' | 'stop') {
		if (tvBusy) return;
		if (!tvToken) {
			showLocalNotice('TV session is unavailable', 2000);
			return;
		}
		tvBusy = true;
		try {
			await api.tvHostCommand(code, tvToken, { command });
		} catch (err) {
			showLocalNotice(err instanceof Error ? err.message : 'Could not send player command');
		} finally {
			tvBusy = false;
		}
	}

	function readFullscreenState(): boolean | null {
		const doc = document as Document & { webkitFullscreenElement?: Element | null };
		if ('fullscreenElement' in document) return Boolean(document.fullscreenElement);
		if ('webkitFullscreenElement' in doc) return Boolean(doc.webkitFullscreenElement);
		return null;
	}

	function syncFullscreen() {
		const state = readFullscreenState();
		if (state !== null) isFullscreen = state;
	}

	async function toggleFullscreen() {
		const doc = document as Document & {
			webkitFullscreenElement?: Element | null;
			webkitExitFullscreen?: () => Promise<void> | void;
		};
		const root = document.documentElement as HTMLElement & {
			webkitRequestFullscreen?: () => Promise<void> | void;
		};
		try {
			const active = Boolean(document.fullscreenElement || doc.webkitFullscreenElement);
			if (active) {
				if (document.exitFullscreen) await document.exitFullscreen();
				else if (doc.webkitExitFullscreen) await doc.webkitExitFullscreen();
				isFullscreen = false;
			} else if (document.documentElement.requestFullscreen) {
				await document.documentElement.requestFullscreen();
				isFullscreen = true;
			} else if (root.webkitRequestFullscreen) {
				await root.webkitRequestFullscreen();
				isFullscreen = true;
			} else {
				showLocalNotice('Full screen is not supported in this browser.');
				return;
			}
		} catch {
			showLocalNotice('Could not toggle full screen.');
		}
	}

	async function tryAutoFullscreenOnLandscape() {
		if (fatal) return;
		const doc = document as Document & { webkitFullscreenElement?: Element | null };
		if (document.fullscreenElement || doc.webkitFullscreenElement) return;
		const root = document.documentElement as HTMLElement & {
			webkitRequestFullscreen?: () => Promise<void> | void;
		};
		try {
			if (document.documentElement.requestFullscreen) {
				await document.documentElement.requestFullscreen();
			} else if (root.webkitRequestFullscreen) {
				await root.webkitRequestFullscreen();
			}
		} catch {
			// Orientation changes aren't user gestures in most mobile browsers.
		}
	}

	async function exitFullscreenOnPortrait() {
		const doc = document as Document & {
			webkitFullscreenElement?: Element | null;
			webkitExitFullscreen?: () => Promise<void> | void;
		};
		if (!document.fullscreenElement && !doc.webkitFullscreenElement) return;
		try {
			if (document.exitFullscreen) await document.exitFullscreen();
			else if (doc.webkitExitFullscreen) await doc.webkitExitFullscreen();
		} catch {
			// Ignore exit failures.
		}
	}

	function initDirectPlayer() {
		if (directPlayer) return;
		const container = document.getElementById('direct-player');
		if (!container) return;
		directPlayer = new DirectPlayer(container, {
			onState: handleDirectState,
			onEnded: handleDirectEnded,
			onError: handleDirectError,
			onPreloadError: handlePreloadError
		});
		directPlayer.setMuted(tvMuted);
	}

	async function initPlayer() {
		if (player || playerInitializing) return;
		playerInitializing = true;
		try {
			const YT = await loadYouTubeApi();
			await tick();
			const element = document.getElementById('yt-player');
			if (!element) return;
			player = new YT.Player('yt-player', {
				width: '100%',
				height: '100%',
				playerVars: {
					autoplay: 1,
					cc_load_policy: 0,
					controls: 0,
					disablekb: 1,
					fs: 0,
					hl: 'en',
					iv_load_policy: 3,
					modestbranding: 1,
					playsinline: 1,
					rel: 0
				},
				events: {
					onReady: () => {
						playerReady = true;
						applyMuteState();
						suppressIframeCaptions(true);
						if (pendingIframePlay) {
							const request = pendingIframePlay;
							pendingIframePlay = null;
							playWithIframe(
								request.videoId,
								request.positionMs,
								request.resume,
								request.paused
							);
						}
					},
					onStateChange: (event: { data: number }) => onPlayerState(event.data),
					onApiChange: () => suppressIframeCaptions(true),
					onError: (event: { data: number }) => onPlayerError(event.data)
				}
			});
		} catch {
			showLocalNotice('Could not load the YouTube player. Check the TV internet connection.');
		} finally {
			playerInitializing = false;
		}
	}

	function handleMessage(message: WsMessage) {
		if (message.type === 'activity') {
			pushActivity(message);
			return;
		}
		if (message.type === 'snapshot' && message.room) {
			const next = message.room;
			const previousPhase = currentPhase;
			const hadRoom = room !== null;
			if (next.host_login_enabled === false) {
				hostPin = '';
			} else if (typeof next.host_pin === 'string' && next.host_pin) {
				hostPin = next.host_pin;
			}
			room = next;
			syncMuteFromServer(Boolean(next.muted), hadRoom);
			currentPhase = next.phase;
			syncDisplayClock(next);
			maybeSchedulePrefetch(next);
			if (
				(previousPhase === 'INTRO' || previousPhase === 'NEXT') &&
				next.phase === 'PLAYBACK'
			) {
				heldCountdownLabel = previousPhase === 'INTRO' ? 'First singer' : 'Next singer';
				clearCountdownExit();
				countdownHold = true;
			} else if (next.phase !== 'PLAYBACK') {
				countdownHold = false;
				clearCountdownExit();
			}
			if (next.phase === 'INTRO' || next.phase === 'NEXT') {
				// Stop any playback left over from the previous phase, then start a
				// silent direct preload for the new countdown song.
				if (engine !== null) {
					stopPlayback();
				} else {
					stopProgress();
				}
				maybePreloadCountdown(next);
				syncDjAnnouncement(next);
				return;
			}
			if (next.phase !== 'PLAYBACK') {
				stopProgress();
				cancelPreload();
				pendingDirectPlay = null;
				if (engine !== null) stopPlayback();
			}
			syncDjAnnouncement(next);
			return;
		}
		if (message.type === 'sync') {
			if (message.phase === 'PLAYBACK' && message.video_id) {
				playVideo(
					String(message.video_id),
					Number(message.position_ms || 0),
					true,
					message.playback === 'PAUSED'
				);
			}
			return;
		}
		if (message.type === 'command') {
			handleCommand(message);
		}
	}

	function handleCommand(message: WsMessage) {
		const command = String(message.command || '');
		if (command === 'play') {
			const videoId = String(message.video_id || '');
			if (!videoId) return;
			playVideo(videoId, Number(message.position_ms || 0), Boolean(message.resume), false);
		} else if (command === 'pause') {
			countdownHold = false;
			clearCountdownExit();
			if (pendingDirectPlay) pendingDirectPlay.paused = true;
			if (engine === 'direct' && directPlayer) {
				directPlayer.pause();
				return;
			}
			pendingPauseAfterLoad = false;
			if (engine === 'iframe' && player && playerReady) {
				try {
					player.pauseVideo();
				} catch {
					// ignore
				}
			}
			reportState('PAUSED');
		} else if (command === 'stop') {
			// Phase transitions broadcast the next snapshot before this queued stop
			// command; the snapshot handler already stopped the previous video and
			// may have started the new phase's DJ clip or countdown preload. Only
			// stop a lingering active video engine, without killing the new DJ clip.
			if (engine !== null) stopPlayback(true);
		}
	}

	function shouldUseDirectFor(videoId: string): boolean {
		const directAllowed = directPlaybackEnabled || browserResolverEnabled;
		const knownNonEmbeddable = embeddableByVideo.get(videoId) === false;
		const adFreePreferred = room?.settings.ad_free === true;
		return (
			forceIframeFor !== videoId &&
			directAllowed &&
			(!iframeFirst || knownNonEmbeddable || adFreePreferred)
		);
	}

	function resetPreloadState() {
		preloadToken += 1;
		preloadTargetVideoId = null;
		preloadPhase = 'idle';
		preloadResult = null;
	}

	function stopPreloadedMedia() {
		if (directPlayer?.isPreloading()) {
			try {
				directPlayer.stop();
			} catch {
				// ignore
			}
		}
	}

	function cancelPreload() {
		resetPreloadState();
		pendingDirectPlay = null;
		stopPreloadedMedia();
	}

	function maybePreloadCountdown(next: RoomSnapshot | null) {
		if (!next || !tvToken) return;
		if (next.phase !== 'INTRO' && next.phase !== 'NEXT') return;
		const videoId = next.now_playing?.video_id ?? '';
		if (!videoId) return;
		if (!shouldUseDirectFor(videoId)) {
			if (preloadTargetVideoId) cancelPreload();
			return;
		}
		if (preloadTargetVideoId === videoId) return;
		if (preloadFailedVideoId === videoId) return;
		startCountdownPreload(videoId);
	}

	function startCountdownPreload(videoId: string) {
		cancelPreload();
		preloadFailedVideoId = null;
		preloadTargetVideoId = videoId;
		preloadPhase = 'resolving';
		preloadResult = null;
		const token = ++preloadToken;
		initDirectPlayer();
		if (!directPlayer) {
			preloadTargetVideoId = null;
			preloadPhase = 'failed';
			preloadFailedVideoId = videoId;
			return;
		}
		void (async () => {
			try {
				const resolved = await resolveDirectSource(
					videoId,
					{ maxHeight: preferredMaxHeight },
					() => token !== preloadToken
				);
				if (token !== preloadToken) return;
				if (!resolved) throw new Error('Direct stream unavailable');
				const current = room;
				const relevant =
					current?.now_playing?.video_id === videoId &&
					(current.phase === 'INTRO' ||
						current.phase === 'NEXT' ||
						current.phase === 'PLAYBACK');
				if (!relevant) {
					if (token === preloadToken) {
						preloadTargetVideoId = null;
						preloadPhase = 'idle';
						preloadResult = null;
					}
					return;
				}
				if (!directPlayer) throw new Error('Direct player unavailable');
				directPlayer.preload(videoId, resolved.streams);
				if (!directPlayer.hasPreloadedVideo(videoId)) {
					throw new Error('Direct player rejected preload');
				}
				preloadResult = resolved;
				preloadPhase = 'ready';
				const pending =
					pendingDirectPlay &&
					pendingDirectPlay.videoId === videoId &&
					pendingDirectPlay.token === playRequestToken
						? pendingDirectPlay
						: null;
				if (!pending) return;
				pendingDirectPlay = null;
				engine = 'direct';
				currentVideoId = videoId;
				errorSentFor = null;
				endedSentFor = null;
				if (activatePreloadedPlayback(videoId, pending.positionMs, pending.paused, resolved, false)) {
					return;
				}
				directPlayer.stop();
				reportState('LOADING');
				void resolveAndPlayDirect(pending.token, videoId, pending.positionMs, pending.paused);
			} catch {
				if (token !== preloadToken) return;
				preloadTargetVideoId = null;
				preloadPhase = 'failed';
				preloadResult = null;
				preloadFailedVideoId = videoId;
				const pending =
					pendingDirectPlay &&
					pendingDirectPlay.videoId === videoId &&
					pendingDirectPlay.token === playRequestToken
						? pendingDirectPlay
						: null;
				if (!pending) return;
				pendingDirectPlay = null;
				stopPreloadedMedia();
				if (engine === 'direct' && currentVideoId === videoId) reportState('LOADING');
				void resolveAndPlayDirect(pending.token, videoId, pending.positionMs, pending.paused);
			}
		})();
	}

	function activatePreloadedPlayback(
		videoId: string,
		positionMs: number,
		paused: boolean,
		resolved: ResolvedDirectSource,
		reportLoading: boolean
	): boolean {
		if (!directPlayer) return false;
		activeResolverSource = resolved.source;
		activeResolverRelayed = resolved.relayed;
		resetPreloadState();
		if (reportLoading) reportState('LOADING');
		if (!directPlayer.activatePreloaded(videoId, positionMs / 1000, paused)) return false;
		startProgress();
		return true;
	}

	function handlePreloadError(videoId: string, _message: string) {
		if (preloadTargetVideoId !== videoId) return;
		preloadToken += 1;
		preloadTargetVideoId = null;
		preloadPhase = 'failed';
		preloadResult = null;
		preloadFailedVideoId = videoId;
		try {
			directPlayer?.stop();
		} catch {
			// ignore
		}
		const pending =
			pendingDirectPlay &&
			pendingDirectPlay.videoId === videoId &&
			pendingDirectPlay.token === playRequestToken
				? pendingDirectPlay
				: null;
		if (!pending) return;
		pendingDirectPlay = null;
		if (engine === 'direct' && currentVideoId === videoId) reportState('LOADING');
		void resolveAndPlayDirect(pending.token, videoId, pending.positionMs, pending.paused);
	}

	function playVideo(videoId: string, positionMs: number, resume: boolean, paused: boolean) {
		const token = ++playRequestToken;
		pendingDirectPlay = null;
		currentVideoId = videoId;
		if (playbackAttemptVideoId !== videoId) {
			playbackAttemptVideoId = videoId;
			directRetryStep = 0;
			iframeRetryUsedFor = null;
			relayRetryAttemptedFor = null;
			browserRetryUsedFor = null;
			browser720RetryUsedFor = null;
			requestMaxHeight = preferredMaxHeight;
		}
		const wantDirect = shouldUseDirectFor(videoId);
		if (!wantDirect) {
			cancelPreload();
			playWithIframe(videoId, positionMs, resume, paused);
			return;
		}
		initDirectPlayer();
		if (!directPlayer) {
			cancelPreload();
			playWithIframe(videoId, positionMs, resume, paused);
			return;
		}
		engine = 'direct';
		errorSentFor = null;
		endedSentFor = null;
		if (preloadTargetVideoId === videoId) {
			if (preloadPhase === 'resolving') {
				reportState('LOADING');
				pendingDirectPlay = { token, videoId, positionMs, paused };
				return;
			}
			if (
				preloadPhase === 'ready' &&
				preloadResult &&
				directPlayer.hasPreloadedVideo(videoId)
			) {
				const resolved = preloadResult;
				if (activatePreloadedPlayback(videoId, positionMs, paused, resolved, true)) {
					return;
				}
				directPlayer.stop();
				reportState('LOADING');
				void resolveAndPlayDirect(token, videoId, positionMs, paused);
				return;
			}
		}
		if (
			directPlayer.hasVideo(videoId) &&
			!directPlayer.isPreloading() &&
			resume &&
			!paused
		) {
			void directPlayer.resume(positionMs / 1000);
			startProgress();
			return;
		}
		cancelPreload();
		directPlayer.stop();
		reportState('LOADING');
		void resolveAndPlayDirect(token, videoId, positionMs, paused);
	}

	async function resolveDirectSource(
		videoId: string,
		options: {
			force?: boolean;
			skipServer?: boolean;
			maxHeight?: number;
			preferRelay?: boolean;
		},
		isCancelled: () => boolean
	): Promise<ResolvedDirectSource | null> {
		const maxHeight = options.maxHeight ?? preferredMaxHeight;
		requestMaxHeight = maxHeight;
		const allowServer =
			!options.skipServer &&
			directPlaybackEnabled &&
			!directSessionDisabled &&
			Boolean(tvToken);
		if (allowServer) {
			try {
				const streams = await api.resolveDirectStreams(code, tvToken, videoId);
				if (isCancelled()) return null;
				return { streams, source: 'server', relayed: false };
			} catch {
				if (isCancelled()) return null;
				noteDirectFailure();
			}
		}
		if (browserResolverEnabled) {
			try {
				let resolved: ResolvedStreamsResult;
				if (options.preferRelay && publicRelayEnabled && tvToken) {
					try {
						resolved = await api.resolvePublicStreamsViaServer(code, tvToken, videoId, {
							force: options.force,
							maxHeight
						});
					} catch {
						if (isCancelled()) return null;
						resolved = await resolvePublicStreams(videoId, {
							force: options.force,
							maxHeight
						});
					}
				} else {
					try {
						resolved = await resolvePublicStreams(videoId, {
							force: options.force,
							maxHeight
						});
					} catch {
						if (isCancelled()) return null;
						if (!publicRelayEnabled || !tvToken) throw new Error('Public resolvers unavailable');
						resolved = await api.resolvePublicStreamsViaServer(code, tvToken, videoId, {
							force: options.force,
							maxHeight
						});
					}
				}
				if (isCancelled()) return null;
				return {
					streams: resolved.streams,
					source: resolved.provider,
					relayed: Boolean(resolved.relayed)
				};
			} catch {
				if (isCancelled()) return null;
			}
		}
		return null;
	}

	async function resolveAndPlayDirect(
		token: number,
		videoId: string,
		positionMs: number,
		paused: boolean,
		options: {
			force?: boolean;
			skipServer?: boolean;
			allowIframeFallback?: boolean;
			maxHeight?: number;
			preferRelay?: boolean;
		} = {}
	) {
		const maxHeight = options.maxHeight ?? preferredMaxHeight;
		const resolved = await resolveDirectSource(
			videoId,
			{ ...options, maxHeight },
			() => token !== playRequestToken
		);
		if (token !== playRequestToken) return;
		if (resolved) {
			startDirectPlayback(
				videoId,
				resolved.streams,
				positionMs,
				paused,
				resolved.source,
				resolved.relayed
			);
			return;
		}
		if (currentPhase !== 'PLAYBACK') return;
		if (options.allowIframeFallback === false) {
			sendPlayerError('Could not play this video');
			return;
		}
		fallbackToIframe(videoId, positionMs, paused);
	}

	function startDirectPlayback(
		videoId: string,
		streams: Awaited<ReturnType<typeof api.resolveDirectStreams>>,
		positionMs: number,
		paused: boolean,
		source: 'server' | 'invidious' | 'piped',
		relayed: boolean
	) {
		initDirectPlayer();
		if (!directPlayer) {
			fallbackToIframe(videoId, positionMs, paused);
			return;
		}
		activeResolverSource = source;
		activeResolverRelayed = relayed;
		engine = 'direct';
		currentVideoId = videoId;
		directPlayer.load(videoId, streams, positionMs / 1000, paused);
		startProgress();
	}

	function noteDirectFailure() {
		directFailureCount += 1;
		if (directFailureCount >= 2) directSessionDisabled = true;
	}

	function fallbackToIframe(videoId: string, positionMs: number, paused: boolean) {
		forceIframeFor = videoId;
		activeResolverSource = null;
		activeResolverRelayed = false;
		if (directPlayer) directPlayer.stop();
		engine = 'iframe';
		currentVideoId = videoId;
		playWithIframe(videoId, positionMs, false, paused);
	}

	function playWithIframe(
		videoId: string,
		positionMs: number,
		resume: boolean,
		paused: boolean
	) {
		if (directPlayer) directPlayer.stop();
		engine = 'iframe';
		currentVideoId = videoId;
		if (
			iframeTrackerVideoId !== videoId ||
			positionMs === 0 ||
			Math.abs(positionMs - iframeTrackedPositionMs) > 2000 ||
			!resume
		) {
			iframeTrackerVideoId = videoId;
			iframeTrackedPositionMs = Math.max(0, Math.round(positionMs || 0));
			const snapshotDuration =
				room?.playback_duration_ms && room.playback_duration_ms > 0
					? room.playback_duration_ms
					: 0;
			const songDuration = Math.max(0, Math.round((room?.now_playing?.duration_seconds ?? 0) * 1000));
			iframeExpectedDurationMs = snapshotDuration || songDuration;
		}
		if (!player || !playerReady) {
			pendingIframePlay = { videoId, positionMs, resume, paused };
			initPlayer();
			return;
		}
		pendingPauseAfterLoad = paused;
		errorSentFor = null;
		endedSentFor = null;
		const startSeconds = positionMs > 2000 ? positionMs / 1000 : 0;
		if (loadedIframeVideoId !== videoId) {
			loadedIframeVideoId = videoId;
			player.loadVideoById({ videoId, startSeconds });
		} else {
			if (positionMs > 2000) {
				try {
					player.seekTo(positionMs / 1000, true);
				} catch {
					// ignore
				}
			}
			try {
				player.playVideo();
			} catch {
				// ignore
			}
		}
		applyMuteState();
		startProgress();
	}

	function sendDjState(clipId: string, state: 'started' | 'finished') {
		if (!clipId) return;
		socket?.send({ type: 'dj_state', id: clipId, state });
	}

	function stopDjPlayback() {
		djPlayToken += 1;
		const active = djPlayback;
		djPlayback = null;
		if (djSpeaking) djSpeaking = false;
		if (!active) return;
		try {
			active.stop();
		} catch {
			// ignore
		}
		if (active.started) sendDjState(active.clipId, 'finished');
	}

	function syncDjAnnouncement(next: RoomSnapshot) {
		const phase = next.phase;
		const inDjPhase = phase === 'INTRO' || phase === 'NEXT' || phase === 'SCORE';
		const songKey = next.now_playing?.id ?? next.now_playing?.video_id ?? '';
		const contextKey = `${phase}:${songKey}:${next.score ?? ''}`;
		if (contextKey !== djContextKey) {
			stopDjPlayback();
			djContextKey = contextKey;
			djPlayedId = null;
		}
		if (!next.settings.ai_dj_enabled) {
			stopDjPlayback();
			djPlayedId = null;
			return;
		}
		if (!inDjPhase) {
			stopDjPlayback();
			return;
		}
		const announcement = next.dj_announcement;
		if (!announcement || !announcement.id || announcement.phase !== phase) {
			stopDjPlayback();
			djPlayedId = null;
			return;
		}
		if (next.muted) {
			djPlayedId = announcement.id;
			stopDjPlayback();
			sendDjState(announcement.id, 'finished');
			return;
		}
		if (announcement.id === djPlayedId) return;
		if (status !== 'open') return;
		const language = next.settings.ai_dj_language || 'english';
		const deviceVoice = announcement.audio_format === 'device';
		const deviceLanguageSupported =
			language === 'taglish' ? browserTtsTaglish : browserTtsAvailable;
		if (!soundUnlocked) {
			djPlayedId = announcement.id;
			sendDjState(announcement.id, 'finished');
			return;
		}
		if (deviceVoice && !deviceLanguageSupported) {
			djPlayedId = announcement.id;
			sendDjState(announcement.id, 'finished');
			return;
		}
		djPlayedId = announcement.id;
		if (deviceVoice) {
			if (!startDjSpeechAnnouncement(announcement, next)) {
				sendDjState(announcement.id, 'finished');
			}
		} else {
			startDjClipAnnouncement(announcement, next);
		}
	}

	function startDjSpeechAnnouncement(
		announcement: NonNullable<RoomSnapshot['dj_announcement']>,
		next: RoomSnapshot
	): boolean {
		const clipId = announcement.id;
		const text = announcement.text.trim();
		if (!text) return false;
		stopDjPlayback();
		let control: AiDjSpeechControl | null = null;
		const entry = {
			clipId,
			started: false,
			stop: () => {
				control?.stop();
			}
		};
		// Register before speak(): some browsers can fire onstart synchronously.
		djPlayback = entry;
		control = speakAiDjAnnouncement(
			text,
			{
				language: next.settings.ai_dj_language || 'taglish',
				style: next.settings.ai_dj_style || 'random',
				gender: next.settings.ai_dj_gender || 'female'
			},
			{
				onStart: () => {
					if (djPlayback !== entry) return;
					entry.started = true;
					djSpeaking = true;
					sendDjState(clipId, 'started');
				},
				onFinish: () => {
					if (djPlayback !== entry) return;
					djPlayback = null;
					djSpeaking = false;
					sendDjState(clipId, 'finished');
				}
			}
		);
		if (!control) {
			if (djPlayback === entry) {
				djPlayback = null;
				djSpeaking = false;
			}
			return false;
		}
		return true;
	}

	function startDjClipAnnouncement(
		announcement: NonNullable<RoomSnapshot['dj_announcement']>,
		next: RoomSnapshot
	) {
		const clipId = announcement.id;
		const format = announcement.audio_format === 'mp3' ? 'mp3' : 'wav';
		const phase = next.phase;
		stopDjPlayback();
		const token = djPlayToken;
		void (async () => {
			try {
				const blob = await api.downloadDjClip(code, tvToken, clipId, format);
				if (token !== djPlayToken) return;
				const current = room;
				if (
					!current ||
					!current.settings.ai_dj_enabled ||
					current.phase !== phase ||
					current.dj_announcement?.id !== clipId
				) {
					return;
				}
				if (!soundUnlocked || current.muted || status !== 'open') {
					sendDjState(clipId, 'finished');
					return;
				}
				const url = URL.createObjectURL(blob);
				const audio = new Audio(url);
				audio.preload = 'auto';
				audio.volume = tvMuted ? 0 : 1;
				let cleaned = false;
				const cleanup = () => {
					if (cleaned) return;
					cleaned = true;
					audio.onplaying = null;
					audio.onended = null;
					audio.onerror = null;
					try {
						audio.pause();
					} catch {
						// ignore
					}
					try {
						URL.revokeObjectURL(url);
					} catch {
						// ignore
					}
				};
				const entry = {
					clipId,
					started: false,
					stop: () => cleanup()
				};
				const finish = () => {
					if (djPlayback !== entry) {
						cleanup();
						return;
					}
					djPlayback = null;
					djSpeaking = false;
					cleanup();
					sendDjState(clipId, 'finished');
				};
				audio.onplaying = () => {
					if (djPlayback !== entry || entry.started) return;
					entry.started = true;
					djSpeaking = true;
					sendDjState(clipId, 'started');
				};
				audio.onended = finish;
				audio.onerror = finish;
				djPlayback = entry;
				try {
					await audio.play();
				} catch {
					if (djPlayback === entry) {
						djPlayback = null;
						djSpeaking = false;
						cleanup();
						sendDjState(clipId, 'finished');
					} else {
						cleanup();
					}
				}
			} catch {
				if (token === djPlayToken) sendDjState(clipId, 'finished');
			}
		})();
	}

	function stopPlayback(keepDj = false) {
		playRequestToken += 1;
		pendingIframePlay = null;
		pendingPauseAfterLoad = false;
		currentVideoId = null;
		loadedIframeVideoId = null;
		errorSentFor = null;
		endedSentFor = null;
		stopProgress();
		cancelPreload();
		pendingDirectPlay = null;
		preloadFailedVideoId = null;
		if (directPlayer) directPlayer.stop();
		activeResolverSource = null;
		activeResolverRelayed = false;
		requestMaxHeight = preferredMaxHeight;
		playbackAttemptVideoId = null;
		iframeTrackerVideoId = null;
		iframeTrackedPositionMs = 0;
		iframeExpectedDurationMs = 0;
		directRetryStep = 0;
		iframeRetryUsedFor = null;
		relayRetryAttemptedFor = null;
		browserRetryUsedFor = null;
		browser720RetryUsedFor = null;
		forceIframeFor = null;
		engine = null;
		if (player && playerReady) {
			try {
				player.stopVideo();
			} catch {
				// ignore
			}
		}
		countdownHold = false;
		clearCountdownExit();
		if (!keepDj) stopDjPlayback();
	}

	function stateName(raw: number): string {
		switch (raw) {
			case 1:
				return 'PLAYING';
			case 2:
				return 'PAUSED';
			case 3:
				return 'LOADING';
			case 0:
				return 'ENDED';
			case 5:
			case -1:
				return 'LOADING';
			default:
				return 'IDLE';
		}
	}

	function onPlayerState(state: number) {
		if (engine !== 'iframe' || !currentVideoId) return;
		if (pendingPauseAfterLoad && (state === 1 || state === 2)) {
			pendingPauseAfterLoad = false;
			try {
				player.pauseVideo();
			} catch {
				// ignore
			}
			reportState('PAUSED');
			return;
		}
		if (state === 0) {
			if (endedSentFor !== currentVideoId) {
				endedSentFor = currentVideoId;
				stopProgress();
				socket?.send({ type: 'ended', video_id: currentVideoId });
			}
			return;
		}
		if (state === 1) {
			suppressIframeCaptions();
			notePlaybackPlaying();
			reportState('PLAYING');
		} else if (state === 2) reportState('PAUSED');
		else if (state === 3 || state === 5 || state === -1) reportState('LOADING');
	}

	function reportState(override?: string) {
		if (!currentVideoId) return;
		let positionMs = 0;
		let durationMs = 0;
		let state = override ?? 'IDLE';
		if (engine === 'direct') {
			if (!directPlayer) return;
			positionMs = directPlayer.getPositionMs();
			durationMs = directPlayer.getDurationMs();
			state = override ?? directPlayer.getState();
		} else if (engine === 'iframe') {
			if (!player || !playerReady) {
				if (!override) return;
				state = override;
			} else {
				try {
					const rawState = Number(player.getPlayerState?.() ?? -1);
					state = override ?? stateName(rawState);
					const rawTime = Number(player.getCurrentTime?.() ?? 0);
					const rawDuration = Number(player.getDuration?.() ?? 0);
					const rawPositionMs = Number.isFinite(rawTime)
						? Math.max(0, Math.round(rawTime * 1000))
						: 0;
					const rawDurationMs =
						Number.isFinite(rawDuration) && rawDuration > 0
							? Math.round(rawDuration * 1000)
							: 0;
					if (iframeTrackerVideoId !== currentVideoId) {
						iframeTrackerVideoId = currentVideoId;
						iframeTrackedPositionMs = 0;
						iframeExpectedDurationMs =
							room?.playback_duration_ms && room.playback_duration_ms > 0
								? room.playback_duration_ms
								: Math.max(0, Math.round((room?.now_playing?.duration_seconds ?? 0) * 1000));
					}
					const expectedDuration =
						iframeExpectedDurationMs ||
						(room?.playback_duration_ms && room.playback_duration_ms > 0
							? room.playback_duration_ms
							: 0);
					// During YouTube ads, getDuration() reflects the ad length and
					// getCurrentTime() can jump/restart. Hold the last stable
					// content position/duration so the top timer doesn't glitch.
					const looksLikeAd =
						rawDurationMs > 0 &&
						expectedDuration > 5000 &&
						Math.abs(rawDurationMs - expectedDuration) > Math.max(5000, expectedDuration * 0.25);
					if (looksLikeAd) {
						positionMs = iframeTrackedPositionMs;
						durationMs = expectedDuration;
					} else {
						if (rawDurationMs > 0 && iframeExpectedDurationMs <= 0) {
							iframeExpectedDurationMs = rawDurationMs;
						}
						durationMs = expectedDuration || rawDurationMs;
						if (durationMs > 0 && rawPositionMs > durationMs) {
							positionMs = durationMs;
						} else if (
							iframeTrackedPositionMs > 0 &&
							rawPositionMs + 250 < iframeTrackedPositionMs
						) {
							positionMs = iframeTrackedPositionMs;
						} else {
							positionMs = rawPositionMs;
						}
						if (state === 'PLAYING' || state === 'PAUSED') {
							iframeTrackedPositionMs = positionMs;
						}
					}
				} catch {
					// ignore
				}
			}
		} else {
			return;
		}
		socket?.send({
			type: 'player_state',
			video_id: currentVideoId,
			state,
			position_ms: positionMs,
			duration_ms: durationMs
		});
	}

	function monitorDirectEnd(): boolean {
		if (!directPlayer || !currentVideoId || engine !== 'direct') return false;
		if (currentPhase !== 'PLAYBACK') return false;
		if (room?.playback === 'PAUSED' || !directPlayer.hasStartedPlayback()) return false;
		const positionMs = directPlayer.getPositionMs();
		const durationMs = directPlayer.getDurationMs();
		if (durationMs > 0 && positionMs >= durationMs - 350) {
			handleDirectEnded(currentVideoId);
			return true;
		}
		return false;
	}

	function startProgress() {
		stopProgress();
		progressTimer = setInterval(() => {
			if (!currentVideoId) return;
			if (currentPhase !== 'PLAYBACK') {
				stopProgress();
				return;
			}
			if (engine === 'direct') {
				if (!directPlayer) return;
				if (monitorDirectEnd()) return;
				reportState();
				return;
			}
			if (engine !== 'iframe' || !player || !playerReady) return;
			let raw = -1;
			try {
				raw = Number(player.getPlayerState?.() ?? -1);
			} catch {
				return;
			}
			if (raw === 0) return;
			reportState();
		}, 1000);
	}

	function stopProgress() {
		if (progressTimer !== null) {
			clearInterval(progressTimer);
			progressTimer = null;
		}
	}

	function syncDisplayClock(next: RoomSnapshot) {
		if (next.phase !== 'PLAYBACK') {
			displayPositionMs = 0;
			displayDurationMs = 0;
			clockAnchorPositionMs = 0;
			clockAnchorAt = 0;
			clockDurationMs = 0;
			clockIsPlaying = false;
			clockLastSnapshotPositionMs = -1;
			clockLastPlaybackState = '';
			clockUnchangedSince = null;
			return;
		}
		const now = performance.now();
		const duration = Math.max(0, next.playback_duration_ms || 0);
		const pos = Math.max(0, next.playback_position_ms || 0);
		if (duration > 0) displayDurationMs = duration;
		clockDurationMs = duration || displayDurationMs;
		const state = next.playback || '';
		const positionChanged = pos !== clockLastSnapshotPositionMs;
		const stateChanged = state !== clockLastPlaybackState;

		if (clockLastSnapshotPositionMs < 0 || Math.abs(pos - displayPositionMs) > 1500) {
			displayPositionMs = pos;
		}
		if (positionChanged || stateChanged || clockLastSnapshotPositionMs < 0) {
			if (clockLastSnapshotPositionMs < 0 || positionChanged) {
				clockAnchorPositionMs = pos;
				clockAnchorAt = now;
				clockLastSnapshotPositionMs = pos;
				clockUnchangedSince = null;
			}
			if (state === 'PLAYING') {
				clockIsPlaying = true;
				if (stateChanged) {
					clockAnchorPositionMs = pos;
					clockAnchorAt = now;
					clockUnchangedSince = null;
				}
			} else {
				clockIsPlaying = false;
				clockAnchorPositionMs = pos;
				clockAnchorAt = now;
				displayPositionMs = pos;
			}
			clockLastPlaybackState = state;
			return;
		}

		if (state === 'PLAYING') {
			if (clockUnchangedSince === null) {
				clockUnchangedSince = now;
			} else if (now - clockUnchangedSince > 1200) {
				clockIsPlaying = false;
				clockAnchorPositionMs = pos;
				clockAnchorAt = now;
				displayPositionMs = pos;
			}
		} else if (state !== 'PAUSED') {
			clockIsPlaying = false;
			clockAnchorPositionMs = pos;
			clockAnchorAt = now;
			displayPositionMs = pos;
		}
	}

	function recordEmbeddableSnapshot(next: RoomSnapshot) {
		const items = next.now_playing ? [next.now_playing, ...next.queue] : next.queue;
		for (const item of items) {
			if (typeof item.embeddable === 'boolean') {
				embeddableByVideo.set(item.video_id, item.embeddable);
			}
		}
	}

	function schedulePrefetch(videoId: string) {
		if (!videoId || !tvToken) return;
		const now = Date.now();
		if (now - (prefetchedAt.get(videoId) ?? 0) < PREFETCH_TTL_MS) return;
		prefetchedAt.set(videoId, now);
		void api.prefetchVideo(code, tvToken, videoId).catch(() => {});
	}

	function scheduleBrowserPrefetch(videoId: string) {
		if (!videoId || directPlaybackEnabled || !browserResolverEnabled) return;
		const now = Date.now();
		if (now - (browserPrefetchedAt.get(videoId) ?? 0) < PREFETCH_TTL_MS) return;
		browserPrefetchedAt.set(videoId, now);
		void resolvePublicStreams(videoId, { maxHeight: preferredMaxHeight }).catch(() => {});
	}

	function clearNextPrefetchTimer() {
		if (nextPrefetchTimer !== null) clearTimeout(nextPrefetchTimer);
		nextPrefetchTimer = null;
		nextPrefetchVideoId = null;
	}

	function fireNextPrefetch(videoId: string) {
		if (!room || !tvToken) return;
		const item = room.queue[0];
		if (!item || item.video_id !== videoId) return;
		const known = item.embeddable ?? embeddableByVideo.get(videoId);
		const adFreePreferred = room.settings.ad_free === true;
		if (!adFreePreferred && known === true) return;
		schedulePrefetch(videoId);
		if (known === false || adFreePreferred) scheduleBrowserPrefetch(videoId);
	}

	function scheduleDebouncedNextPrefetch(videoId: string) {
		if (!videoId || !tvToken) return;
		if (nextPrefetchTimer !== null) clearTimeout(nextPrefetchTimer);
		nextPrefetchVideoId = videoId;
		nextPrefetchTimer = setTimeout(() => {
			nextPrefetchTimer = null;
			const target = nextPrefetchVideoId;
			nextPrefetchVideoId = null;
			if (target === videoId) fireNextPrefetch(videoId);
		}, PREFETCH_DEBOUNCE_MS);
	}

	async function checkEmbeddableFor(videoId: string) {
		if (!videoId || !tvToken) return;
		if (embeddableByVideo.has(videoId) || pendingEmbeddable.has(videoId)) return;
		pendingEmbeddable.add(videoId);
		try {
			const value = await api.checkEmbeddable(code, tvToken, videoId);
			if (value !== null) embeddableByVideo.set(videoId, value);
			if (
				value === false &&
				room &&
				(room.phase === 'INTRO' || room.phase === 'NEXT') &&
				room.now_playing?.video_id === videoId
			) {
				maybePreloadCountdown(room);
			}
		} catch {
			// Probe failures keep the normal iframe-first flow.
		} finally {
			pendingEmbeddable.delete(videoId);
		}
	}

	function maybeSchedulePrefetch(next: RoomSnapshot) {
		if (!next || !tvToken) return;
		recordEmbeddableSnapshot(next);
		const currentId = next.now_playing?.video_id ?? null;
		if (currentId && currentId !== trackedNowPlayingId) {
			trackedNowPlayingId = currentId;
			if (!embeddableByVideo.has(currentId)) void checkEmbeddableFor(currentId);
		}
		const nextItem = next.queue[0];
		if (nextItem) {
			const adFreePreferred = next.settings.ad_free === true;
			const nextKnown = nextItem.embeddable ?? embeddableByVideo.get(nextItem.video_id);
			if (!adFreePreferred && nextKnown === true) {
				clearNextPrefetchTimer();
			} else {
				scheduleDebouncedNextPrefetch(nextItem.video_id);
			}
		} else {
			clearNextPrefetchTimer();
		}
	}

	function updateDisplayClock() {
		if (!room || room.phase !== 'PLAYBACK') return;
		if (!clockIsPlaying) return;
		const duration = clockDurationMs || displayDurationMs;
		let estimated = clockAnchorPositionMs + (performance.now() - clockAnchorAt);
		if (duration > 0) estimated = Math.min(estimated, duration);
		estimated = Math.max(0, Math.round(estimated));
		// Keep small report jitter from stepping the visible timer backwards.
		if (estimated >= displayPositionMs || displayPositionMs - estimated > 1200) {
			displayPositionMs = estimated;
		}
	}

	function sendPlayerError(message: string) {
		if (!currentVideoId || errorSentFor === currentVideoId) return;
		errorSentFor = currentVideoId;
		stopProgress();
		socket?.send({
			type: 'player_error',
			video_id: currentVideoId,
			message
		});
	}

	function onPlayerError(codeValue: number) {
		if (engine !== 'iframe' || !currentVideoId) return;
		if (errorSentFor === currentVideoId) return;
		clearCountdownPlayTimer();
		const videoId = currentVideoId;
		const errorCode = Number(codeValue);
		const embedBlocked = errorCode === 101 || errorCode === 150;
		if (embedBlocked && browserResolverEnabled && iframeRetryUsedFor !== videoId) {
			iframeRetryUsedFor = videoId;
			directRetryStep = 0;
			relayRetryAttemptedFor = null;
			browserRetryUsedFor = null;
			browser720RetryUsedFor = null;
			const token = ++playRequestToken;
			pendingIframePlay = null;
			pendingPauseAfterLoad = false;
			stopProgress();
			if (directPlayer) directPlayer.stop();
			if (player && playerReady) {
				try {
					player.stopVideo();
				} catch {
					// ignore
				}
			}
			void resolveAndPlayDirect(token, videoId, 0, false, {
				force: true,
				skipServer: false,
				preferRelay: false,
				allowIframeFallback: false
			});
			return;
		}
		sendPlayerError(youtubeErrorMessage(errorCode));
	}

	function handleDirectState(state: DirectPlaybackState) {
		if (engine !== 'direct' || !currentVideoId) return;
		if (state === 'PLAYING') {
			directFailureCount = 0;
			notePlaybackPlaying();
		}
		reportState(state);
	}

	function handleDirectEnded(videoId: string) {
		if (engine !== 'direct' || currentVideoId !== videoId) return;
		if (endedSentFor === videoId) return;
		endedSentFor = videoId;
		stopProgress();
		socket?.send({ type: 'ended', video_id: videoId });
	}

	function handleDirectError(videoId: string, message: string) {
		if (engine !== 'direct' || currentVideoId !== videoId) return;
		clearCountdownPlayTimer();
		const positionMs = directPlayer?.getPositionMs() ?? 0;
		if (activeResolverSource === 'server') noteDirectFailure();
		if (directPlayer) {
			try {
				directPlayer.stop();
			} catch {
				// ignore
			}
		}

		// A relayed result may be a direct googlevideo URL; retry the same
		// quality through the browser resolver (Invidious proxy streams) first.
		if (
			browserResolverEnabled &&
			activeResolverRelayed &&
			browserRetryUsedFor !== videoId
		) {
			browserRetryUsedFor = videoId;
			const token = ++playRequestToken;
			void resolveAndPlayDirect(token, videoId, positionMs, false, {
				force: true,
				skipServer: true,
				maxHeight: requestMaxHeight,
				preferRelay: false,
				allowIframeFallback: iframeRetryUsedFor !== videoId
			});
			return;
		}

		if (
			browserResolverEnabled &&
			publicRelayEnabled &&
			Boolean(tvToken) &&
			!activeResolverRelayed &&
			relayRetryAttemptedFor !== videoId
		) {
			relayRetryAttemptedFor = videoId;
			const token = ++playRequestToken;
			void resolveAndPlayDirect(token, videoId, positionMs, false, {
				force: true,
				skipServer: true,
				maxHeight: requestMaxHeight,
				preferRelay: true,
				allowIframeFallback: iframeRetryUsedFor !== videoId
			});
			return;
		}
		if (browserResolverEnabled && directRetryStep < RETRY_MAX_HEIGHTS.length) {
			const maxHeight = RETRY_MAX_HEIGHTS[directRetryStep];
			directRetryStep += 1;
			const token = ++playRequestToken;
			void resolveAndPlayDirect(token, videoId, positionMs, false, {
				force: true,
				skipServer: true,
				maxHeight,
				preferRelay: publicRelayEnabled && Boolean(tvToken),
				allowIframeFallback: iframeRetryUsedFor !== videoId
			});
			return;
		}
		if (
			browserResolverEnabled &&
			activeResolverRelayed &&
			browser720RetryUsedFor !== videoId
		) {
			browser720RetryUsedFor = videoId;
			const token = ++playRequestToken;
			void resolveAndPlayDirect(token, videoId, positionMs, false, {
				force: true,
				skipServer: true,
				maxHeight: RETRY_MAX_HEIGHTS[0],
				preferRelay: false,
				allowIframeFallback: iframeRetryUsedFor !== videoId
			});
			return;
		}
		if (iframeRetryUsedFor === videoId) {
			sendPlayerError(message ? `Could not play this video (${message})` : 'Could not play this video');
			return;
		}
		fallbackToIframe(videoId, positionMs, false);
	}

	function showLocalNotice(message: string, durationMs = 6000) {
		localNotice = message;
		if (localNoticeTimer) clearTimeout(localNoticeTimer);
		localNoticeTimer = setTimeout(() => (localNotice = ''), durationMs);
	}

	function pushActivity(message: WsMessage) {
		const event = parseActivity(message);
		if (!event) return;
		const next = [...activityToasts, event];
		while (next.length > 3) {
			const dropped = next.shift();
			if (dropped) {
				const timer = activityTimers.get(dropped.id);
				if (timer) clearTimeout(timer);
				activityTimers.delete(dropped.id);
			}
		}
		activityToasts = next;
		const timer = setTimeout(() => dismissActivity(event.id), 4000);
		activityTimers.set(event.id, timer);
	}

	function dismissActivity(id: string) {
		const timer = activityTimers.get(id);
		if (timer) clearTimeout(timer);
		activityTimers.delete(id);
		activityToasts = activityToasts.filter((item) => item.id !== id);
	}

	function clearActivityToasts() {
		for (const timer of activityTimers.values()) clearTimeout(timer);
		activityTimers.clear();
		activityToasts = [];
	}

	function unlockSound() {
		soundUnlocked = true;
		resumeSpeechSynthesis();
		unlockScoreSounds();
		preloadScoreSounds();
		if (room) syncDjAnnouncement(room);
		if (currentPhase === 'SCORE') {
			void playScoreSounds(
				room?.settings.ai_dj_enabled ? AI_DJ_SCORE_VOLUME_SCALE : 1
			);
			return;
		}
		if (currentPhase !== 'PLAYBACK') return;
		if (engine === 'direct' && directPlayer) {
			directPlayer.unlock();
			return;
		}
		if (engine === 'iframe' && player && playerReady && currentVideoId) {
			try {
				player.playVideo();
			} catch {
				// ignore
			}
		}
	}

	async function copyCode() {
		if (await copyText(code)) {
			copiedCode = true;
			setTimeout(() => (copiedCode = false), 1500);
		}
	}

	function scoreBadge(value: number): string {
		if (value >= 95) return 'PERFECT BIRIT!';
		if (value >= 85) return 'SUPERSTAR!';
		if (value >= 55) return 'NICE ONE!';
		return 'KEEP SINGING!';
	}

	function fastOutSlowIn(progress: number): number {
		let low = 0;
		let high = 1;
		let solved = progress;
		for (let step = 0; step < 6; step += 1) {
			solved = (low + high) / 2;
			const x = 3 * (1 - solved) * (1 - solved) * solved * 0.4 + 3 * (1 - solved) * solved * solved * 0.2 + solved ** 3;
			if (x < progress) low = solved;
			else high = solved;
		}
		const s = (low + high) / 2;
		return 3 * (1 - s) * s * s + s ** 3;
	}

	function clearScoreEffects() {
		for (const timer of scoreTimers) clearTimeout(timer);
		scoreTimers = [];
		if (scoreRaf !== null) {
			cancelAnimationFrame(scoreRaf);
			scoreRaf = null;
		}
	}

	function startScoreEffects(finalScore: number, _songKey: string) {
		clearScoreEffects();
		const reduced =
			typeof window !== 'undefined' &&
			window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		if (reduced) {
			displayScore = finalScore;
			starsRevealed = 3;
			showScoreBadge = true;
			return;
		}

		displayScore = 0;
		starsRevealed = 0;
		showScoreBadge = false;

		[200, 500, 800].forEach((delay, index) => {
			scoreTimers.push(
				setTimeout(() => {
					starsRevealed = index + 1;
				}, delay)
			);
		});

		scoreTimers.push(
			setTimeout(() => {
				const started = performance.now();
				const duration = 1500;
				const tick = (now: number) => {
					const progress = Math.min(1, (now - started) / duration);
					displayScore = Math.round(finalScore * fastOutSlowIn(progress));
					if (progress < 1) {
						scoreRaf = requestAnimationFrame(tick);
					} else {
						displayScore = finalScore;
						scoreRaf = null;
					}
				};
				scoreRaf = requestAnimationFrame(tick);
			}, 500)
		);

		scoreTimers.push(
			setTimeout(() => {
				showScoreBadge = true;
			}, 2200)
		);
	}
</script>

<svelte:head><title>{code} · CroonQueue TV</title></svelte:head>

<div class="tv-page" class:idle={!room || showWaiting} class:end-panel-open={showEndPanel}>
	<div class="tv-player-layer" class:engine-hidden={!showIframeLayer}>
		<div id="yt-player"></div>
		<div class="tv-iframe-shield" aria-hidden="true"></div>
	</div>
	<div class="tv-direct-layer" class:active={showDirectLayer}>
		<div id="direct-player"></div>
	</div>
	{#if showPlayback && engine === 'direct' && room?.playback === 'LOADING'}
		<div class="tv-buffering" role="status">
			<span class="spinner"></span>
			<span>Buffering…</span>
		</div>
	{/if}

	{#if room && (showIntro || showScore)}
		<div
			class="tv-overlay"
			class:score-overlay={showScore}
			class:countdown-exiting={showCountdownExit}
		>
			{#if showScore}
				<div class="tv-score-stage">
					<div class="tv-score-topbar">
						<a class="tv-score-brand" href="/" aria-label="CroonQueue home">
							<img src="/app-mark.png" alt="" />
							<span>CroonQueue</span>
						</a>
						<div class="tv-score-heading">
							<span class="tv-score-line"></span>
							<span>Song completed</span>
							<span class="tv-score-line"></span>
						</div>
						<span class="tv-score-room">Room {room.code} · {room.guest_count}/{room.max_guests}</span>
					</div>

					<div class="tv-score-main">
						<div class="tv-score-singer">
							<Icon name="mic" size={17} />
							<span>{room.now_playing?.added_by ?? 'Singer'}</span>
						</div>
						<div class="tv-song-title tv-score-title">
							<Marquee text={room.now_playing?.title ?? ''} speed={65} />
						</div>
						<div class="tv-score-channel">{room.now_playing?.channel ?? ''}</div>

						<div class="tv-score-stars" aria-label={`${room.score_stars ?? 0} out of 3 stars`}>
							{#each [0, 1, 2] as index (index)}
								{@const filled = index < (room.score_stars ?? 0)}
								<span
									class="tv-score-star"
									class:filled
									class:middle={index === 1}
									class:shown={starsRevealed > index}
								>
									<svg viewBox="0 0 100 100" aria-hidden="true">
										{#if filled}
											<defs>
												<linearGradient
													id={`score-star-gold-${index}`}
													x1="0"
													y1="0"
													x2="1"
													y2="1"
												>
													<stop offset="0" stop-color="#FFE27A" />
													<stop offset="1" stop-color="#F0A030" />
												</linearGradient>
											</defs>
											<path
												d="M50 4 62 36 96 38 69 59 79 93 50 74 21 93 31 59 4 38 38 36Z"
												fill={`url(#score-star-gold-${index})`}
												stroke="#F7B84A"
												stroke-width="2.2"
												stroke-linejoin="round"
											/>
											<path d="M50 16 58 38 50 52 42 38Z" fill="#FF7FC0" opacity="0.85" />
											<path d="M50 52 69 59 79 85 50 70Z" fill="#E0489A" opacity="0.6" />
											<path d="M50 52 31 59 21 85 50 70Z" fill="#FF8ED0" opacity="0.7" />
										{:else}
											<path
												d="M50 4 62 36 96 38 69 59 79 93 50 74 21 93 31 59 4 38 38 36Z"
												fill="rgba(255, 255, 255, 0.14)"
											/>
										{/if}
									</svg>
								</span>
							{/each}
						</div>

						<div class="tv-score-number">{displayScore}</div>
						<div class="tv-score-badge" class:shown={showScoreBadge}>
							{scoreBadge(room.score ?? 0)}
						</div>
						<div class="tv-score-next small muted" class:judging={room.settings.ai_dj_enabled && djSpeaking}>
							{room.settings.ai_dj_enabled && djSpeaking
								? 'DJ is judging…'
								: `Next singer in ${room.countdown_seconds}s`}
						</div>
					</div>
				</div>
				<ConfettiBurst
					hold={Boolean(room?.countdown_waiting_for_dj) || djSpeaking}
				/>
			{:else}
				<div class="tv-overlay-content">
					<div class="tv-stage-card">
						<div class="tv-stage-head">
							<div class="tv-stage-singer">
								<img class="tv-stage-mic" src="/requester-mic.svg" alt="" />
								<span>
									{showCountdownHold || showCountdownExit
										? heldCountdownLabel
										: room.phase === 'INTRO'
											? 'First singer'
											: 'Next singer'}
								</span>
								<strong>{room.now_playing?.added_by ?? 'Singer'}</strong>
							</div>
							{#if room.countdown_paused}
								<span class="pill yellow">Countdown paused</span>
							{/if}
						</div>
						<div class="tv-stage-grid">
							<div class="tv-stage-media">
								{#if room.now_playing?.thumbnail_url}
									<img class="tv-thumb-big" src={room.now_playing.thumbnail_url} alt="" />
								{/if}
							</div>
							<div class="tv-stage-info">
								<div
									class="tv-countdown-wrap"
									class:paused={room.countdown_paused}
									class:starting={showCountdownHold}
								>
									{#if countdownDjSpeaking}
										<div class="tv-countdown-dj" aria-label="DJ speaking">
											<span class="tv-countdown-dj-title">DJ</span>
											<span class="tv-countdown-dj-label">SPEAKING…</span>
										</div>
									{:else}
										<svg class="tv-countdown-svg" viewBox="0 0 120 120" aria-hidden="true">
											<defs>
												<linearGradient
													id="tv-countdown-gradient"
													x1="0"
													y1="0"
													x2="1"
													y2="1"
												>
													<stop offset="0%" stop-color="#ff4fa3" />
													<stop offset="55%" stop-color="#8b5cf6" />
													<stop offset="100%" stop-color="#31d9f5" />
												</linearGradient>
											</defs>
											<circle class="tv-countdown-track" cx="60" cy="60" r="54" />
											<circle
												class="tv-countdown-progress"
												cx="60"
												cy="60"
												r="54"
												style={`stroke-dashoffset: ${countdownOffset}px`}
											/>
										</svg>
										{#key room.countdown_seconds}
											<span class="tv-countdown-number">{room.countdown_seconds}</span>
										{/key}
										<span class="tv-countdown-label">
											{showCountdownHold || showCountdownExit ? 'starting' : 'seconds'}
										</span>
									{/if}
								</div>
								<div class="tv-song-title">
									<Marquee text={room.now_playing?.title ?? ''} speed={65} />
								</div>
								<div class="small muted">
									{room.now_playing?.channel ?? ''}
								</div>
							</div>
						</div>
					</div>
				</div>
			{/if}
		</div>
	{/if}

	{#if showPlayback && room}
		<div class="tv-room-chip" aria-label={`Room ${room.code}`}>
			<span class="tv-room-label">Room</span>
			<span class="tv-room-code">{room.code}</span>
		</div>
		<div class="tv-topbar" class:hud-hidden={!hudVisible}>
			<div class="tv-now-meta">
				<div class="song-name">
					<Marquee text={room.now_playing?.title ?? ''} speed={55} />
				</div>
				<div class="tiny muted">
					{room.now_playing?.added_by ? `Queued by ${room.now_playing.added_by}` : ''}
				</div>
			</div>
			<div class="tv-progress-wrap">
				<div class="tv-progress-times">
					<span>{formatMs(shownPositionMs)}</span>
					<span class="muted">/ {formatMs(shownDurationMs)}</span>
				</div>
				<div class="progress tv-progress">
					<div class="progress-bar" style={`width: ${progressPercent}%`}></div>
				</div>
			</div>
		</div>

		{#if showEndPanel}
			<aside class="tv-upnext" class:join-panel={room.queue.length === 0}>
				{#if room.queue.length > 0}
					<div class="eyebrow">Up next</div>
					<div class="tv-upnext-turns">
						{#each upNextQueueTurns.turns as turn (turn.turnNumber)}
							{#if turn.hasHeader}
								<div class="tv-turn-group-head">
									<span class="turn-chip">
										{turn.singer}
										<span class="turn-count">×{turn.count}</span>
									</span>
									<span class="tiny muted">Turn {turn.turnNumber}</span>
								</div>
							{/if}
							<div class="tv-upnext-list">
								{#each turn.items as entry (entry.item.id)}
									<div class="tv-upnext-item">
										<img src={entry.item.thumbnail_url} alt="" />
										<div class="name"><Marquee text={entry.item.title} speed={30} /></div>
									</div>
								{/each}
							</div>
						{/each}
					</div>
					{#if upNextQueueTurns.hiddenCount > 0}
						<div class="tiny muted">+{upNextQueueTurns.hiddenCount} more in the queue</div>
					{/if}
				{:else}
					<div class="eyebrow">Keep the party going</div>
					{#if room.settings.qr_visible}
						<div class="qr-frame">
							<img src={`/api/rooms/${code}/qr.svg`} alt={`QR code to join room ${code}`} />
						</div>
						<div class="tv-upnext-scan">
							<div class="strong">Scan to join</div>
							<div class="tiny muted">Add the next song before this one ends</div>
						</div>
					{:else}
						<div class="tv-upnext-scan">
							<div class="eyebrow">Room code</div>
							<div class="tv-upnext-code">{room.code}</div>
							<div class="tiny muted">{joinLink}</div>
							<div class="strong">Join before this song ends</div>
						</div>
					{/if}
				{/if}
			</aside>
		{/if}

		<div
			class="tv-controls"
			class:hud-hidden={!hudVisible}
			role="group"
			aria-label="Player controls"
			onpointerenter={handleHudPointerEnter}
			onpointerleave={handleHudPointerLeave}
			onfocusin={handleHudFocusIn}
			onfocusout={handleHudFocusOut}
		>
			{#if room.playback === 'PAUSED'}
				<button
					type="button"
					class="tv-control-btn primary"
					onclick={() => runPlayerCommand('play')}
					disabled={tvBusy}
					aria-label="Play"
				>
					<Icon name="play" size={17} />
					<span>Play</span>
				</button>
			{:else}
				<button
					type="button"
					class="tv-control-btn primary"
					onclick={() => runPlayerCommand('pause')}
					disabled={tvBusy}
					aria-label="Pause"
				>
					<Icon name="pause" size={17} />
					<span>Pause</span>
				</button>
			{/if}
			<button
				type="button"
				class="tv-control-btn"
				onclick={() => runPlayerCommand('skip')}
				disabled={tvBusy}
				aria-label="Skip song"
			>
				<Icon name="skip" size={17} />
				<span>Skip</span>
			</button>
			<button
				type="button"
				class="tv-control-btn danger"
				onclick={() => runPlayerCommand('stop')}
				disabled={tvBusy}
				aria-label="Stop"
			>
				<Icon name="stop" size={15} />
				<span>Stop</span>
			</button>
		</div>
	{/if}

	{#if !fatal && (!room || showWaiting)}
		<div class="tv-waiting">
			{#if !room}
				<div class="card empty">
					{#if status === 'connecting'}<span class="spinner"></span> Connecting to room…{:else}
						Waiting for room…
					{/if}
				</div>
			{:else}
				<div class="tv-waiting-inner">
					<div class="stack">
						<div class="row">
							<a class="brand" href="/" aria-label="CroonQueue home" style="font-size: 1.15rem">
								<img src="/app-mark.png" alt="" />
								<span>CroonQueue</span>
							</a>
							<span class="pill pink">Karaoke room</span>
						</div>
						{#if room.queue.length > 0}
							<div class="card tv-queue-ready">
								<div class="tv-queue-ready-head">
									<div class="tv-queue-ready-title">Queue ready</div>
									<span class="pill">{room.queue.length}</span>
								</div>
								<div class="tv-queue-turns">
									{#each waitingQueueTurns.turns as turn (turn.turnNumber)}
										{#if turn.hasHeader}
											<div class="tv-turn-group-head">
												<span class="turn-chip">
													{turn.singer}
													<span class="turn-count">×{turn.count}</span>
												</span>
												<span class="tiny muted">Turn {turn.turnNumber}</span>
											</div>
										{/if}
										<div class="tv-upnext-list">
											{#each turn.items as entry (entry.item.id)}
												<div class="tv-upnext-item">
													<img src={entry.item.thumbnail_url} alt="" />
													<div class="name"><Marquee text={entry.item.title} speed={30} always /></div>
												</div>
											{/each}
										</div>
									{/each}
								</div>
								{#if waitingQueueTurns.hiddenCount > 0}
									<div class="tiny muted">+{waitingQueueTurns.hiddenCount} more in the queue</div>
								{/if}
								<button
									type="button"
									class="btn btn-primary btn-block icon-label"
									style="margin-top: 0.2rem"
									onclick={() => runPlayerCommand('play')}
									disabled={tvBusy || !tvToken}
								>
									<Icon name="play" size={16} /> Play queued songs
								</button>
							</div>
						{:else}
							<div class="tv-title">Scan. Pick a song.<br />Start singing.</div>
						{/if}
						<div class="stack" style="gap: 0.35rem">
							<span class="eyebrow">Room code</span>
							<button class="tv-code code-button" onclick={copyCode} title="Copy room code">
								{copiedCode ? 'COPIED' : room.code}
							</button>
						</div>
						<div class="small muted" style="word-break: break-all">{joinLink}</div>
						<div class="row-wrap">
							<span class="pill"><Icon name="users" size={14} /> {room.guest_count}/{room.max_guests} guests</span>
							{#if room.host_login_enabled === false}
								<span class="pill red"><Icon name="lock" size={14} /> Host login off</span>
							{:else if room.host_connected}
								<span class="pill green"><Icon name="lock" size={14} /> Host panel active</span>
							{:else}
								<span class="pill"><Icon name="lock" size={14} /> Host PIN <strong style="letter-spacing: 0.12em">{hostPin}</strong></span>
							{/if}
							{#if room.settings.joins_locked}
								<span class="pill red"><Icon name="lock" size={13} /> Joins locked</span>
							{/if}
							{#if status !== 'open'}
								<span class="pill yellow">Reconnecting…</span>
							{/if}
						</div>
						{#if room.host_login_enabled === false}
							<div class="small muted">Host panel disabled by admin. TV controls stay available.</div>
						{:else}
							<div class="small muted">
								Host panel: {hostPanelLink}
							</div>
						{/if}
					</div>
					<div class="tv-qr-card">
						{#if room.settings.qr_visible}
							<div class="qr-frame">
								<img src={`/api/rooms/${code}/qr.svg`} alt={`QR code to join room ${code}`} />
							</div>
							<div>
								<div class="strong">Scan to join</div>
								<div class="small muted">Point your phone camera at the QR code</div>
							</div>
						{:else}
							<div class="qr-hidden-box">
								<div class="tv-title" style="font-size: 1.7rem">QR hidden</div>
								<div class="small muted">
									Guests can still join with the room code or link on the left.
								</div>
							</div>
						{/if}
						{#if room.host_login_enabled === false}
							<div class="small muted">
								Admin has disabled host panel login for this room. TV controls remain available.
							</div>
						{:else}
							<div class="small muted">
								Open <strong>{hostPanelLink}</strong> on your phone or laptop for host controls.
							</div>
						{/if}
					</div>
				</div>
			{/if}
		</div>
	{/if}

	{#if visibleNotice && !fatal}
		<div class="tv-toast" role="status">{visibleNotice}</div>
	{/if}

	<ActivityToasts items={activityToasts} />

	{#if !fatal}
		<div class="tv-corner-actions">
			<button
				type="button"
				class="tv-icon-btn"
				class:is-muted={tvMuted}
				onclick={toggleMute}
				aria-label={tvMuted ? 'Unmute' : 'Mute'}
				aria-pressed={tvMuted}
				title={tvMuted ? 'Unmute (M)' : 'Mute (M)'}
			>
				<Icon name={tvMuted ? 'volume-off' : 'volume'} size={18} />
			</button>
			<button
				type="button"
				class="tv-icon-btn"
				onclick={toggleFullscreen}
				aria-label={isFullscreen ? 'Exit full screen' : 'Enter full screen'}
				title={isFullscreen ? 'Exit full screen' : 'Enter full screen'}
			>
				<Icon name={isFullscreen ? 'fullscreen-exit' : 'fullscreen'} size={18} />
			</button>
			{#if room}
				<button
					type="button"
					class="tv-icon-btn"
					onclick={openRoomMenu}
					aria-label="Room options"
					title="Leave or end room"
				>
					<Icon name="logout" size={18} />
				</button>
			{/if}
			{#if !soundUnlocked}
				<button class="btn btn-primary sound-unlock icon-label" onclick={unlockSound}>
					<Icon name="volume" size={17} /> Tap to enable sound
				</button>
			{/if}
		</div>
	{/if}

	<dialog
		bind:this={roomMenuDialog}
		class="tv-room-dialog"
		aria-labelledby="tv-room-dialog-title"
		onclose={() => (roomMenuError = '')}
	>
		<div class="tv-room-dialog-body">
			<div>
				<div class="eyebrow">Room {room?.code ?? ''}</div>
				<h2 id="tv-room-dialog-title">TV room options</h2>
			</div>
			<button type="button" class="btn btn-block icon-label" onclick={leaveTvRoom}>
				<Icon name="logout" size={16} /> Leave TV room
			</button>
			<div class="small muted">
				Stops playback and returns home. The room stays active and you can resume it from the home
				screen.
			</div>
			<button
				type="button"
				class="btn btn-danger btn-block icon-label"
				onclick={confirmEndRoom}
				disabled={endingRoom}
			>
				<Icon name="trash" size={15} /> End room
			</button>
			<div class="small muted">Ends the room for everyone and disconnects guests.</div>
			{#if roomMenuError}
				<div class="error-box" role="alert">{roomMenuError}</div>
			{/if}
			<button type="button" class="btn btn-ghost btn-block" onclick={closeRoomMenu}>Cancel</button>
		</div>
	</dialog>

	{#if fatal}
		<div class="tv-fatal">
			<div class="card stack" style="width: min(460px, 100%); text-align: center">
				<div class="tv-title" style="font-size: 2rem">Room unavailable</div>
				<div class="error-box">{fatal}</div>
				<a class="btn btn-primary btn-block" href="/">Start a new room</a>
			</div>
		</div>
	{/if}
</div>

<ConfirmDialog
	bind:open={endConfirmOpen}
	title="End this room?"
	message={`End room ${code} for everyone? Guests on their phones and the host panel will be disconnected.`}
	confirmLabel="End room"
	cancelLabel="Keep room"
	danger={true}
	onconfirm={endRoom}
/>

<style>
	.tv-room-dialog {
		width: min(24rem, calc(100vw - 2rem));
		padding: 0;
		border: 1px solid rgba(255, 255, 255, 0.16);
		border-radius: 1.3rem;
		background:
			linear-gradient(145deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.045)),
			#140b25;
		color: var(--text);
		box-shadow: 0 28px 80px rgba(0, 0, 0, 0.55);
	}

	.tv-room-dialog::backdrop {
		background: rgba(4, 2, 9, 0.68);
		backdrop-filter: blur(6px);
	}

	.tv-room-dialog-body {
		display: grid;
		gap: 0.65rem;
		padding: 1.25rem;
	}

	.tv-room-dialog-body h2 {
		margin: 0.1rem 0 0;
		font-size: 1.15rem;
	}

	.code-button {
		border: none;
		background: transparent;
		padding: 0;
		text-align: left;
		font-family: inherit;
		cursor: pointer;
	}

	.tv-progress-wrap {
		width: min(340px, 36vw);
		text-align: right;
	}

	.tv-progress {
		margin-top: 0.4rem;
		height: 8px;
	}

	.qr-hidden-box {
		display: flex;
		flex-direction: column;
		gap: 0.4rem;
		align-items: center;
		justify-content: center;
		min-height: 220px;
		padding: 0.5rem;
	}

	.tv-fatal {
		position: absolute;
		inset: 0;
		z-index: 60;
		background: rgba(4, 2, 9, 0.94);
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 1.5rem;
	}

	.tv-overlay.countdown-exiting {
		pointer-events: none;
		animation: countdown-overlay-out 0.43s cubic-bezier(0.22, 1, 0.36, 1) forwards;
	}

	.tv-overlay.countdown-exiting .tv-stage-card {
		animation: countdown-card-out 0.43s cubic-bezier(0.22, 1, 0.36, 1) forwards;
	}

	.tv-countdown-wrap.starting .tv-countdown-label {
		animation: countdown-starting-pulse 1.1s ease-in-out infinite;
	}

	@keyframes countdown-overlay-out {
		from {
			opacity: 1;
		}
		to {
			opacity: 0;
		}
	}

	@keyframes countdown-card-out {
		from {
			opacity: 1;
			transform: scale(1);
		}
		to {
			opacity: 0;
			transform: scale(1.04);
		}
	}

	@keyframes countdown-starting-pulse {
		0%,
		100% {
			opacity: 0.55;
		}
		50% {
			opacity: 1;
		}
	}

	.tv-buffering {
		position: absolute;
		left: 50%;
		top: 50%;
		transform: translate(-50%, -50%);
		z-index: 22;
		display: inline-flex;
		align-items: center;
		gap: 0.55rem;
		padding: 0.65rem 1rem;
		border-radius: 999px;
		background: rgba(8, 4, 17, 0.9);
		border: 1px solid rgba(255, 255, 255, 0.16);
		color: #fff;
		font-size: 0.9rem;
		font-weight: 700;
		box-shadow: 0 16px 40px rgba(0, 0, 0, 0.5);
		pointer-events: none;
	}

	.tv-queue-ready {
		display: flex;
		flex-direction: column;
		gap: 0.55rem;
		padding: 1rem 1.1rem;
		border-color: rgba(49, 217, 245, 0.22);
		background:
			linear-gradient(145deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.035)),
			rgba(9, 4, 18, 0.55);
	}

	.tv-queue-ready-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.tv-queue-ready-title {
		font-size: clamp(1.7rem, 3.2vw, 2.5rem);
		font-weight: 850;
		letter-spacing: -0.03em;
		line-height: 1.05;
	}

	.tv-queue-ready .tv-upnext-list {
		gap: 0.45rem;
	}

	.tv-queue-ready .tv-upnext-item {
		font-size: 0.95rem;
	}

	.tv-queue-ready .tv-upnext-item img {
		width: 4.4rem;
		height: 2.5rem;
		border-radius: 0.45rem;
	}

	@media (prefers-reduced-motion: reduce) {
		.tv-overlay.countdown-exiting,
		.tv-overlay.countdown-exiting .tv-stage-card,
		.tv-countdown-wrap.starting .tv-countdown-label {
			animation: none;
		}
	}
</style>
