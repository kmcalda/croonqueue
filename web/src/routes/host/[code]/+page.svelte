<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import { parseActivity } from '#lib/activity';
	import ActivityToasts from '#lib/components/ActivityToasts.svelte';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import RoomCodeChanger from '#lib/components/RoomCodeChanger.svelte';
	import SearchPanel from '#lib/components/SearchPanel.svelte';
	import SingerPill from '#lib/components/SingerPill.svelte';
	import { copyText, formatMs } from '#lib/format';
	import {
		buildQueueTurns,
		buildVisibleQueueTurns,
		COLLAPSED_QUEUE_ITEMS,
		COLLAPSED_QUEUE_TURNS
	} from '#lib/queueTurns';
	import {
		clearHostPin,
		clearRoomSessions,
		getHostPin,
		setHostPin
	} from '#lib/session';
	import type {
		ActivityEvent,
		AiDjCapabilities,
		GuestInfo,
		HostCommand,
		RoomSnapshot,
		SearchMode,
		WsMessage
	} from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let pin = $state('');
	let pinInput = $state('');
	let authChecked = $state(false);
	let authed = $state(false);
	let hostLoginDisabled = $state(false);
	let room = $state<RoomSnapshot | null>(null);
	let hostPinDisplay = $state('');
	let joinUrl = $state('');
	let tvConnected = $state(false);
	let status = $state<SocketStatus>('connecting');
	let error = $state('');
	let toast = $state('');
	let copied = $state(false);
	let copiedPin = $state(false);
	let copiedCode = $state(false);
	let submitting = $state(false);
	let busy = $state(false);
	let directPlaybackEnabled = $state(true);
	let browserResolverEnabled = $state(true);
	let aiDjAvailable = $state(false);
	let aiDjCapabilities = $state<AiDjCapabilities | null>(null);
	let tab = $state<'home' | 'search' | 'guests'>('home');
	let showAllQueue = $state(false);
	let confirmOpen = $state(false);
	let pendingConfirm = $state<{
		title: string;
		message: string;
		confirmLabel: string;
		action: () => void | Promise<void>;
	} | null>(null);
	let socket: RoomSocket | null = null;
	let toastTimer: ReturnType<typeof setTimeout> | null = null;
	let activityToasts = $state<ActivityEvent[]>([]);
	const activityTimers = new Map<string, ReturnType<typeof setTimeout>>();

	const progressPercent = $derived(
		room && room.playback_duration_ms > 0
			? Math.min(100, (room.playback_position_ms / room.playback_duration_ms) * 100)
			: 0
	);

	const guests = $derived(room?.guests ?? []);
	const aiDjProvider = $derived(room?.settings.ai_dj_provider ?? 'fish');
	const aiDjLanguage = $derived(room?.settings.ai_dj_language ?? 'taglish');
	const aiDjStyle = $derived(room?.settings.ai_dj_style ?? 'random');
	const aiDjGender = $derived(room?.settings.ai_dj_gender ?? 'female');
	const aiDjPhases = $derived(room?.settings.ai_dj_phases ?? 'both');
	const aiDjLanguageLabels: Record<string, string> = {
		taglish: 'Tagalog / Taglish',
		english: 'English'
	};
	const aiDjStyleLabels: Record<string, string> = {
		random: 'Random',
		sarcastic: 'Sarcastic',
		hype: 'Hype',
		chill: 'Chill',
		roast: 'Roast'
	};
	const aiDjGenderLabels: Record<string, string> = {
		female: 'Female',
		male: 'Male'
	};
	const aiDjPhaseLabels: Record<string, string> = {
		both: 'Countdown + Score',
		countdown: 'Countdown only',
		score: 'Score only'
	};
	const aiDjLanguageOptions = $derived.by(() => {
		const caps = aiDjCapabilities;
		if (!caps) return [];
		if (aiDjProvider === 'auto') {
			const supported = new Set<string>();
			for (const provider of caps.providers) {
				if (provider.available) {
					for (const language of provider.languages) supported.add(language);
				}
			}
			return caps.languages.filter((language) => supported.has(language));
		}
		const selected = caps.providers.find((provider) => provider.id === aiDjProvider);
		return selected
			? caps.languages.filter((language) => selected.languages.includes(language))
			: [];
	});
	const aiDjGenderOptions = $derived.by(() => {
		const caps = aiDjCapabilities;
		if (!caps) return [];
		if (aiDjProvider === 'auto') {
			const supported = new Set<string>();
			for (const provider of caps.providers) {
				if (provider.available) {
					for (const gender of provider.genders ?? []) supported.add(gender);
				}
			}
			return caps.genders.filter((gender) => supported.has(gender));
		}
		const selected = caps.providers.find((provider) => provider.id === aiDjProvider);
		return selected
			? caps.genders.filter((gender) => (selected.genders ?? caps.genders).includes(gender))
			: [];
	});
	const quotaBlockedProvider = $derived.by(() => {
		const caps = aiDjCapabilities;
		if (!caps) return null;
		const selected = caps.providers.find((provider) => provider.id === aiDjProvider);
		return selected?.quota_blocked ? selected : null;
	});
	const quotaFallbackProvider = $derived.by(() => {
		const caps = aiDjCapabilities;
		const blocked = quotaBlockedProvider;
		if (!caps || !blocked) return null;
		const fallbackId =
			blocked.id === 'gemini'
				? aiDjLanguage === 'english'
					? 'cloudflare'
					: null
				: blocked.id === 'cloudflare'
					? 'gemini'
					: null;
		if (!fallbackId) return null;
		return (
			caps.providers.find(
				(provider) => provider.id === fallbackId && provider.available
			) ?? null
		);
	});

	const isCountdown = $derived(
		!!room && (room.phase === 'INTRO' || room.phase === 'NEXT' || room.phase === 'SCORE')
	);

	const activeOwnedSongIds = $derived(
		room
			? [
					...(room.now_playing?.owned_by_viewer ? [room.now_playing.video_id] : []),
					...room.queue.filter((item) => item.owned_by_viewer).map((item) => item.video_id)
				]
			: []
	);

	const nowPlayingOwnedId = $derived(
		room?.now_playing?.owned_by_viewer ? room.now_playing.video_id : null
	);

	const playingByOthers = $derived.by(() => {
		const map: Record<string, string> = {};
		if (room?.now_playing && !room.now_playing.owned_by_viewer) {
			map[room.now_playing.video_id] = room.now_playing.added_by;
		}
		return map;
	});

	const queuedByOthers = $derived.by(() => {
		const map: Record<string, string> = {};
		if (!room) return map;
		for (const item of room.queue) {
			if (!item.owned_by_viewer && !(item.video_id in map)) {
				map[item.video_id] = item.added_by;
			}
		}
		return map;
	});

	const playbackModeLabel = $derived.by(() => {
		if (directPlaybackEnabled && browserResolverEnabled) return 'Direct + public fallback';
		if (browserResolverEnabled) return 'Public resolver → IFrame';
		if (directPlaybackEnabled) return 'Direct → IFrame';
		return 'YouTube IFrame';
	});

	const phaseLabel = $derived.by(() => {
		if (!room) return '';
		switch (room.phase) {
			case 'IDLE':
				return 'Waiting';
			case 'INTRO':
				return `Intro · ${room.countdown_seconds}s`;
			case 'NEXT':
				return `Next singer · ${room.countdown_seconds}s`;
			case 'PLAYBACK':
				return room.playback === 'PAUSED' ? 'Paused' : 'Playing';
			case 'SCORE':
				return `Score · ${room.countdown_seconds}s`;
			default:
				return room.phase;
		}
	});

	let authLoadToken = 0;

	function consumeHostInvitePin(): string | null {
		if (typeof window === 'undefined') return null;
		const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
		const rawPin = params.get('pin');
		if (rawPin === null) return null;
		window.history.replaceState(
			window.history.state,
			'',
			`${window.location.pathname}${window.location.search}`
		);
		const cleaned = rawPin.replace(/\D/g, '').slice(0, 6);
		return cleaned.length === 6 ? cleaned : null;
	}

	onMount(() => {
		let refreshingCapabilities = false;
		const refreshId = window.setInterval(async () => {
			if (!authed || !pin || refreshingCapabilities) return;
			const currentCode = code;
			const currentPin = pin;
			refreshingCapabilities = true;
			try {
				const state = await api.getHostState(currentCode, currentPin);
				if (currentCode !== code || currentPin !== pin) return;
				aiDjAvailable = state.ai_dj_available === true;
				aiDjCapabilities = state.ai_dj_capabilities ?? null;
			} catch {
				// Ignore transient refresh failures; the socket keeps room state live.
			} finally {
				refreshingCapabilities = false;
			}
		}, 3000);
		return () => {
			window.clearInterval(refreshId);
			if (toastTimer) clearTimeout(toastTimer);
		};
	});

	$effect(() => {
		const currentCode = code;
		const loadToken = ++authLoadToken;
		const invitePin = consumeHostInvitePin();
		socket?.close();
		socket = null;
		pin = '';
		pinInput = '';
		authChecked = false;
		authed = false;
		hostLoginDisabled = false;
		room = null;
		hostPinDisplay = '';
		joinUrl = '';
		tvConnected = false;
		aiDjAvailable = false;
		aiDjCapabilities = null;
		status = 'connecting';
		error = '';
		tab = 'home';
		clearActivityToasts();
		const stored = getHostPin(currentCode);
		const candidate = invitePin ?? stored;
		if (candidate) {
			void initHost(candidate, currentCode, loadToken);
		} else {
			authChecked = true;
		}
		return () => {
			clearActivityToasts();
			socket?.close();
			socket = null;
		};
	});

	async function initHost(candidate: string, targetCode = code, loadToken: number | null = null) {
		error = '';
		try {
			const state = await api.getHostState(targetCode, candidate);
			if (loadToken !== null && loadToken !== authLoadToken) return;
			pin = candidate;
			hostPinDisplay = state.host_pin ?? '';
			joinUrl = state.join_url;
			tvConnected = state.tv_connected;
			directPlaybackEnabled = state.direct_playback !== false;
			browserResolverEnabled = state.browser_resolver !== false;
			aiDjAvailable = state.ai_dj_available === true;
			aiDjCapabilities = state.ai_dj_capabilities ?? null;
			room = state.room;
			hostLoginDisabled = false;
			authed = true;
			setHostPin(targetCode, candidate);
			connectSocket(candidate, targetCode);
		} catch (err) {
			if (loadToken !== null && loadToken !== authLoadToken) return;
			if (err instanceof api.ApiError && err.status === 401) {
				clearHostPin(targetCode);
				error = 'That PIN is not correct. Use the PIN shown on the TV screen.';
			} else if (err instanceof api.ApiError && err.status === 403) {
				clearHostPin(targetCode);
				hostLoginDisabled = true;
				error = '';
			} else {
				error = err instanceof Error ? err.message : 'Could not open host panel';
			}
		} finally {
			if (loadToken === null || loadToken === authLoadToken) authChecked = true;
		}
	}

	async function submitPin(event: SubmitEvent) {
		event.preventDefault();
		const cleaned = pinInput.replace(/\D/g, '').slice(0, 6);
		if (cleaned.length !== 6) {
			error = 'Enter the 6-digit host PIN';
			return;
		}
		submitting = true;
		await initHost(cleaned);
		submitting = false;
	}

	function connectSocket(hostPin: string, targetCode = code) {
		socket?.close();
		socket = new RoomSocket(
			api.wsUrl(
				`/ws/rooms/${encodeURIComponent(targetCode)}?role=host&token=${encodeURIComponent(hostPin)}`
			),
			{
				onMessage: (message) => {
					if (message.type === 'activity') {
						pushActivity(message);
						return;
					}
					if (message.type === 'snapshot' && message.room) {
						const snapshot = message.room as RoomSnapshot;
						room = snapshot;
						if (typeof snapshot.tv_connected === 'boolean') {
							tvConnected = snapshot.tv_connected;
						}
					}
				},
				onStatus: (next) => (status = next),
				onFatal: (closeCode) => {
					authed = false;
					clearHostPin(code);
					if (closeCode === 4403) {
						hostLoginDisabled = true;
						error = '';
					} else {
						error =
							closeCode === 4404
								? 'This room has ended or the server restarted.'
								: closeCode === 4409
									? 'Host panel is already active on another device.'
									: 'Host session is no longer valid. Enter the PIN again.';
					}
				}
			}
		);
		socket.connect();
	}

	function leaveHost() {
		askConfirm(
			'Leave host panel?',
			'The room, TV, and guests stay active. The host PIN will show on the TV again so a host can join.',
			'Leave',
			doLeaveHost
		);
	}

	function doLeaveHost() {
		socket?.close();
		authed = false;
		pin = '';
		pinInput = '';
		room = null;
		clearActivityToasts();
		clearHostPin(code);
		void goto('/');
	}

	function showToast(message: string) {
		error = '';
		toast = message;
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 3000);
	}

	function showError(message: string) {
		toast = '';
		error = message;
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => {
			error = '';
			toast = '';
		}, 3000);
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

	async function runCommand(command: HostCommand) {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.hostCommand(code, pin, command);
		} catch (err) {
			const message = err instanceof Error ? err.message : 'Command failed';
			showError(message);
		} finally {
			busy = false;
		}
	}

	async function toggleQr() {
		if (!room) return;
		await runCommand({ command: 'set_qr', visible: !room.settings.qr_visible });
	}

	async function toggleLock() {
		if (!room) return;
		await runCommand({ command: 'set_lock', locked: !room.settings.joins_locked });
	}

	async function toggleAdFree() {
		if (!room) return;
		await runCommand({ command: 'set_ad_free', ad_free: !room.settings.ad_free });
	}

	async function toggleAiDj() {
		if (!room) return;
		await runCommand({ command: 'set_ai_dj', ai_dj_enabled: !room.settings.ai_dj_enabled });
	}

	async function onAiDjProviderChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_provider', ai_dj_provider: select.value });
		select.value = room?.settings.ai_dj_provider ?? 'fish';
	}

	async function onAiDjLanguageChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_language', ai_dj_language: select.value });
		select.value = room?.settings.ai_dj_language ?? 'taglish';
	}

	async function onAiDjStyleChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_style', ai_dj_style: select.value });
		select.value = room?.settings.ai_dj_style ?? 'random';
	}

	async function onAiDjGenderChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_gender', ai_dj_gender: select.value });
		select.value = room?.settings.ai_dj_gender ?? 'female';
	}

	async function onAiDjPhasesChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_phases', ai_dj_phases: select.value });
		select.value = room?.settings.ai_dj_phases ?? 'both';
	}

	async function toggleMute() {
		if (!room) return;
		await runCommand({ command: 'set_muted', muted: !room.muted });
	}

	const songLimitOptions = Array.from({ length: 10 }, (_, index) => index + 1);
	const turnSizeOptions = Array.from({ length: 5 }, (_, index) => index + 1);

	async function onSongLimitChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_song_limit', guest_song_limit: Number(select.value) });
		select.value = String(room?.settings.guest_song_limit ?? 10);
	}

	async function onSongsPerTurnChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_songs_per_turn', songs_per_turn: Number(select.value) });
		select.value = String(room?.settings.songs_per_turn ?? 2);
	}

	async function toggleFirstCome() {
		if (!room) return;
		await runCommand({
			command: 'set_first_come_first_served',
			first_come_first_served: !room.settings.first_come_first_served
		});
	}

	async function toggleStrictJoin() {
		if (!room) return;
		await runCommand({
			command: 'set_strict_join',
			strict_join: !room.settings.strict_join
		});
	}

	async function approveJoin(requestId: string, name: string) {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.hostApproveJoin(code, pin, requestId);
			showToast(`${name} admitted`);
		} catch (err) {
			showError(err instanceof Error ? err.message : 'Could not admit guest');
		} finally {
			busy = false;
		}
	}

	async function denyJoin(requestId: string, name: string) {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.hostDenyJoin(code, pin, requestId);
			showToast(`Declined ${name}`);
		} catch (err) {
			showError(err instanceof Error ? err.message : 'Could not decline request');
		} finally {
			busy = false;
		}
	}

	function askConfirm(
		title: string,
		message: string,
		confirmLabel: string,
		action: () => void | Promise<void>
	) {
		pendingConfirm = { title, message, confirmLabel, action };
		confirmOpen = true;
	}

	function clearGuests() {
		askConfirm(
			'Clear guest sessions?',
			'Clear all guest sessions? Guests will need to rejoin the room.',
			'Clear sessions',
			doClearGuests
		);
	}

	async function doClearGuests() {
		await runCommand({ command: 'clear_guests' });
		showToast('Guest sessions cleared');
	}

	function switchTab(next: 'home' | 'search' | 'guests') {
		tab = next;
		error = '';
	}

	function guestInitial(name: string): string {
		const trimmed = name.trim();
		return trimmed ? trimmed.charAt(0).toUpperCase() : '?';
	}

	function kickGuest(guest: GuestInfo) {
		askConfirm(
			`Kick ${guest.name}?`,
			`Remove ${guest.name} from the room? Their queued songs will be removed.`,
			'Kick guest',
			() => doKickGuest(guest)
		);
	}

	async function doKickGuest(guest: GuestInfo) {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.hostKickGuest(code, pin, guest.id);
			showToast(`${guest.name} was kicked`);
		} catch (err) {
			const message = err instanceof Error ? err.message : 'Could not kick guest';
			showError(message);
		} finally {
			busy = false;
		}
	}

	function clearQueue() {
		askConfirm(
			'Clear the queue?',
			'Clear all upcoming songs? The current song keeps playing.',
			'Clear queue',
			doClearQueue
		);
	}

	async function doClearQueue() {
		await runCommand({ command: 'clear_queue' });
	}

	async function removeSong(itemId: string) {
		await runCommand({ command: 'remove', item_id: itemId });
	}

	async function copyCode() {
		if (await copyText(code)) {
			copiedCode = true;
			setTimeout(() => (copiedCode = false), 1500);
		}
	}

	function endRoom() {
		if (!pin || busy) return;
		askConfirm(
			'End this room?',
			'End the room for everyone? Guests on their phones and the TV will be disconnected.',
			'End room',
			doEndRoom
		);
	}

	async function doEndRoom() {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			await api.closeRoomWithHostPin(code, pin);
			clearRoomSessions(code);
			socket?.close();
			await goto('/', { replaceState: true });
		} catch (err) {
			if (err instanceof api.ApiError && (err.status === 404 || err.status === 401)) {
				clearRoomSessions(code);
				socket?.close();
				await goto('/', { replaceState: true });
			} else {
				showError(err instanceof Error ? err.message : 'Could not end room');
			}
		} finally {
			busy = false;
		}
	}

	async function copyJoinUrl() {
		if (!joinUrl) return;
		if (await copyText(joinUrl)) {
			copied = true;
			setTimeout(() => (copied = false), 1500);
		}
	}

	async function copyHostPin() {
		if (!hostPinDisplay) return;
		if (await copyText(hostPinDisplay)) {
			copiedPin = true;
			setTimeout(() => (copiedPin = false), 1500);
		}
	}

	async function searchSongs(query: string, cursor: string | null, mode: SearchMode) {
		return api.hostSearch(code, pin, query, cursor, mode);
	}

	async function addSong(videoId: string) {
		room = await api.hostAddSong(code, pin, videoId);
		error = '';
		showToast('Added to the queue');
	}

	async function requeueHistory(videoId: string) {
		if (busy) return;
		busy = true;
		try {
			room = await api.hostAddSong(code, pin, videoId);
			showToast('Added to the queue');
		} catch (err) {
			showError(err instanceof Error ? err.message : 'Could not re-queue song');
		} finally {
			busy = false;
		}
	}

	function historyReason(reason: string): string {
		switch (reason) {
			case 'completed':
				return 'Played';
			case 'skipped':
				return 'Skipped';
			case 'stopped':
				return 'Stopped';
			case 'failed':
				return 'Playback failed';
			default:
				return reason;
		}
	}

	const queueTurns = $derived(buildQueueTurns(room?.queue ?? [], room?.rotation_turns));
	const queueCollapsible = $derived(
		queueTurns.length > COLLAPSED_QUEUE_TURNS ||
			(room?.queue.length ?? 0) > COLLAPSED_QUEUE_ITEMS
	);
	const visibleQueueTurns = $derived(
		showAllQueue
			? queueTurns
			: buildVisibleQueueTurns(
					room?.queue ?? [],
					room?.rotation_turns,
					COLLAPSED_QUEUE_ITEMS,
					COLLAPSED_QUEUE_TURNS
				).turns
	);

	const canPlayIdle = $derived(!!room && room.phase === 'IDLE' && room.queue.length > 0);
	const showPause = $derived(!!room && room.phase === 'PLAYBACK' && room.playback !== 'PAUSED');
	const showPlay = $derived(
		!!room && ((room.phase === 'PLAYBACK' && room.playback === 'PAUSED') || canPlayIdle)
	);
</script>

<svelte:head><title>Host panel {code} — CroonQueue</title></svelte:head>

{#if !authed}
	<main class="center-screen">
		<div class="compact-card stack">
			<div class="landing-hero">
				<a class="logo-halo" href="/" aria-label="CroonQueue home">
					<img class="logo" src="/app-logo-light.png" alt="CroonQueue" />
				</a>
				<span class="pill pink"><Icon name="lock" size={13} /> Host access</span>
				<h1>Host panel</h1>
				<p>Room <strong class="code-text">{code}</strong></p>
				<RoomCodeChanger {code} onchange={(next) => goto(`/host/${next}`)} />
			</div>
			{#if hostLoginDisabled}
				<div class="card stack">
					<div class="card-title">
						<span class="row"><Icon name="lock" size={16} /> Host login blocked</span>
					</div>
					<p class="small muted">
						Host panel access for this room has been turned off by the admin. Ask the room admin
						to turn host login back on. Admin controls remain available.
					</p>
				</div>
			{:else if !authChecked}
				<div class="card empty"><span class="spinner"></span> Checking host access…</div>
			{:else}
				<div class="card stack">
					<p class="small muted">
						Enter the 6-digit host PIN shown on the TV screen. The PIN is private to the host;
						don't share it with guests.
					</p>
					<form class="stack" onsubmit={submitPin}>
						<input
							class="input code-input"
							bind:value={pinInput}
							oninput={(event) => {
								const target = event.currentTarget as HTMLInputElement;
								pinInput = target.value.replace(/\D/g, '').slice(0, 6);
							}}
							placeholder="000000"
							inputmode="numeric"
							autocomplete="one-time-code"
							enterkeyhint="done"
							maxlength="6"
							aria-label="Host PIN"
						/>
						{#if error}
							<div class="error-box" role="alert">{error}</div>
						{/if}
						<button class="btn btn-primary btn-block" type="submit" disabled={submitting}>
							{#if submitting}<span class="spinner"></span> Checking…{:else}Open host panel{/if}
						</button>
					</form>
				</div>
			{/if}
			<a class="btn btn-ghost btn-block" href="/">Back to home</a>
		</div>
	</main>
{:else}
	<main class="host-shell">
		<header class="host-header">
			<a class="brand" href="/" aria-label="CroonQueue home">
				<img src="/app-mark.png" alt="" />
				<span>CroonQueue</span>
				<span class="pill">Host</span>
			</a>
			<div class="row-wrap host-header-status">
				<button class="room-code-chip" onclick={copyCode} title="Copy room code" aria-label="Copy room code">
					<Icon name={copiedCode ? 'check' : 'copy'} size={13} />
					{#if copiedCode}Copied!{:else}{code}{/if}
				</button>
				<span class="pill" class:green={status === 'open'}>
					<span class="pulse-dot"></span>
					{status === 'open' ? 'Live' : status === 'connecting' ? 'Connecting…' : 'Offline'}
				</span>
				<span class="pill" class:green={tvConnected} class:red={!tvConnected}>
					<Icon name="tv" size={13} />
					{tvConnected ? 'TV connected' : 'TV offline'}
				</span>
				<span class="pill hide-sm">{playbackModeLabel}</span>
			</div>
			<button class="btn btn-ghost btn-small icon-label host-leave-btn" onclick={leaveHost}>
				<Icon name="logout" size={15} /> Leave
			</button>
		</header>

		<ActivityToasts items={activityToasts} />

		{#if toast || error}
			<div class="floating-toast-layer">
				{#if toast}
					<div class="notice-box" role="status">{toast}</div>
				{/if}
				{#if error}
					<div class="error-box" role="alert">{error}</div>
				{/if}
			</div>
		{/if}

		{#if tab === 'home'}
			<div class="host-grid">
				<div class="stack">
					<section class="card stack now-playing-card">
					<div class="card-title">
						<span class="row"><Icon name="mic" size={16} /> Now playing</span>
						<div class="row-wrap">
							{#if room?.now_playing}
								<SingerPill name={room.now_playing.added_by} />
							{/if}
							<span class="pill" class:pink={room?.phase === 'PLAYBACK'}>
								{phaseLabel}
							</span>
						</div>
					</div>
					{#if room?.now_playing}
						<div class="now-main">
							<img
								class="thumbnail now-thumb"
								src={room.now_playing.thumbnail_url}
								alt=""
								onerror={(event) => {
									(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
								}}
							/>
							<div class="grow">
								<div class="now-title"><Marquee text={room.now_playing.title} speed={42} /></div>
								<div class="muted small">
									{room.now_playing.channel}
								</div>
							</div>
						</div>
						{#if room.phase === 'PLAYBACK'}
							<div>
								<div class="progress">
									<div class="progress-bar" style={`width: ${progressPercent}%`}></div>
								</div>
								<div class="row spread tiny muted progress-times">
									<span>{formatMs(room.playback_position_ms)}</span>
									<span>{formatMs(room.playback_duration_ms)}</span>
								</div>
							</div>
						{:else if room.phase === 'SCORE'}
							<div class="row-wrap">
								<span class="pill yellow">Score {room.score ?? '—'}</span>
								<span class="host-score-stars" aria-label={`${room.score_stars ?? 0} out of 3 stars`}>
									{#each [0, 1, 2] as index (index)}
										<span class="host-star" class:filled={index < (room.score_stars ?? 0)}>
											<Icon name="star" size={15} filled={index < (room.score_stars ?? 0)} />
										</span>
									{/each}
								</span>
								<span class="muted small">· next singer in {room.countdown_seconds}s</span>
							</div>
						{:else if room.phase === 'INTRO' || room.phase === 'NEXT'}
							<div class="small muted">
								Starts in {room.countdown_seconds}s
								{room.countdown_paused ? '· countdown paused' : ''}
							</div>
						{/if}
						{#if room.notice}
							<div class="notice-box small">{room.notice}</div>
						{/if}
					{:else}
						<div class="empty">
							<div class="empty-icon"><Icon name="music" size={24} /></div>
							{room?.queue.length ? 'Queue is ready. Press Play to start.' : 'Waiting for guests to add songs.'}
						</div>
					{/if}

					<div class="control-stack">
						<div class="control-grid primary-controls">
							{#if showPause}
								<button
									class="btn btn-primary"
									onclick={() => runCommand({ command: 'pause' })}
									disabled={busy}
								>
									<Icon name="pause" size={16} /> Pause
								</button>
							{:else if showPlay}
								<button
									class="btn btn-primary"
									onclick={() => runCommand({ command: 'play' })}
									disabled={busy}
								>
									<Icon name="play" size={16} /> Play
								</button>
							{:else}
								<button class="btn btn-primary" disabled><Icon name="play" size={16} /> Play</button>
							{/if}
							<button
								class="btn btn-success"
								onclick={() => runCommand({ command: 'continue' })}
								disabled={busy || !isCountdown}
							>
								<Icon name="next" size={16} />
								{room?.phase === 'SCORE' ? 'Next song' : 'Start now'}
							</button>
							<button
								class="btn"
								onclick={() => runCommand({ command: 'skip' })}
								disabled={busy || !room?.now_playing || room?.phase === 'IDLE'}
							>
								<Icon name="skip" size={16} /> Skip
							</button>
							<button
								class="btn btn-danger"
								onclick={() => runCommand({ command: 'stop' })}
								disabled={busy || !room?.now_playing}
							>
								<Icon name="stop" size={15} /> Stop
							</button>
						</div>
						<div class="control-grid secondary-controls">
							<button
								class="btn btn-small"
								class:is-muted={room?.muted}
								onclick={toggleMute}
								disabled={busy || !room}
								aria-pressed={!!room?.muted}
							>
								<Icon name={room?.muted ? 'volume-off' : 'volume'} size={15} />
								{room?.muted ? 'Unmute TV' : 'Mute TV'}
							</button>
							<button
								class="btn btn-small"
								onclick={() =>
									runCommand({ command: 'pause_countdown', paused: !room?.countdown_paused })}
								disabled={busy || !isCountdown}
							>
								<Icon name={room?.countdown_paused ? 'play' : 'pause'} size={15} />
								{room?.countdown_paused ? 'Resume countdown' : 'Pause countdown'}
							</button>
							<button
								class="btn btn-small"
								onclick={() => runCommand({ command: 'shuffle' })}
								disabled={busy || (room?.queue.length ?? 0) < 2}
							>
								<Icon name="shuffle" size={15} /> Shuffle queue
							</button>
							<button
								class="btn btn-danger btn-small"
								onclick={clearQueue}
								disabled={busy || !room?.queue.length}
							>
								<Icon name="trash" size={14} /> Clear queue
							</button>
						</div>
					</div>
				</section>

				<section class="card">
					<div class="card-title">
						<span class="row"><Icon name="music" size={16} /> Up next</span>
						<div class="row up-next-head-actions">
							<span class="pill">
								<Icon name="music" size={12} />
								<span>{room?.queue.length ?? 0}</span>
								<span class="sr-only"> queued</span>
							</span>
							{#if (room?.queue.length ?? 0) > 0}
								<button
									type="button"
									class="btn btn-small btn-ghost icon-label add-song-btn"
									onclick={() => switchTab('search')}
								>
									<Icon name="search" size={13} /> Add song
								</button>
							{/if}
						</div>
					</div>
					<div class="row-wrap queue-rules-summary">
						{#if room?.settings.first_come_first_served}
							<span class="pill cyan">First come, first served</span>
						{:else}
							<span class="pill">{room?.settings.guest_song_limit ?? 10} per guest</span>
							<span class="pill">{room?.settings.songs_per_turn ?? 2} per turn</span>
						{/if}
					</div>
					{#if !room?.queue.length}
						<div class="empty">
							<div class="empty-icon"><Icon name="sparkles" size={24} /></div>
							<p>No upcoming songs yet.</p>
							<button class="btn btn-small btn-primary" type="button" onclick={() => switchTab('search')}>
								<Icon name="search" size={14} /> Find a song
							</button>
						</div>
					{:else}
						<div>
							{#each visibleQueueTurns as turn (turn.turnNumber)}
								{#if turn.hasHeader}
									<div class="turn-head">
										<span class="turn-chip">
											{turn.singer}
											<span class="turn-count">×{turn.count}</span>
										</span>
										<span class="tiny muted">Turn {turn.turnNumber}</span>
									</div>
								{/if}
								{#each turn.items as entry (entry.item.id)}
									<div class="queue-item">
										<span class="queue-index">{entry.index + 1}</span>
										<img
											class="thumbnail"
											src={entry.item.thumbnail_url}
											alt=""
											loading="lazy"
											onerror={(event) => {
												(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
											}}
										/>
										<div class="grow">
											<div class="title"><Marquee text={entry.item.title} speed={32} /></div>
											<div class="meta">{entry.item.channel} · by {entry.item.added_by}</div>
										</div>
										<button
											class="icon-btn btn btn-ghost btn-small"
											onclick={() => removeSong(entry.item.id)}
											disabled={busy}
											title="Remove song"
											aria-label="Remove song"
										>
											<Icon name="x" size={15} />
										</button>
									</div>
								{/each}
							{/each}
							{#if queueCollapsible}
								<button
									type="button"
									class="btn btn-ghost btn-small btn-block queue-toggle"
									onclick={() => (showAllQueue = !showAllQueue)}
									aria-expanded={showAllQueue}
								>
									{showAllQueue
										? 'Show fewer songs'
										: `Show all ${room?.queue.length ?? 0} songs`}
								</button>
							{/if}
						</div>
					{/if}
				</section>
			</div>

				<div class="stack">
					<section class="card stack">
						<div class="card-title"><span class="row"><Icon name="tv" size={16} /> TV display</span></div>
						<div class="toggle-row">
							<div>
								<div class="strong small">Show TV QR</div>
								<div class="tiny muted">Cosmetic hint on the waiting screen</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.qr_visible}
								aria-label="Toggle TV QR"
								aria-pressed={!!room?.settings.qr_visible}
								onclick={toggleQr}
								disabled={busy}
							></button>
						</div>
						<div class="toggle-row">
							<div>
								<div class="strong small">Lock joins</div>
								<div class="tiny muted">Prevent new guests from joining</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.joins_locked}
								aria-label="Toggle join lock"
								aria-pressed={!!room?.settings.joins_locked}
								onclick={toggleLock}
								disabled={busy}
							></button>
						</div>
						<div class="toggle-row">
							<div>
								<div class="strong small">Prefer ad-free</div>
								<div class="tiny muted">Use direct playback first; falls back to YouTube if needed</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.ad_free}
								aria-label="Toggle ad-free playback preference"
								aria-pressed={!!room?.settings.ad_free}
								onclick={toggleAdFree}
								disabled={busy}
							></button>
						</div>
						<div class="toggle-row">
							<div>
								<div class="strong small">AI DJ</div>
								<div class="tiny muted">
									{#if aiDjAvailable}
										Instant offline voice or online AI host for countdowns and scores on Android TV
									{:else}
										Voice service unavailable on this server
									{/if}
								</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.ai_dj_enabled}
								aria-label="Toggle AI DJ"
								aria-pressed={!!room?.settings.ai_dj_enabled}
								onclick={toggleAiDj}
								disabled={busy || !aiDjAvailable}
							></button>
						</div>
						{#if quotaBlockedProvider}
							<div class="ai-dj-notice" role="status">
								{#if quotaFallbackProvider}
									{quotaBlockedProvider.label} quota reached — temporarily using {quotaFallbackProvider.label} until reset.
								{:else if room?.settings.ai_dj_enabled}
									{quotaBlockedProvider.label} quota reached — AI DJ unavailable until quota resets.
								{:else}
									{quotaBlockedProvider.label} quota reached — AI DJ stopped until quota resets.
								{/if}
							</div>
						{/if}
						{#if aiDjCapabilities && aiDjAvailable && room?.settings.ai_dj_enabled}
							<div class="ai-dj-options">
								<div class="ai-dj-option">
									<label class="strong tiny" for="host-ai-dj-provider">Provider</label>
									<select
										id="host-ai-dj-provider"
										class="input ai-dj-select"
										value={aiDjProvider}
										onchange={onAiDjProviderChange}
										disabled={busy}
									>
										<option value="auto">Auto</option>
										{#each aiDjCapabilities.providers as provider (provider.id)}
											<option value={provider.id} disabled={!provider.available}>
												{provider.label}{provider.available
													? ''
													: provider.quota_blocked
														? ' (quota reached)'
														: ' (not configured)'}
											</option>
										{/each}
									</select>
								</div>
								<div class="ai-dj-option">
									<label class="strong tiny" for="host-ai-dj-language">Language</label>
									<select
										id="host-ai-dj-language"
										class="input ai-dj-select"
										value={aiDjLanguage}
										onchange={onAiDjLanguageChange}
										disabled={busy || aiDjLanguageOptions.length === 0}
									>
										{#each aiDjLanguageOptions as language (language)}
											<option value={language}>{aiDjLanguageLabels[language] ?? language}</option>
										{/each}
									</select>
								</div>
								<div class="ai-dj-option">
									<label class="strong tiny" for="host-ai-dj-phases">DJ speaks on</label>
									<select
										id="host-ai-dj-phases"
										class="input ai-dj-select"
										value={aiDjPhases}
										onchange={onAiDjPhasesChange}
										disabled={busy}
									>
										{#each aiDjCapabilities.phases as phase (phase)}
											<option value={phase}>{aiDjPhaseLabels[phase] ?? phase}</option>
										{/each}
									</select>
								</div>
								<div class="ai-dj-option">
									<label class="strong tiny" for="host-ai-dj-style">DJ style</label>
									<select
										id="host-ai-dj-style"
										class="input ai-dj-select"
										value={aiDjStyle}
										onchange={onAiDjStyleChange}
										disabled={busy}
									>
										{#each aiDjCapabilities.styles as style (style)}
											<option value={style}>{aiDjStyleLabels[style] ?? style}</option>
										{/each}
									</select>
								</div>
								<div class="ai-dj-option">
									<label class="strong tiny" for="host-ai-dj-gender">DJ voice</label>
									<select
										id="host-ai-dj-gender"
										class="input ai-dj-select"
										value={aiDjGender}
										onchange={onAiDjGenderChange}
										disabled={busy || aiDjGenderOptions.length === 0}
									>
										{#each aiDjGenderOptions as gender (gender)}
											<option value={gender}>{aiDjGenderLabels[gender] ?? gender}</option>
										{/each}
									</select>
								</div>
							</div>
						{/if}
						<button class="btn btn-danger btn-small icon-label" onclick={endRoom} disabled={busy}>
							<Icon name="stop" size={14} /> End room
						</button>
						<div class="tiny muted">
							{status === 'open' ? 'Connected to room updates.' : 'Reconnecting to room updates…'}
						</div>
					</section>
					<section class="card">
						<div class="card-title">
							<span class="row"><Icon name="history" size={16} /> Recently played</span>
							<span class="pill">{room?.history?.length ?? 0}</span>
						</div>
						{#if !room?.history?.length}
							<div class="small muted">Finished songs will appear here.</div>
						{:else}
							<div>
								{#each room.history as entry (entry.id)}
									<div class="queue-item history-item">
										<img
											class="thumbnail"
											src={entry.thumbnail_url}
											alt=""
											loading="lazy"
											onerror={(event) => {
												(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
											}}
										/>
										<div class="grow">
											<div class="title"><Marquee text={entry.title} speed={32} /></div>
											<div class="meta">
												{entry.added_by} · {historyReason(entry.reason)}
												{#if entry.score !== null && entry.score !== undefined}
													· {entry.score} pts
												{/if}
											</div>
										</div>
										<button
											class="btn btn-small icon-label"
											onclick={() => requeueHistory(entry.video_id)}
											disabled={busy}
											title="Re-queue song"
										>
											<Icon name="play" size={13} /> Re-queue
										</button>
									</div>
								{/each}
							</div>
						{/if}
					</section>
				</div>
			</div>
		{:else if tab === 'search'}
			<div class="host-tab-view">
				<section class="card host-search-card">
					<div class="card-title">
						<span class="row"><Icon name="search" size={16} /> Add a song</span>
					</div>
					<SearchPanel
						search={searchSongs}
						add={addSong}
						persistKey={`host:${code}`}
						inQueue={activeOwnedSongIds}
						queuedByOthers={queuedByOthers}
						playingByOthers={playingByOthers}
						nowPlayingOwnedId={nowPlayingOwnedId}
						suggest={(query) => api.hostSuggest(code, pin, query)}
						onAddError={showError}
					/>
				</section>
			</div>
		{:else}
			<div class="host-grid">
				<div class="stack">
					{#if room?.settings.strict_join || (room?.join_requests?.length ?? 0) > 0}
						<section class="card stack">
							<div class="card-title">
								<span class="row"><Icon name="shield" size={16} /> Join requests</span>
								<span class="pill">{room?.join_requests?.length ?? 0}</span>
							</div>
							{#if !room?.join_requests?.length}
								<div class="empty">
									<div class="empty-icon"><Icon name="users" size={24} /></div>
									No one waiting to join.
								</div>
							{:else}
								<div class="host-guest-list">
									{#each room.join_requests ?? [] as request (request.id)}
										<div class="queue-item host-guest-item">
											<span class="guest-avatar" aria-hidden="true">{guestInitial(request.name)}</span>
											<div class="grow">
												<div class="title strong">{request.name}</div>
												<div class="meta">Waiting for approval</div>
											</div>
											<div class="row host-join-actions">
												<button
													class="btn btn-success btn-small icon-label"
													onclick={() => approveJoin(request.id, request.name)}
													disabled={busy}
												>
													<Icon name="check" size={14} /> Admit
												</button>
												<button
													class="btn btn-danger btn-small icon-label"
													onclick={() => denyJoin(request.id, request.name)}
													disabled={busy}
												>
													<Icon name="x" size={14} /> Deny
												</button>
											</div>
										</div>
									{/each}
								</div>
							{/if}
						</section>
					{/if}
					<section class="card stack">
						<div class="card-title">
							<span class="row"><Icon name="users" size={16} /> Guests</span>
							<span class="pill">{room?.guest_count ?? 0}/{room?.max_guests ?? 20}</span>
						</div>
						{#if guests.length === 0}
							<div class="empty">
								<div class="empty-icon"><Icon name="users" size={24} /></div>
								No guests have joined yet.
							</div>
						{:else}
							<div class="host-guest-list">
								{#each guests as guest (guest.id)}
									<div class="queue-item host-guest-item">
										<span class="guest-avatar" aria-hidden="true">{guestInitial(guest.name)}</span>
										<div class="grow">
											<div class="title strong">{guest.name}</div>
											<div class="meta host-guest-status">
												{#if guest.singing}
													<span class="guest-singing"><span class="pulse-dot"></span> Singing now</span>
												{/if}
												{#if room?.settings.first_come_first_served}
													{#if guest.singing}<span aria-hidden="true">·</span>{/if}
													<span class="quota-inline" title={`${guest.queued} queued`}>
														<Icon name="music" size={12} />
														<span>{guest.queued}</span>
														<span class="sr-only"> queued</span>
													</span>
												{:else}
													{#if guest.singing}<span aria-hidden="true">·</span>{/if}
													<span
														class="quota-inline guest-quota-usage"
														class:at-limit={guest.queued + (guest.singing ? 1 : 0) >=
															(room?.settings.guest_song_limit ?? 10)}
														title={`${guest.queued + (guest.singing ? 1 : 0)}/${room?.settings.guest_song_limit ?? 10} active`}
													>
														<Icon name="music" size={12} />
														<span
															>{guest.queued + (guest.singing ? 1 : 0)}/{room?.settings
																.guest_song_limit ?? 10}</span
														>
														<span class="sr-only"> active</span>
													</span>
												{/if}
											</div>
										</div>
										<button
											class="btn btn-danger btn-small icon-label"
											onclick={() => kickGuest(guest)}
											disabled={busy}
											aria-label={`Kick ${guest.name}`}
										>
											<Icon name="x" size={14} /> Kick
										</button>
									</div>
								{/each}
							</div>
						{/if}
						<button
							class="btn btn-danger btn-small icon-label"
							onclick={clearGuests}
							disabled={busy || guests.length === 0}
						>
							<Icon name="trash" size={14} /> Clear guest sessions
						</button>
					</section>
					<section class="card stack">
						<div class="card-title"><span class="row"><Icon name="users" size={16} /> Queue rules</span></div>
						<div class="toggle-row">
							<div>
								<div class="strong small">Require join approval</div>
								<div class="tiny muted">Guests wait until you or an admin admits them</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.strict_join}
								aria-label="Toggle join approval"
								aria-pressed={!!room?.settings.strict_join}
								onclick={toggleStrictJoin}
								disabled={busy}
							></button>
						</div>
						<div class="toggle-row">
							<div>
								<div class="strong small">First come, first served</div>
								<div class="tiny muted">No per-guest limit; play songs in the order added</div>
							</div>
							<button
								class="switch"
								class:on={room?.settings.first_come_first_served}
								aria-label="Toggle first come, first served"
								aria-pressed={!!room?.settings.first_come_first_served}
								onclick={toggleFirstCome}
								disabled={busy}
							></button>
						</div>
						{#if !room?.settings.first_come_first_served}
							<div class="queue-rule-row">
								<label class="strong small" for="host-guest-limit">Songs per guest</label>
								<select
									id="host-guest-limit"
									class="input queue-rule-select"
									value={String(room?.settings.guest_song_limit ?? 10)}
									onchange={onSongLimitChange}
									disabled={busy}
								>
									{#each songLimitOptions as option (option)}
										<option value={String(option)}>{option}</option>
									{/each}
								</select>
							</div>
							<div class="queue-rule-row">
								<label class="strong small" for="host-turn-size">Songs per turn</label>
								<select
									id="host-turn-size"
									class="input queue-rule-select"
									value={String(room?.settings.songs_per_turn ?? 2)}
									onchange={onSongsPerTurnChange}
									disabled={busy}
								>
									{#each turnSizeOptions as option (option)}
										<option value={String(option)}>{option}</option>
									{/each}
								</select>
							</div>
						{/if}
					</section>
				</div>
				<div class="stack">
					<section class="card stack">
						<div class="card-title">
							<span class="row"><Icon name="qr" size={16} /> Invite guests</span>
						</div>
						<div class="qr-frame" class:hidden-qr={room && !room.settings.qr_visible}>
							<img src={`/api/rooms/${code}/qr.svg`} alt={`QR code to join room ${code}`} />
						</div>
						<div class="small muted invite-copy">
							{#if room?.settings.qr_visible}
								Scan to join, or open the link below.
							{:else}
								TV QR is hidden. Joins are {room?.settings.joins_locked ? 'locked' : 'still open'}.
							{/if}
						</div>
						<button class="btn btn-small icon-label btn-block" onclick={copyJoinUrl} title={joinUrl}>
							<Icon name={copied ? 'check' : 'copy'} size={14} />
							{#if copied}Copied!{:else}Copy join link{/if}
						</button>
						<div class="join-url small">{joinUrl}</div>
						<div class="row spread pin-row">
							<span class="small muted row"><Icon name="lock" size={14} /> Host PIN</span>
							<button class="pin-copy" onclick={copyHostPin} title="Copy host PIN">
								<span class="pin-display">{copiedPin ? 'Copied!' : hostPinDisplay}</span>
								<Icon name={copiedPin ? 'check' : 'copy'} size={14} />
							</button>
						</div>
					</section>
				</div>
			</div>
		{/if}

		<nav class="bottom-nav host-nav" aria-label="Host navigation">
			<button
				class:active={tab === 'home'}
				onclick={() => switchTab('home')}
				aria-current={tab === 'home' ? 'page' : undefined}
			>
				<Icon name="home" size={19} /> Home
			</button>
			<button
				class:active={tab === 'search'}
				onclick={() => switchTab('search')}
				aria-current={tab === 'search' ? 'page' : undefined}
			>
				<Icon name="search" size={19} /> Search
			</button>
			<button
				class:active={tab === 'guests'}
				onclick={() => switchTab('guests')}
				aria-current={tab === 'guests' ? 'page' : undefined}
			>
				<Icon name="users" size={19} /> Guests
			</button>
		</nav>

		<ConfirmDialog
			bind:open={confirmOpen}
			title={pendingConfirm?.title ?? ''}
			message={pendingConfirm?.message ?? ''}
			confirmLabel={pendingConfirm?.confirmLabel ?? 'Confirm'}
			danger={true}
			onconfirm={() => {
				const action = pendingConfirm?.action;
				pendingConfirm = null;
				if (action) void action();
			}}
			oncancel={() => (pendingConfirm = null)}
		/>
	</main>
{/if}

<style>
	.code-text {
		letter-spacing: 0.12em;
		color: var(--cyan);
	}

	.center-screen .landing-hero {
		align-items: center;
		text-align: center;
	}

	.host-shell {
		padding-bottom: calc(6.9rem + env(safe-area-inset-bottom, 0px));
	}

	.host-grid > * {
		min-width: 0;
	}

	.now-playing-card,
	.now-main,
	.now-main .grow,
	.now-title {
		min-width: 0;
	}

	.host-nav {
		grid-template-columns: repeat(3, 1fr);
	}

	.host-tab-view {
		width: min(760px, 100%);
		margin: 0 auto;
	}

	.host-search-card {
		width: 100%;
	}

	.host-guest-list {
		display: flex;
		flex-direction: column;
	}

	.host-guest-item {
		align-items: center;
		gap: 0.65rem;
		flex-wrap: wrap;
	}

	.guest-avatar {
		width: 2.3rem;
		height: 2.3rem;
		border-radius: 999px;
		display: grid;
		place-items: center;
		flex: 0 0 auto;
		font-weight: 800;
		color: #fff;
		background: linear-gradient(145deg, rgba(255, 79, 163, 0.28), rgba(139, 92, 246, 0.18));
		border: 1px solid rgba(255, 255, 255, 0.16);
	}

	.host-guest-item .btn {
		margin-left: auto;
	}

	.host-join-actions {
		flex: 0 0 auto;
		gap: 0.4rem;
	}

	.host-guest-item .host-join-actions .btn {
		margin-left: 0;
	}

	.host-guest-status {
		display: flex;
		align-items: center;
		gap: 0.3rem;
		flex-wrap: wrap;
	}

	.guest-singing {
		display: inline-flex;
		align-items: center;
		gap: 0.25rem;
		color: var(--green);
		font-weight: 700;
	}

	.control-stack {
		display: flex;
		flex-direction: column;
		gap: 0.55rem;
	}

	.secondary-controls {
		grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
	}

	.secondary-controls .btn {
		min-height: 2.45rem;
		font-size: 0.78rem;
	}

	.host-score-stars {
		display: inline-flex;
		align-items: center;
		gap: 0.12rem;
	}

	.host-star {
		display: inline-flex;
		color: rgba(255, 255, 255, 0.24);
	}

	.host-star.filled {
		color: var(--yellow);
	}

	.now-main {
		display: flex;
		gap: 0.75rem;
		align-items: center;
	}

	.now-thumb {
		width: 6rem;
		height: 3.4rem;
	}

	.now-title {
		font-size: 1.02rem;
		font-weight: 750;
		line-height: 1.3;
	}

	.join-url {
		word-break: break-all;
		text-align: center;
		color: var(--muted);
	}

	.pin-display {
		font-weight: 850;
		letter-spacing: 0.18em;
		color: var(--cyan);
		font-size: 1rem;
	}

	.pin-row {
		padding-top: 0.15rem;
	}

	.pin-copy {
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
		border: 1px solid rgba(49, 217, 245, 0.25);
		background: rgba(49, 217, 245, 0.08);
		color: var(--cyan);
		border-radius: 999px;
		padding: 0.25rem 0.6rem;
		cursor: pointer;
	}

	.pin-copy:hover {
		background: rgba(49, 217, 245, 0.14);
	}

	.queue-rule-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
	}

	.secondary-controls .btn.is-muted {
		border-color: rgba(251, 113, 133, 0.5);
		background: rgba(251, 113, 133, 0.14);
		color: #fda4af;
	}

	.queue-rule-select {
		width: 5.25rem;
		min-height: 2.4rem;
		padding: 0.45rem 0.6rem;
		flex: 0 0 auto;
	}

	.host-header {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 0.55rem 0.8rem;
	}

	.host-header-status {
		justify-content: flex-end;
	}

	.host-leave-btn {
		justify-self: end;
	}

	@media (max-width: 560px) {
		.hide-sm {
			display: none;
		}

		.host-header {
			grid-template-columns: minmax(0, 1fr) auto;
		}

		.host-header-status {
			grid-column: 1 / -1;
			grid-row: 2;
			justify-content: flex-start;
		}

		.host-header .row-wrap {
			justify-content: flex-start;
		}

		.host-shell .card-title {
			flex-wrap: wrap;
		}

		.now-playing-card .card-title .row-wrap {
			justify-content: flex-start;
		}

		.primary-controls,
		.secondary-controls {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}

		.host-search-card {
			padding: 0.9rem;
		}

		.host-guest-item .btn {
			margin-left: 0;
		}
	}

	/* Visual refinement pass */

	.host-shell {
		width: min(1220px, 100%);
		padding-top: 1.15rem;
	}

	.host-header {
		gap: 0.6rem 0.85rem;
		margin-bottom: 1.15rem;
		padding: 0.7rem 0.85rem;
		border-radius: 20px;
		border: 1px solid rgba(255, 255, 255, 0.12);
		background: linear-gradient(145deg, rgba(255, 255, 255, 0.075), rgba(255, 255, 255, 0.025));
		box-shadow: var(--shadow-card);
		backdrop-filter: blur(16px) saturate(1.08);
	}

	.host-header .brand {
		gap: 0.55rem;
		min-width: 0;
	}

	.host-header .brand img {
		width: 2.1rem;
		height: 2.1rem;
		border-radius: 0.68rem;
	}

	.host-header-status {
		gap: 0.38rem;
	}

	.host-header-status .room-code-chip {
		min-height: 2.15rem;
		background: rgba(255, 255, 255, 0.055);
	}

	.host-header-status .pill {
		min-height: 2rem;
		font-size: 0.64rem;
	}

	.host-leave-btn {
		color: var(--muted);
	}

	.host-tab-view {
		width: min(820px, 100%);
	}

	.host-search-card .card-title {
		margin-bottom: 0.75rem;
	}

	.invite-copy {
		text-align: center;
		line-height: 1.5;
	}

	.host-shell .now-main {
		gap: 0.85rem;
	}

	.host-shell .now-thumb {
		width: 6.5rem;
		height: 3.65rem;
		border-radius: 0.78rem;
	}

	.host-shell .now-title {
		font-size: 1.06rem;
		letter-spacing: -0.012em;
	}

	.host-shell .join-url {
		font-size: 0.78rem;
		line-height: 1.45;
	}

	.host-shell .pin-row {
		padding-top: 0.35rem;
	}

	.host-shell .host-guest-item {
		padding: 0.7rem 0.2rem;
	}

	.guest-avatar {
		width: 2.45rem;
		height: 2.45rem;
		font-size: 0.85rem;
		box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.15);
	}

	@media (max-width: 700px) {
		.host-header {
			gap: 0.55rem 0.65rem;
			padding: 0.65rem 0.7rem;
			border-radius: 18px;
		}

		.host-header-status .pill {
			min-height: 1.85rem;
		}

		.host-search-card .card-title {
			margin-bottom: 0.65rem;
		}
	}
</style>
