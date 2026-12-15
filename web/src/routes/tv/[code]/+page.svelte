<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import { DirectPlayer, type DirectPlaybackState } from '#lib/directPlayer';
	import { copyText, formatMs } from '#lib/format';
	import { resolveInvidiousStreams } from '#lib/invidious';
	import { getTvToken } from '#lib/session';
	import type { RoomSnapshot, WsMessage } from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';
	import { loadYouTubeApi, youtubeErrorMessage } from '#lib/youtube';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let room = $state<RoomSnapshot | null>(null);
	let hostPin = $state('');
	let joinUrl = $state('');
	let fatal = $state('');
	let status = $state<SocketStatus>('connecting');
	let soundUnlocked = $state(false);
	let localNotice = $state('');
	let copiedCode = $state(false);
	let playerReady = $state(false);
	let engine = $state<'iframe' | 'direct' | null>(null);
	let directPlaybackEnabled = $state(true);
	let browserResolverEnabled = $state(true);
	let hudVisible = $state(true);
	let hudTimer: ReturnType<typeof setTimeout> | null = null;
	let tvBusy = $state(false);
	let isFullscreen = $state(false);

	let tvToken = '';
	let socket: RoomSocket | null = null;
	let player: any = null;
	let playerInitializing = false;
	let pendingIframePlay: {
		videoId: string;
		positionMs: number;
		resume: boolean;
		paused: boolean;
	} | null = null;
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
	let browserResolverFailureCount = 0;
	let browserResolverSessionDisabled = false;
	let activeResolverSource: 'server' | 'browser' | null = null;

	const joinLink = $derived(
		joinUrl || (typeof window !== 'undefined' ? `${window.location.origin}/join/${code}` : '')
	);
	const hostPanelLink = $derived(
		typeof window !== 'undefined' ? `${window.location.origin}/host/${code}` : ''
	);
	const showWaiting = $derived(!!room && room.phase === 'IDLE');
	const showIntro = $derived(!!room && (room.phase === 'INTRO' || room.phase === 'NEXT'));
	const showScore = $derived(!!room && room.phase === 'SCORE');
	const showPlayback = $derived(!!room && room.phase === 'PLAYBACK');
	const progressPercent = $derived(
		room && room.playback_duration_ms > 0
			? Math.min(100, (room.playback_position_ms / room.playback_duration_ms) * 100)
			: 0
	);
	const remainingMs = $derived(
		room ? Math.max(0, room.playback_duration_ms - room.playback_position_ms) : 0
	);
	const showEndPanel = $derived(
		!!room &&
			room.phase === 'PLAYBACK' &&
			remainingMs > 0 &&
			remainingMs <= 15000
	);
	const visibleNotice = $derived(room?.notice || localNotice);

	$effect(() => {
		if (showPlayback) {
			hudVisible = false;
			clearHudTimer();
		} else {
			hudVisible = true;
			clearHudTimer();
		}
	});

	onMount(() => {
		const token = getTvToken(code);
		if (!token) {
			fatal = 'TV session not found in this browser. Start a new room from the home page.';
			return;
		}
		tvToken = token;
		let cancelled = false;
		api
			.getTvState(code, token)
			.then((state) => {
				if (cancelled) return;
				hostPin = state.host_pin;
				joinUrl = state.join_url;
				directPlaybackEnabled = state.direct_playback !== false;
				browserResolverEnabled = state.browser_resolver !== false;
				room = state.room;
				currentPhase = state.room.phase;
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

		socket = new RoomSocket(
			api.wsUrl(`/ws/rooms/${encodeURIComponent(code)}?role=tv&token=${encodeURIComponent(token)}`),
			{
				onMessage: handleMessage,
				onStatus: (next) => (status = next),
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

		window.addEventListener('pointermove', revealHud);
		window.addEventListener('pointerdown', revealHud);
		window.addEventListener('keydown', revealHud);
		document.addEventListener('fullscreenchange', syncFullscreen);

		return () => {
			cancelled = true;
			socket?.close();
			stopProgress();
			clearHudTimer();
			window.removeEventListener('pointermove', revealHud);
			window.removeEventListener('pointerdown', revealHud);
			window.removeEventListener('keydown', revealHud);
			document.removeEventListener('fullscreenchange', syncFullscreen);
			if (localNoticeTimer) clearTimeout(localNoticeTimer);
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

	function scheduleHudHide() {
		clearHudTimer();
		if (!showPlayback) return;
		hudTimer = setTimeout(() => {
			hudTimer = null;
			hudVisible = false;
		}, 3200);
	}

	function revealHud() {
		if (!showPlayback) return;
		hudVisible = true;
		scheduleHudHide();
	}

	async function runPlayerCommand(command: 'play' | 'pause' | 'skip' | 'stop') {
		if (tvBusy || !hostPin) return;
		tvBusy = true;
		try {
			await api.hostCommand(code, hostPin, { command });
		} catch (err) {
			showLocalNotice(err instanceof Error ? err.message : 'Could not send player command');
		} finally {
			tvBusy = false;
		}
	}

	function syncFullscreen() {
		isFullscreen = Boolean(document.fullscreenElement);
	}

	async function toggleFullscreen() {
		try {
			if (document.fullscreenElement) {
				await document.exitFullscreen();
			} else if (document.documentElement.requestFullscreen) {
				await document.documentElement.requestFullscreen();
			} else {
				showLocalNotice('Full screen is not supported in this browser.');
			}
		} catch {
			showLocalNotice('Could not toggle full screen.');
		}
	}

	function initDirectPlayer() {
		if (directPlayer) return;
		const container = document.getElementById('direct-player');
		if (!container) return;
		directPlayer = new DirectPlayer(container, {
			onState: handleDirectState,
			onEnded: handleDirectEnded,
			onError: handleDirectError
		});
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
					controls: 0,
					disablekb: 1,
					fs: 0,
					iv_load_policy: 3,
					modestbranding: 1,
					playsinline: 1,
					rel: 0
				},
				events: {
					onReady: () => {
						playerReady = true;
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
		if (message.type === 'snapshot' && message.room) {
			const next = message.room;
			room = next;
			currentPhase = next.phase;
			if (next.phase !== 'PLAYBACK') {
				stopProgress();
				if (engine !== null) stopPlayback();
			}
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
			stopPlayback();
		}
	}

	function playVideo(videoId: string, positionMs: number, resume: boolean, paused: boolean) {
		const token = ++playRequestToken;
		const wantDirect = forceIframeFor !== videoId;
		if (!wantDirect) {
			playWithIframe(videoId, positionMs, resume, paused);
			return;
		}
		initDirectPlayer();
		if (!directPlayer) {
			playWithIframe(videoId, positionMs, resume, paused);
			return;
		}
		currentVideoId = videoId;
		engine = 'direct';
		errorSentFor = null;
		endedSentFor = null;
		if (directPlayer.hasVideo(videoId) && resume && !paused) {
			void directPlayer.resume(positionMs / 1000);
			startProgress();
			return;
		}
		directPlayer.stop();
		reportState('LOADING');
		void resolveAndPlayDirect(token, videoId, positionMs, paused);
	}

	async function resolveAndPlayDirect(
		token: number,
		videoId: string,
		positionMs: number,
		paused: boolean
	) {
		const allowServer = directPlaybackEnabled && !directSessionDisabled && Boolean(tvToken);
		if (allowServer) {
			try {
				const streams = await api.resolveDirectStreams(code, tvToken, videoId);
				if (token !== playRequestToken) return;
				startDirectPlayback(videoId, streams, positionMs, paused, 'server');
				return;
			} catch {
				if (token !== playRequestToken) return;
				noteDirectFailure();
			}
		}
		if (browserResolverEnabled && !browserResolverSessionDisabled) {
			try {
				const streams = await resolveInvidiousStreams(videoId);
				if (token !== playRequestToken) return;
				startDirectPlayback(videoId, streams, positionMs, paused, 'browser');
				return;
			} catch {
				if (token !== playRequestToken) return;
				noteBrowserResolverFailure();
			}
		}
		if (token !== playRequestToken) return;
		if (currentPhase !== 'PLAYBACK') return;
		fallbackToIframe(videoId, positionMs, paused);
	}

	function startDirectPlayback(
		videoId: string,
		streams: Awaited<ReturnType<typeof api.resolveDirectStreams>>,
		positionMs: number,
		paused: boolean,
		source: 'server' | 'browser'
	) {
		initDirectPlayer();
		if (!directPlayer) {
			fallbackToIframe(videoId, positionMs, paused);
			return;
		}
		activeResolverSource = source;
		engine = 'direct';
		currentVideoId = videoId;
		directPlayer.load(videoId, streams, positionMs / 1000, paused);
		startProgress();
	}

	function noteDirectFailure() {
		directFailureCount += 1;
		if (directFailureCount >= 2) directSessionDisabled = true;
	}

	function noteBrowserResolverFailure() {
		browserResolverFailureCount += 1;
		if (browserResolverFailureCount >= 2) browserResolverSessionDisabled = true;
	}

	function fallbackToIframe(videoId: string, positionMs: number, paused: boolean) {
		forceIframeFor = videoId;
		activeResolverSource = null;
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
		startProgress();
	}

	function stopPlayback() {
		playRequestToken += 1;
		pendingIframePlay = null;
		pendingPauseAfterLoad = false;
		currentVideoId = null;
		loadedIframeVideoId = null;
		errorSentFor = null;
		endedSentFor = null;
		stopProgress();
		if (directPlayer) directPlayer.stop();
		activeResolverSource = null;
		engine = null;
		if (player && playerReady) {
			try {
				player.stopVideo();
			} catch {
				// ignore
			}
		}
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
		if (state === 1) reportState('PLAYING');
		else if (state === 2) reportState('PAUSED');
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
					positionMs = Math.max(0, Math.round(Number(player.getCurrentTime?.() ?? 0) * 1000));
					durationMs = Math.max(0, Math.round(Number(player.getDuration?.() ?? 0) * 1000));
				} catch {
					// ignore
				}
				state = override ?? stateName(Number(player.getPlayerState?.() ?? -1));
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

	function onPlayerError(codeValue: number) {
		if (engine !== 'iframe' || !currentVideoId) return;
		if (errorSentFor === currentVideoId) return;
		errorSentFor = currentVideoId;
		const message = youtubeErrorMessage(Number(codeValue));
		stopProgress();
		socket?.send({
			type: 'player_error',
			video_id: currentVideoId,
			message
		});
	}

	function handleDirectState(state: DirectPlaybackState) {
		if (engine !== 'direct' || !currentVideoId) return;
		if (state === 'PLAYING') {
			directFailureCount = 0;
			browserResolverFailureCount = 0;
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

	function handleDirectError(videoId: string, _message: string) {
		if (engine !== 'direct' || currentVideoId !== videoId) return;
		const positionMs = directPlayer?.getPositionMs() ?? 0;
		if (activeResolverSource === 'browser') {
			noteBrowserResolverFailure();
		} else {
			noteDirectFailure();
		}
		fallbackToIframe(videoId, positionMs, false);
	}

	function showLocalNotice(message: string) {
		localNotice = message;
		if (localNoticeTimer) clearTimeout(localNoticeTimer);
		localNoticeTimer = setTimeout(() => (localNotice = ''), 6000);
	}

	function unlockSound() {
		soundUnlocked = true;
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

	function starText(count: number): string {
		return '★'.repeat(Math.max(0, count)) + '☆'.repeat(Math.max(0, 3 - count));
	}

	function scoreBadge(stars: number): string {
		if (stars >= 3) return 'Superstar!';
		if (stars === 2) return 'Nice pipes!';
		return 'Brave performance!';
	}
</script>

<svelte:head><title>{code} · CroonQueue TV</title></svelte:head>

<div class="tv-page" class:idle={!room || showWaiting}>
	<div class="tv-player-layer" class:engine-hidden={engine === 'direct' || !room || showWaiting}>
		<div id="yt-player"></div>
	</div>
	<div class="tv-direct-layer" class:active={engine === 'direct' && !showWaiting && !!room}>
		<div id="direct-player"></div>
	</div>

	{#if room && (showIntro || showScore)}
		<div class="tv-overlay">
			<div class="tv-overlay-content">
				<div class="tv-stage-card">
					{#if showScore}
						<div class="tv-stage-head">
							<span class="eyebrow">Song complete</span>
							<span class="pill pink">{scoreBadge(room.score_stars ?? 0)}</span>
						</div>
						<div class="tv-stage-grid">
							<div class="tv-stage-media">
								{#if room.now_playing?.thumbnail_url}
									<img class="tv-thumb-big" src={room.now_playing.thumbnail_url} alt="" />
								{/if}
							</div>
							<div class="tv-stage-info">
								<div class="tv-score">{room.score ?? 0}</div>
								<div class="tv-stars">{starText(room.score_stars ?? 0)}</div>
								<div class="tv-song-title">
									<Marquee text={room.now_playing?.title ?? ''} speed={65} />
								</div>
								<div class="small muted">Next singer in {room.countdown_seconds}s</div>
							</div>
						</div>
					{:else}
						<div class="tv-stage-head">
							<span class="eyebrow">{room.phase === 'INTRO' ? 'Up first' : 'Next singer'}</span>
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
								<div class="tv-countdown-wrap">
									<span class="tv-countdown-ring" aria-hidden="true"></span>
									<span class="tv-countdown-number">{room.countdown_seconds}</span>
									<span class="tv-countdown-label">seconds</span>
								</div>
								<div class="tv-song-title">
									<Marquee text={room.now_playing?.title ?? ''} speed={65} />
								</div>
								<div class="small muted">
									{room.now_playing?.channel ?? ''}
									{#if room.now_playing?.added_by} · queued by {room.now_playing.added_by}{/if}
								</div>
							</div>
						</div>
					{/if}
				</div>
			</div>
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
					<span>{formatMs(room.playback_position_ms)}</span>
					<span class="muted">/ {formatMs(room.playback_duration_ms)}</span>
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
					<div class="tv-upnext-list">
						{#each room.queue.slice(0, 8) as item (item.id)}
							<div class="tv-upnext-item">
								<img src={item.thumbnail_url} alt="" />
								<div class="name"><Marquee text={item.title} speed={30} /></div>
							</div>
						{/each}
					</div>
					{#if room.queue.length > 8}
						<div class="tiny muted">+{room.queue.length - 8} more in the queue</div>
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
			onpointerenter={clearHudTimer}
			onpointerleave={scheduleHudHide}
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
			{#if !isFullscreen}
				<button
					type="button"
					class="tv-control-btn"
					onclick={toggleFullscreen}
					aria-label="Enter full screen"
				>
					<Icon name="fullscreen" size={16} />
					<span>Full screen</span>
				</button>
			{/if}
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
							<div class="brand" style="font-size: 1.15rem">
								<img src="/app-mark.png" alt="" />
								<span>CroonQueue</span>
							</div>
							<span class="pill pink">Karaoke room</span>
						</div>
						<div class="tv-title">Scan. Pick a song.<br />Start singing.</div>
						<div class="stack" style="gap: 0.35rem">
							<span class="eyebrow">Room code</span>
							<button class="tv-code code-button" onclick={copyCode} title="Copy room code">
								{copiedCode ? 'COPIED' : room.code}
							</button>
						</div>
						<div class="small muted" style="word-break: break-all">{joinLink}</div>
						<div class="row-wrap">
							<span class="pill"><Icon name="users" size={14} /> {room.guest_count}/{room.max_guests} guests</span>
							<span class="pill"><Icon name="lock" size={14} /> Host PIN <strong style="letter-spacing: 0.12em">{hostPin}</strong></span>
							{#if room.settings.joins_locked}
								<span class="pill red"><Icon name="lock" size={13} /> Joins locked</span>
							{/if}
							{#if status !== 'open'}
								<span class="pill yellow">Reconnecting…</span>
							{/if}
						</div>
						<div class="small muted">
							Host panel: {hostPanelLink}
						</div>
						{#if room.queue.length > 0}
							<div class="card" style="padding: 0.75rem 0.9rem">
								<div class="card-title" style="margin-bottom: 0.35rem">
									<span class="small">Queue ready</span>
									<span class="pill">{room.queue.length}</span>
								</div>
								{#each room.queue.slice(0, 4) as item (item.id)}
									<div class="tv-upnext-item" style="margin-top: 0.35rem">
										<img src={item.thumbnail_url} alt="" />
										<div class="name"><Marquee text={item.title} speed={30} /></div>
									</div>
								{/each}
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
						<div class="small muted">
							Open <strong>{hostPanelLink}</strong> on your phone or laptop for host controls.
						</div>
					</div>
				</div>
			{/if}
		</div>
	{/if}

	{#if visibleNotice && !fatal}
		<div class="tv-toast" role="status">{visibleNotice}</div>
	{/if}

	{#if !fatal && (!room || showWaiting || !soundUnlocked)}
		<div class="tv-corner-actions">
			{#if !room || showWaiting}
				{#if !isFullscreen}
					<button
						type="button"
						class="tv-icon-btn"
						onclick={toggleFullscreen}
						aria-label="Enter full screen"
						title="Enter full screen"
					>
						<Icon name="fullscreen" size={18} />
					</button>
				{/if}
			{/if}
			{#if !soundUnlocked}
				<button class="btn btn-primary sound-unlock icon-label" onclick={unlockSound}>
					<Icon name="volume" size={17} /> Tap to enable sound
				</button>
			{/if}
		</div>
	{/if}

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

<style>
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
</style>
