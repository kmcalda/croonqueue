<script lang="ts">
	import { onMount } from 'svelte';
	import * as api from '#lib/api';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import SingerPill from '#lib/components/SingerPill.svelte';
	import { copyText, formatMs } from '#lib/format';
	import {
		buildQueueTurns,
		buildVisibleQueueTurns
	} from '#lib/queueTurns';
	import type {
		AdminMe,
		AdminOverview,
		AdminRoomDetail,
		HostCommand
	} from '#lib/types';

	let me = $state<AdminMe | null>(null);
	let overview = $state<AdminOverview | null>(null);
	let detail = $state<AdminRoomDetail | null>(null);
	let selectedCode = $state<string | null>(null);
	let roomTab = $state<'room' | 'guests' | 'queue' | 'history'>('room');
	let loading = $state(true);
	let busy = $state(false);
	let polling = $state(false);
	let manualRefreshing = $state(false);
	let error = $state('');
	let authNotice = $state('');
	let toast = $state('');
	let copiedCode = $state(false);
	let copiedPin = $state(false);
	let copiedLink = $state(false);
	let copiedHostLink = $state(false);
	let showAllAdminQueue = $state(false);
	let confirmOpen = $state(false);
	let pendingConfirm = $state<{
		title: string;
		message: string;
		confirmLabel: string;
		action: () => void | Promise<void>;
	} | null>(null);
	let pollTimer: ReturnType<typeof setInterval> | null = null;
	let toastTimer: ReturnType<typeof setTimeout> | null = null;
	let lastOverviewJson = '';
	let lastDetailJson = '';

	const rooms = $derived(overview?.rooms ?? []);
	const selectedSummary = $derived(rooms.find((item) => item.code === selectedCode) ?? null);
	const activeDetail = $derived(
		selectedCode && detail && detail.code === selectedCode ? detail : null
	);
	const hostLoginEnabled = $derived(activeDetail?.room.host_login_enabled !== false);
	const aiDjCapabilities = $derived(activeDetail?.ai_dj_capabilities ?? null);
	const aiDjProvider = $derived(activeDetail?.room.settings.ai_dj_provider ?? 'fish');
	const aiDjLanguage = $derived(activeDetail?.room.settings.ai_dj_language ?? 'taglish');
	const aiDjStyle = $derived(activeDetail?.room.settings.ai_dj_style ?? 'random');
	const aiDjGender = $derived(activeDetail?.room.settings.ai_dj_gender ?? 'female');
	const aiDjPhases = $derived(activeDetail?.room.settings.ai_dj_phases ?? 'both');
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
	const aiDjGenderLabels: Record<string, string> = { female: 'Female', male: 'Male' };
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
	const roomProgressPercent = $derived(
		activeDetail && activeDetail.room.playback_duration_ms > 0
			? Math.min(
					100,
					Math.max(
						0,
						(activeDetail.room.playback_position_ms / activeDetail.room.playback_duration_ms) * 100
					)
				)
			: 0
	);
	const ADMIN_COLLAPSED_TURNS = 4;
	const ADMIN_COLLAPSED_ITEMS = 12;
	const adminQueueTurns = $derived(
		buildQueueTurns(activeDetail?.room.queue ?? [], activeDetail?.room.rotation_turns)
	);
	const adminQueueCollapsible = $derived(
		adminQueueTurns.length > ADMIN_COLLAPSED_TURNS ||
			(activeDetail?.room.queue.length ?? 0) > ADMIN_COLLAPSED_ITEMS
	);
	const visibleAdminQueueTurns = $derived(
		showAllAdminQueue
			? adminQueueTurns
			: buildVisibleQueueTurns(
					activeDetail?.room.queue ?? [],
					activeDetail?.room.rotation_turns,
					ADMIN_COLLAPSED_ITEMS,
					ADMIN_COLLAPSED_TURNS
				).turns
	);

	onMount(() => {
		const params = new URLSearchParams(window.location.search);
		const urlError = params.get('error');
		if (urlError === 'forbidden') {
			authNotice = 'That GitHub account is not authorized for the admin panel.';
			window.history.replaceState({}, '', '/admin');
		} else if (urlError === 'github') {
			authNotice = 'GitHub login was cancelled or failed.';
			window.history.replaceState({}, '', '/admin');
		}
		const onVisibilityChange = () => {
			if (document.visibilityState === 'visible' && me?.authenticated) {
				void refreshAll(false);
			}
		};
		document.addEventListener('visibilitychange', onVisibilityChange);
		void init();
		return () => {
			document.removeEventListener('visibilitychange', onVisibilityChange);
			stopPolling();
			if (toastTimer) clearTimeout(toastTimer);
		};
	});

	async function init() {
		loading = true;
		error = '';
		try {
			me = await api.adminMe();
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not check admin session';
		} finally {
			loading = false;
		}
		if (me?.authenticated) {
			await refreshAll(true);
			startPolling();
		}
	}

	function startPolling() {
		stopPolling();
		pollTimer = setInterval(() => {
			void refreshAll(false);
		}, 3000);
	}

	function stopPolling() {
		if (pollTimer) {
			clearInterval(pollTimer);
			pollTimer = null;
		}
	}

	function applyOverview(next: AdminOverview) {
		overview = next;
		lastOverviewJson = JSON.stringify(next);
	}

	function applyDetail(next: AdminRoomDetail | null) {
		detail = next;
		lastDetailJson = next ? JSON.stringify(next) : '';
	}

	async function manualRefresh() {
		if (manualRefreshing) return;
		manualRefreshing = true;
		try {
			await refreshAll(true);
		} finally {
			manualRefreshing = false;
		}
	}

	async function refreshAll(showErrors: boolean) {
		if (polling || !me?.authenticated) return;
		if (
			!showErrors &&
			(busy ||
				confirmOpen ||
				(typeof document !== 'undefined' && document.visibilityState !== 'visible'))
		) {
			return;
		}
		polling = true;
		try {
			const next = await api.adminOverview();
			const nextJson = JSON.stringify(next);
			if (nextJson !== lastOverviewJson) {
				overview = next;
				lastOverviewJson = nextJson;
			}
			if (selectedCode) {
				if (next.rooms.some((item) => item.code === selectedCode)) {
					const nextDetail = await api.adminRoom(selectedCode);
					const detailJson = JSON.stringify(nextDetail);
					if (detailJson !== lastDetailJson) {
						detail = nextDetail;
						lastDetailJson = detailJson;
					}
				} else {
					selectedCode = null;
					applyDetail(null);
				}
			}
			if (showErrors) error = '';
		} catch (err) {
			if (err instanceof api.ApiError && err.status === 401) {
				me = { ...(me ?? { enabled: true }), authenticated: false };
				overview = null;
				lastOverviewJson = '';
				selectedCode = null;
				roomTab = 'room';
				applyDetail(null);
				stopPolling();
				authNotice = 'Admin session expired. Sign in with GitHub again.';
			} else if (showErrors) {
				error = err instanceof Error ? err.message : 'Could not load admin data';
			}
		} finally {
			polling = false;
		}
	}

	async function selectRoom(code: string) {
		selectedCode = code;
		roomTab = 'room';
		showAllAdminQueue = false;
		error = '';
		lastDetailJson = '';
		try {
			const next = await api.adminRoom(code);
			applyDetail(next);
			if (typeof window !== 'undefined' && window.matchMedia('(max-width: 900px)').matches) {
				window.scrollTo({ top: 0 });
			}
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not load room';
		}
	}

	function closeDetail() {
		selectedCode = null;
		roomTab = 'room';
		showAllAdminQueue = false;
		applyDetail(null);
	}

	function setRoomTab(tab: 'room' | 'guests' | 'queue' | 'history') {
		roomTab = tab;
		if (typeof window !== 'undefined' && window.matchMedia('(max-width: 900px)').matches) {
			window.scrollTo({ top: 0 });
		}
	}

	async function runCommand(command: HostCommand) {
		if (!selectedCode || busy) return;
		busy = true;
		error = '';
		try {
			applyDetail(await api.adminCommand(selectedCode, command));
			applyOverview(await api.adminOverview());
			showToast(commandLabel(command));
		} catch (err) {
			error = err instanceof Error ? err.message : 'Admin command failed';
		} finally {
			busy = false;
		}
	}

	async function removeQueuedSong(itemId: string) {
		if (!selectedCode || busy) return;
		busy = true;
		error = '';
		try {
			applyDetail(await api.adminCommand(selectedCode, { command: 'remove', item_id: itemId }));
			applyOverview(await api.adminOverview());
			showToast('Removed from queue');
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not remove song';
		} finally {
			busy = false;
		}
	}

	async function kickGuest(guestId: string, name: string) {
		if (!selectedCode || busy) return;
		busy = true;
		error = '';
		try {
			applyDetail(await api.adminKickGuest(selectedCode, guestId));
			applyOverview(await api.adminOverview());
			showToast(`Kicked ${name}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not kick guest';
		} finally {
			busy = false;
		}
	}

	async function toggleStrictJoin() {
		if (!selectedCode || busy || !activeDetail) return;
		await runCommand({
			command: 'set_strict_join',
			strict_join: !activeDetail.room.settings.strict_join
		});
	}

	async function toggleHostLogin() {
		if (!selectedCode || busy || !activeDetail) return;
		const code = selectedCode;
		if (hostLoginEnabled) {
			pendingConfirm = {
				title: `Block host login for room ${code}?`,
				message:
					'This disconnects the active host panel and rotates the host PIN. Admin controls remain available. You can turn host login back on later.',
				confirmLabel: 'Block host login',
				action: () => setHostLogin(code, false)
			};
			confirmOpen = true;
			return;
		}
		await setHostLogin(code, true);
	}

	async function setHostLogin(code: string, enabled: boolean) {
		busy = true;
		error = '';
		try {
			const updated = await api.adminSetHostLogin(code, enabled);
			if (selectedCode === code) applyDetail(updated);
			applyOverview(await api.adminOverview());
			showToast(enabled ? 'Host login enabled' : 'Host login blocked · host PIN rotated');
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not update host login';
		} finally {
			busy = false;
		}
	}

	async function toggleAiDj() {
		if (!selectedCode || busy || !activeDetail) return;
		await runCommand({
			command: 'set_ai_dj',
			ai_dj_enabled: !activeDetail.room.settings.ai_dj_enabled
		});
	}

	async function onAiDjProviderChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_provider', ai_dj_provider: select.value });
		select.value = activeDetail?.room.settings.ai_dj_provider ?? 'fish';
	}

	async function onAiDjLanguageChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_language', ai_dj_language: select.value });
		select.value = activeDetail?.room.settings.ai_dj_language ?? 'taglish';
	}

	async function onAiDjStyleChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_style', ai_dj_style: select.value });
		select.value = activeDetail?.room.settings.ai_dj_style ?? 'random';
	}

	async function onAiDjGenderChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_gender', ai_dj_gender: select.value });
		select.value = activeDetail?.room.settings.ai_dj_gender ?? 'female';
	}

	async function onAiDjPhasesChange(event: Event) {
		const select = event.currentTarget as HTMLSelectElement;
		await runCommand({ command: 'set_ai_dj_phases', ai_dj_phases: select.value });
		select.value = activeDetail?.room.settings.ai_dj_phases ?? 'both';
	}

	async function approveJoin(requestId: string, name: string) {
		if (!selectedCode || busy) return;
		busy = true;
		error = '';
		try {
			applyDetail(await api.adminApproveJoin(selectedCode, requestId));
			applyOverview(await api.adminOverview());
			showToast(`${name} admitted`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not admit guest';
		} finally {
			busy = false;
		}
	}

	async function denyJoin(requestId: string, name: string) {
		if (!selectedCode || busy) return;
		busy = true;
		error = '';
		try {
			applyDetail(await api.adminDenyJoin(selectedCode, requestId));
			applyOverview(await api.adminOverview());
			showToast(`Declined ${name}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not decline request';
		} finally {
			busy = false;
		}
	}

	function askKickHost() {
		if (!selectedCode) return;
		const code = selectedCode;
		pendingConfirm = {
			title: `Kick host from room ${code}?`,
			message:
				'This disconnects the active host panel and generates a new host PIN. The TV updates automatically.',
			confirmLabel: 'Kick host',
			action: () => kickHost(code)
		};
		confirmOpen = true;
	}

	async function kickHost(code: string) {
		busy = true;
		error = '';
		try {
			const updated = await api.adminKickHost(code);
			if (selectedCode === code) applyDetail(updated);
			applyOverview(await api.adminOverview());
			showToast(`Host kicked · new PIN ${updated.host_pin}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not kick host';
		} finally {
			busy = false;
		}
	}

	function askEndRoom() {
		if (!selectedCode) return;
		const code = selectedCode;
		pendingConfirm = {
			title: `End room ${code}?`,
			message:
				'This removes the room immediately and disconnects the TV, host panel, and all guests.',
			confirmLabel: 'End room',
			action: () => endRoom(code)
		};
		confirmOpen = true;
	}

	async function endRoom(code: string) {
		busy = true;
		error = '';
		try {
			await api.adminEndRoom(code);
			if (selectedCode === code) {
				selectedCode = null;
				roomTab = 'room';
				applyDetail(null);
			}
			applyOverview(await api.adminOverview());
			showToast(`Ended room ${code}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not end room';
		} finally {
			busy = false;
		}
	}

	async function logout() {
		try {
			await api.adminLogout();
		} catch {
			// ignore logout network failures
		}
		stopPolling();
		me = { enabled: true, authenticated: false };
		overview = null;
		lastOverviewJson = '';
		applyDetail(null);
		selectedCode = null;
		roomTab = 'room';
		authNotice = '';
		error = '';
	}

	function commandLabel(command: HostCommand): string {
		switch (command.command) {
			case 'play':
				return 'Playback started';
			case 'pause':
				return 'Playback paused';
			case 'skip':
				return 'Skipped song';
			case 'stop':
				return 'Playback stopped';
			case 'set_strict_join':
				return command.strict_join ? 'Join approval required' : 'Open joining restored';
			case 'set_muted':
				return command.muted ? 'TV muted' : 'TV unmuted';
			case 'set_ai_dj':
				return command.ai_dj_enabled ? 'AI DJ enabled' : 'AI DJ disabled';
			case 'set_ai_dj_provider':
				return `AI DJ provider: ${command.ai_dj_provider ?? 'auto'}`;
			case 'set_ai_dj_language':
				return `AI DJ language: ${command.ai_dj_language ?? ''}`;
			case 'set_ai_dj_style':
				return `AI DJ style: ${command.ai_dj_style ?? ''}`;
			case 'set_ai_dj_gender':
				return `AI DJ voice: ${command.ai_dj_gender ?? ''}`;
			case 'set_ai_dj_phases':
				return `AI DJ speaks on: ${command.ai_dj_phases ?? 'both'}`;
			case 'clear_queue':
				return 'Queue cleared';
			default:
				return 'Command sent';
		}
	}

	async function copyRoomCode() {
		if (!activeDetail) return;
		if (await copyText(activeDetail.code)) {
			copiedCode = true;
			setTimeout(() => (copiedCode = false), 1500);
		}
	}

	async function copyPin() {
		if (!activeDetail) return;
		if (await copyText(activeDetail.host_pin)) {
			copiedPin = true;
			setTimeout(() => (copiedPin = false), 1500);
		}
	}

	async function copyJoinLink() {
		if (!activeDetail) return;
		if (await copyText(activeDetail.join_url)) {
			copiedLink = true;
			setTimeout(() => (copiedLink = false), 1500);
		}
	}

	async function copyHostLink() {
		if (!activeDetail) return;
		if (await copyText(activeDetail.host_url)) {
			copiedHostLink = true;
			setTimeout(() => (copiedHostLink = false), 1500);
		}
	}

	function showToast(message: string) {
		toast = message;
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 2200);
	}

	function phaseLabel(room: {
		phase: string;
		playback?: string | null;
		countdown_seconds?: number;
	}): string {
		switch (room.phase) {
			case 'IDLE':
				return 'Waiting';
			case 'INTRO':
				return room.countdown_seconds === undefined
					? 'Intro'
					: `Intro · ${room.countdown_seconds}s`;
			case 'NEXT':
				return room.countdown_seconds === undefined
					? 'Next singer'
					: `Next singer · ${room.countdown_seconds}s`;
			case 'PLAYBACK':
				return room.playback === 'PAUSED' ? 'Paused' : 'Playing';
			case 'SCORE':
				return room.countdown_seconds === undefined
					? 'Score'
					: `Score · ${room.countdown_seconds}s`;
			default:
				return room.phase;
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

	function formatClock(epochSeconds: number): string {
		try {
			return new Date(epochSeconds * 1000).toLocaleTimeString([], {
				hour: '2-digit',
				minute: '2-digit'
			});
		} catch {
			return '';
		}
	}

	function initial(name: string): string {
		return (name.trim()[0] || '?').toUpperCase();
	}

	function avatarVariant(seed: string): number {
		let hash = 0;
		for (let index = 0; index < seed.length; index += 1) {
			hash = (hash * 31 + seed.charCodeAt(index)) >>> 0;
		}
		return hash % 4;
	}
</script>

<svelte:head><title>Admin — CroonQueue</title></svelte:head>

<main class="admin-shell" class:has-room-tabs={!!activeDetail}>
	<header class="admin-header">
		<div class="admin-header-left">
			<a class="brand admin-brand" href="/" aria-label="CroonQueue home">
				<img src="/app-mark.png" alt="" />
				<span>CroonQueue</span>
			</a>
			<span class="pill pink"><Icon name="shield" size={13} /> Admin</span>
		</div>
		{#if me?.authenticated}
			<div class="admin-header-right">
				<span class="small muted admin-signed-in">Signed in as <strong>{me.login}</strong></span>
				<button type="button" class="btn btn-ghost btn-small icon-label" onclick={logout}>
					<Icon name="logout" size={14} /> Leave
				</button>
			</div>
		{/if}
	</header>

	{#if loading}
		<div class="admin-center card">
			<span class="spinner"></span>
			<span class="small muted">Checking admin session…</span>
		</div>
	{:else if !me?.enabled}
		<div class="card stack admin-login-card">
			<div class="card-title">
				<span class="row"><Icon name="lock" size={16} /> Admin login unavailable</span>
			</div>
			<p class="small muted">
				Set <code>GITHUB_OAUTH_CLIENT_ID</code>, <code>GITHUB_OAUTH_CLIENT_SECRET</code>, and
				<code>SUPER_ADMIN_SESSION_SECRET</code> to enable admin access.
			</p>
			{#if error}<div class="error-box" role="alert">{error}</div>{/if}
			<a class="btn btn-ghost btn-block" href="/">Back to CroonQueue</a>
		</div>
	{:else if !me.authenticated}
		<div class="card stack admin-login-card">
			<div class="card-title">
				<span class="row"><Icon name="shield" size={16} /> Admin access</span>
			</div>
			<p class="small muted">
				Sign in with the authorized GitHub account to inspect active rooms, sessions, guests,
				and hosts.
			</p>
			{#if authNotice}<div class="error-box" role="alert">{authNotice}</div>{/if}
			{#if error}<div class="error-box" role="alert">{error}</div>{/if}
			<a class="btn btn-primary btn-block icon-label" href="/api/admin/auth/github/start">
				<Icon name="shield" size={16} /> Continue with GitHub
			</a>
			<a class="btn btn-ghost btn-block" href="/">Back to CroonQueue</a>
		</div>
	{:else}
		{#if error}<div class="error-box" role="alert">{error}</div>{/if}

		<div class="admin-layout" class:has-selection={!!selectedCode}>
			<div class="stack admin-side">
			<section class="card stack admin-rooms-card">
				<div class="card-title">
					<span class="row"><Icon name="tv" size={16} /> Active rooms</span>
					<div class="row">
						<span class="pill">{rooms.length}</span>
						<button
							type="button"
							class="btn btn-ghost btn-small icon-label"
							onclick={manualRefresh}
							disabled={manualRefreshing}
						>
							<span class:spin={manualRefreshing}><Icon name="shuffle" size={13} /></span>
							Refresh
						</button>
					</div>
				</div>
				{#if rooms.length === 0}
					<div class="empty">
						<div class="empty-icon"><Icon name="tv" size={24} /></div>
						No active rooms right now.
					</div>
				{:else}
					<div class="admin-room-list">
						{#each rooms as item (item.code)}
							<button
								type="button"
								class="admin-room-row"
								class:active={item.code === selectedCode}
								onclick={() => selectRoom(item.code)}
							>
								<span class="admin-room-code">{item.code}</span>
								<span class="admin-room-main">
									<span class="row-wrap admin-room-tags">
										<span class="pill" class:pink={item.phase === 'PLAYBACK'}>
											{#if item.phase === 'IDLE'}<span class="pulse-dot"></span>{/if}
											{phaseLabel({
												phase: item.phase,
												playback: item.playback
											})}
										</span>
										{#if item.muted}<span class="pill red"><Icon name="volume-off" size={12} /> Muted</span>{/if}
										{#if item.host_login_enabled === false}<span class="pill red"><Icon name="lock" size={12} /> Host blocked</span>{/if}
										<span class="mini-conn" class:on={item.tv_connected}>TV</span>
										<span class="mini-conn" class:on={item.host_connected}>Host</span>
										<span class="mini-conn" class:on={item.guest_connections > 0}>Guests {item.guest_connections}</span>
									</span>
									<span class="admin-room-now">
										{#if item.now_playing_title}
											<span class="admin-room-now-title">
												<Marquee
													text={item.now_playing_singer
														? `${item.now_playing_title} · ${item.now_playing_singer}`
														: item.now_playing_title}
													speed={30}
												/>
											</span>
										{:else}
											<span class="muted">Nothing playing</span>
										{/if}
									</span>
									<span class="tiny muted admin-room-meta">
										<span class="admin-room-meta-item" title="Queued songs">
											<Icon name="music" size={12} />
											{item.queue_count}
											<span class="sr-only"> queued</span>
										</span>
										<span class="admin-room-meta-sep" aria-hidden="true">·</span>
										<span class="admin-room-meta-item" title="Guests">
											<Icon name="users" size={12} />
											{item.guest_count}/{item.max_guests}
											<span class="sr-only"> guests</span>
										</span>
										<span class="admin-room-meta-sep" aria-hidden="true">·</span>
										<span
											class="admin-room-meta-item"
											title={`Started ${formatClock(item.created_at)}`}
										>
											<Icon name="timer" size={12} />
											{formatClock(item.created_at)}
											<span class="sr-only"> started</span>
										</span>
									</span>
								</span>
								<span class="admin-room-chevron"><Icon name="chevron-right" size={16} /></span>
							</button>
						{/each}
					</div>
				{/if}
			</section>
			{#if activeDetail}
				<section class="card stack admin-invite-side">
					<div class="card-title">
						<span class="row"><Icon name="lock" size={16} /> Host invite</span>
					</div>
					{#if hostLoginEnabled}
						<div class="admin-invite-grid">
							<div class="qr-frame">
								<img
									src={`/api/admin/rooms/${encodeURIComponent(
										activeDetail.code
									)}/host-qr.svg#${encodeURIComponent(activeDetail.host_pin)}`}
									alt={`QR code to open the host panel for room ${activeDetail.code}`}
								/>
							</div>
							<div class="admin-invite-info">
								<div class="small muted">Scan to open the host panel.</div>
								<div class="tiny muted">Includes the current host PIN.</div>
							</div>
						</div>
						<div class="admin-host-link">
							<div class="row spread">
								<span class="small muted row"><Icon name="lock" size={14} /> Host link</span>
								<button type="button" class="btn btn-ghost btn-small icon-label" onclick={copyHostLink}>
									<Icon name={copiedHostLink ? 'check' : 'copy'} size={13} />
									{copiedHostLink ? 'Copied!' : 'Copy link'}
								</button>
							</div>
							<div class="tiny muted break-all">{activeDetail.host_url}</div>
						</div>
					{:else}
						<div class="empty">
							<div class="empty-icon"><Icon name="lock" size={24} /></div>
							Host login is blocked for this room. Turn it back on to reveal the host invite.
						</div>
					{/if}
				</section>
			{/if}
			</div>

			{#if activeDetail}
				<section class="card stack admin-detail">
					<div class="card-title admin-detail-title">
						<button
							type="button"
							class="btn btn-ghost btn-small icon-label admin-back"
							onclick={closeDetail}
						>
							<Icon name="arrow-left" size={14} /> Rooms
						</button>
						<span class="row">
							<Icon name="settings" size={16} /> Room
							<span class="admin-detail-code">{activeDetail.code}</span>
						</span>
						<button
							type="button"
							class="icon-btn btn btn-ghost btn-small admin-detail-close"
							onclick={closeDetail}
							aria-label="Close room details"
							title="Close details"
						>
							<Icon name="x" size={15} />
						</button>
					</div>

					<div class="row-wrap">
						<span class="pill" class:pink={activeDetail.room.phase === 'PLAYBACK'}>
							{#if activeDetail.room.phase === 'IDLE'}<span class="pulse-dot"></span>{/if}
							{phaseLabel(activeDetail.room)}
						</span>
						<span class="pill" class:red={activeDetail.room.muted}>
							<Icon name={activeDetail.room.muted ? 'volume-off' : 'volume'} size={12} />
							{activeDetail.room.muted ? 'Muted' : 'Sound on'}
						</span>
						<span class="pill" class:green={activeDetail.connections.tv > 0}>TV</span>
						<span class="pill" class:green={activeDetail.connections.host > 0}>Host</span>
						{#if !hostLoginEnabled}
							<span class="pill red"><Icon name="lock" size={12} /> Host login blocked</span>
						{/if}
						<span class="pill" class:green={activeDetail.connections.guest > 0}>
							Guest sockets {activeDetail.connections.guest}
						</span>
					</div>

					{#if roomTab === 'room'}
					<section class="admin-now-card stack">
						<div class="card-title">
							<span class="row"><Icon name="mic" size={16} /> Now playing</span>
							<div class="row-wrap">
								{#if activeDetail.room.now_playing}
									<SingerPill name={activeDetail.room.now_playing.added_by} />
								{/if}
							</div>
						</div>

						{#if activeDetail.room.now_playing}
							<div class="admin-now-main">
								<img
									class="thumbnail admin-now-thumb"
									src={activeDetail.room.now_playing.thumbnail_url}
									alt=""
									onerror={(event) => {
										(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
									}}
								/>
								<div class="grow">
									<div class="admin-now-title">
										<Marquee text={activeDetail.room.now_playing.title} speed={42} />
									</div>
									<div class="small muted">{activeDetail.room.now_playing.channel}</div>
								</div>
							</div>
							{#if activeDetail.room.phase === 'PLAYBACK'}
								<div>
									<div class="progress">
										<div class="progress-bar" style={`width: ${roomProgressPercent}%`}></div>
									</div>
									<div class="row spread tiny muted" style="margin-top: 0.3rem">
										<span>{formatMs(activeDetail.room.playback_position_ms)}</span>
										<span>{formatMs(activeDetail.room.playback_duration_ms)}</span>
									</div>
								</div>
							{:else if activeDetail.room.phase === 'SCORE'}
								<div class="row-wrap">
									<span class="pill yellow">Score {activeDetail.room.score ?? '—'}</span>
									<span class="muted small">· next singer in {activeDetail.room.countdown_seconds}s</span>
								</div>
							{:else if activeDetail.room.phase === 'INTRO' || activeDetail.room.phase === 'NEXT'}
								<div class="small muted">
									Starts in {activeDetail.room.countdown_seconds}s
									{activeDetail.room.countdown_paused ? '· countdown paused' : ''}
								</div>
							{/if}
							{#if activeDetail.room.notice}
								<div class="notice-box small">{activeDetail.room.notice}</div>
							{/if}
						{:else}
							<div class="empty admin-now-empty">
								<div class="empty-icon"><Icon name="music" size={24} /></div>
								{activeDetail.room.queue.length
									? 'Queue is ready. Press Play to start.'
									: 'Waiting for guests to add songs.'}
							</div>
						{/if}

						<div class="admin-controls">
							{#if activeDetail.room.phase === 'PLAYBACK' && activeDetail.room.playback !== 'PAUSED'}
								<button
									type="button"
									class="btn btn-primary btn-small"
									onclick={() => runCommand({ command: 'pause' })}
									disabled={busy}
								>
									<Icon name="pause" size={14} /> Pause
								</button>
							{:else}
								<button
									type="button"
									class="btn btn-primary btn-small"
									onclick={() => runCommand({ command: 'play' })}
									disabled={busy || !(activeDetail.room.now_playing || activeDetail.room.queue.length > 0)}
								>
									<Icon name="play" size={14} /> Play
								</button>
							{/if}
							<button
								type="button"
								class="btn btn-small"
								onclick={() => runCommand({ command: 'skip' })}
								disabled={busy || !activeDetail.room.now_playing || activeDetail.room.phase === 'IDLE'}
							>
								<Icon name="skip" size={14} /> Skip
							</button>
							<button
								type="button"
								class="btn btn-danger btn-small"
								onclick={() => runCommand({ command: 'stop' })}
								disabled={busy || !activeDetail.room.now_playing}
							>
								<Icon name="stop" size={13} /> Stop
							</button>
							<button
								type="button"
								class="btn btn-small"
								onclick={() =>
									runCommand({ command: 'set_muted', muted: !activeDetail.room.muted })}
								disabled={busy}
							>
								<Icon name={activeDetail.room.muted ? 'volume-off' : 'volume'} size={14} />
								{activeDetail.room.muted ? 'Unmute TV' : 'Mute TV'}
							</button>
							<button
								type="button"
								class="btn btn-small admin-clear-btn"
								onclick={() => runCommand({ command: 'clear_queue' })}
								disabled={busy || activeDetail.room.queue.length === 0}
							>
								<Icon name="trash" size={13} /> Clear queue
							</button>
							<button
								type="button"
								class="btn btn-danger btn-small admin-end-btn"
								onclick={askEndRoom}
								disabled={busy}
							>
								<Icon name="stop" size={13} /> End room
							</button>
						</div>
					</section>

					<div class="row-wrap">
						{#if activeDetail.room.settings.first_come_first_served}
							<span class="pill cyan">First come, first served</span>
						{:else}
							<span class="pill">{activeDetail.room.settings.guest_song_limit ?? 10} per guest</span>
							<span class="pill">{activeDetail.room.settings.songs_per_turn ?? 2} per turn</span>
						{/if}
						{#if activeDetail.room.settings.ad_free}<span class="pill cyan">Prefer ad-free</span>{/if}
						{#if activeDetail.room.settings.ai_dj_enabled}<span class="pill cyan">AI DJ on</span>{/if}
						{#if activeDetail.room.settings.joins_locked}<span class="pill red">Joins locked</span>{/if}
						<span class="pill">{activeDetail.room.settings.qr_visible ? 'TV QR shown' : 'TV QR hidden'}</span>
					</div>

					<section class="admin-invite-card stack">
						<div class="toggle-row">
							<div>
								<div class="strong small">Host login</div>
								<div class="tiny muted">
									{#if hostLoginEnabled}
										Allow the host panel to open with the current host PIN
									{:else}
										Host panel access is blocked. Admin controls remain available.
									{/if}
								</div>
							</div>
							<button
								type="button"
								class="switch"
								class:on={hostLoginEnabled}
								aria-label="Toggle host login"
								aria-pressed={hostLoginEnabled}
								onclick={toggleHostLogin}
								disabled={busy}
							></button>
						</div>
					</section>

					<section class="admin-invite-card stack">
						<div class="toggle-row">
							<div>
								<div class="strong small">AI DJ</div>
								<div class="tiny muted">
									{#if activeDetail.ai_dj_available !== false}
										Instant offline voice or online AI host for countdowns and scores on Android TV
									{:else}
										Voice service unavailable on this server
									{/if}
								</div>
							</div>
							<button
								type="button"
								class="switch"
								class:on={activeDetail.room.settings.ai_dj_enabled}
								aria-label="Toggle AI DJ"
								aria-pressed={!!activeDetail.room.settings.ai_dj_enabled}
								onclick={toggleAiDj}
								disabled={busy || activeDetail.ai_dj_available === false}
							></button>
						</div>
						{#if quotaBlockedProvider}
							<div class="ai-dj-notice" role="status">
								{#if quotaFallbackProvider}
									{quotaBlockedProvider.label} quota reached — temporarily using {quotaFallbackProvider.label} until reset.
								{:else if activeDetail.room.settings.ai_dj_enabled}
									{quotaBlockedProvider.label} quota reached — AI DJ unavailable until quota resets.
								{:else}
									{quotaBlockedProvider.label} quota reached — AI DJ stopped until quota resets.
								{/if}
							</div>
						{/if}
						{#if aiDjCapabilities && activeDetail.ai_dj_available !== false && activeDetail.room.settings.ai_dj_enabled}
							<div class="ai-dj-options">
								<div class="ai-dj-option">
									<label class="strong tiny" for="admin-ai-dj-provider">Provider</label>
									<select
										id="admin-ai-dj-provider"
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
									<label class="strong tiny" for="admin-ai-dj-language">Language</label>
									<select
										id="admin-ai-dj-language"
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
									<label class="strong tiny" for="admin-ai-dj-phases">DJ speaks on</label>
									<select
										id="admin-ai-dj-phases"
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
									<label class="strong tiny" for="admin-ai-dj-style">DJ style</label>
									<select
										id="admin-ai-dj-style"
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
									<label class="strong tiny" for="admin-ai-dj-gender">DJ voice</label>
									<select
										id="admin-ai-dj-gender"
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
					</section>

					<div class="admin-credentials">
						<div class="row spread">
							<span class="small muted row"><Icon name="hash" size={14} /> Room code</span>
							<button
								type="button"
								class="room-code-chip"
								onclick={copyRoomCode}
								title="Copy room code"
								aria-label="Copy room code"
							>
								<Icon name={copiedCode ? 'check' : 'copy'} size={13} />
								{copiedCode ? 'Copied!' : activeDetail.code}
							</button>
						</div>
						<div class="row spread admin-host-row">
							<span class="small muted row"><Icon name="lock" size={14} /> Host PIN</span>
							{#if hostLoginEnabled}
								<div class="admin-pin-actions">
									<button type="button" class="pin-copy" onclick={copyPin} title="Copy host PIN">
										<span class="pin-display">{copiedPin ? 'Copied!' : activeDetail.host_pin}</span>
										<Icon name={copiedPin ? 'check' : 'copy'} size={14} />
									</button>
									{#if activeDetail.connections.host > 0}
										<button
											type="button"
											class="btn btn-danger btn-small icon-label"
											onclick={askKickHost}
											disabled={busy}
										>
											<Icon name="logout" size={13} /> Kick host
										</button>
									{/if}
								</div>
							{:else}
								<span class="pill red"><Icon name="lock" size={12} /> Blocked</span>
							{/if}
						</div>
						<div class="row spread">
							<span class="small muted row"><Icon name="qr" size={14} /> Join link</span>
							<button type="button" class="btn btn-ghost btn-small icon-label" onclick={copyJoinLink}>
								<Icon name={copiedLink ? 'check' : 'copy'} size={13} />
								{copiedLink ? 'Copied!' : 'Copy link'}
							</button>
						</div>
						<div class="tiny muted break-all">{activeDetail.join_url}</div>
					</div>
					{:else if roomTab === 'guests'}
					{#if activeDetail.room.settings.strict_join || (activeDetail.room.join_requests?.length ?? 0) > 0}
						<section class="admin-invite-card stack">
							<div class="card-title">
								<span class="row"><Icon name="shield" size={16} /> Join requests</span>
								<span class="pill">{activeDetail.room.join_requests?.length ?? 0}</span>
							</div>
							{#if !activeDetail.room.join_requests?.length}
								<div class="empty">
									<div class="empty-icon"><Icon name="users" size={24} /></div>
									No one waiting to join.
								</div>
							{:else}
								<div class="admin-list">
									{#each activeDetail.room.join_requests ?? [] as request (request.id)}
										<div class="admin-guest-row">
											<span
												class="guest-avatar variant-{avatarVariant(`${request.id}${request.name}`)} online"
												aria-hidden="true"
											>
												{initial(request.name)}
											</span>
											<div class="grow">
												<div class="strong small">{request.name}</div>
												<div class="tiny muted">Waiting for approval</div>
											</div>
											<div class="row admin-join-actions">
												<button
													type="button"
													class="btn btn-success btn-small icon-label"
													onclick={() => approveJoin(request.id, request.name)}
													disabled={busy}
												>
													<Icon name="check" size={13} /> Admit
												</button>
												<button
													type="button"
													class="btn btn-danger btn-small icon-label"
													onclick={() => denyJoin(request.id, request.name)}
													disabled={busy}
												>
													<Icon name="x" size={13} /> Deny
												</button>
											</div>
										</div>
									{/each}
								</div>
							{/if}
						</section>
					{/if}
					<section class="admin-invite-card stack">
						<div class="card-title">
							<span class="row"><Icon name="users" size={16} /> Guests</span>
							<span class="pill">{activeDetail.room.guest_count}/{activeDetail.room.max_guests}</span>
						</div>
						<div class="toggle-row">
							<div>
								<div class="strong small">Require join approval</div>
								<div class="tiny muted">Guests wait until host or admin admits them</div>
							</div>
							<button
								type="button"
								class="switch"
								class:on={activeDetail.room.settings.strict_join}
								aria-label="Toggle join approval"
								aria-pressed={!!activeDetail.room.settings.strict_join}
								onclick={toggleStrictJoin}
								disabled={busy}
							></button>
						</div>
						{#if activeDetail.guests.length === 0}
							<div class="empty">
								<div class="empty-icon"><Icon name="users" size={24} /></div>
								No guests in this room.
							</div>
						{:else}
							<div class="admin-list">
								{#each activeDetail.guests as guest (guest.id)}
									<div class="admin-guest-row">
										<span
											class="guest-avatar variant-{avatarVariant(`${guest.id}${guest.name}`)}"
											class:online={guest.connected}
											class:singing={guest.singing}
											aria-hidden="true"
										>
											{initial(guest.name)}
											<span class="guest-avatar-status" class:on={guest.connected}></span>
										</span>
										<div class="grow">
											<div class="strong small">
												{guest.name}
												<span class="pill" class:green={guest.connected} class:muted-pill={!guest.connected}>
													{guest.connected ? 'Connected' : 'Offline'}
												</span>
											</div>
											<div class="tiny muted admin-guest-meta">
												<span>ID {guest.id.slice(0, 8)}</span>
												<span>·</span>
												{#if guest.singing}
													<span class="admin-guest-singing">
														<span class="pulse-dot"></span> Singing now
													</span>
												{/if}
												{#if activeDetail.room.settings.first_come_first_served}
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
															(activeDetail.room.settings.guest_song_limit ?? 10)}
														title={`${guest.queued + (guest.singing ? 1 : 0)}/${activeDetail.room
															.settings.guest_song_limit ?? 10} active`}
													>
														<Icon name="music" size={12} />
														<span
															>{guest.queued + (guest.singing ? 1 : 0)}/{activeDetail.room.settings
																.guest_song_limit ?? 10}</span
														>
														<span class="sr-only"> active</span>
													</span>
												{/if}
											</div>
										</div>
										<button
											type="button"
											class="btn btn-danger btn-small"
											onclick={() => kickGuest(guest.id, guest.name)}
											disabled={busy}
										>
											<Icon name="x" size={13} /> Kick
										</button>
									</div>
								{/each}
							</div>
						{/if}
					</section>
					<section class="admin-invite-card stack admin-invite-mobile">
						<div class="card-title">
							<span class="row"><Icon name="lock" size={16} /> Host invite</span>
						</div>
						{#if hostLoginEnabled}
							<div class="admin-invite-grid">
								<div class="qr-frame">
									<img
										src={`/api/admin/rooms/${encodeURIComponent(
											activeDetail.code
										)}/host-qr.svg#${encodeURIComponent(activeDetail.host_pin)}`}
										alt={`QR code to open the host panel for room ${activeDetail.code}`}
									/>
								</div>
								<div class="admin-invite-info">
									<div class="small muted">Scan to open the host panel.</div>
									<div class="tiny muted">Includes the current host PIN.</div>
								</div>
							</div>
							<div class="admin-host-link">
								<div class="row spread">
									<span class="small muted row"><Icon name="lock" size={14} /> Host link</span>
									<button type="button" class="btn btn-ghost btn-small icon-label" onclick={copyHostLink}>
										<Icon name={copiedHostLink ? 'check' : 'copy'} size={13} />
										{copiedHostLink ? 'Copied!' : 'Copy link'}
									</button>
								</div>
								<div class="tiny muted break-all">{activeDetail.host_url}</div>
							</div>
						{:else}
							<div class="empty">
								<div class="empty-icon"><Icon name="lock" size={24} /></div>
								Host login is blocked for this room. Turn it back on to reveal the host invite.
							</div>
						{/if}
					</section>
					{:else if roomTab === 'queue'}
					<section class="admin-invite-card stack">
						<div class="card-title">
							<span class="row"><Icon name="music" size={16} /> Up next</span>
							<span class="pill">
								<Icon name="music" size={12} />
								<span>{activeDetail.room.queue.length}</span>
								<span class="sr-only"> queued</span>
							</span>
						</div>
						{#if activeDetail.room.queue.length === 0}
							<div class="empty">
								<div class="empty-icon"><Icon name="sparkles" size={24} /></div>
								No upcoming songs.
							</div>
						{:else}
							<div class="admin-list">
								{#each visibleAdminQueueTurns as turn (turn.turnNumber)}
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
										<div class="admin-compact-row">
											<span class="queue-index">{entry.index + 1}</span>
											<img
												class="thumbnail admin-upnext-thumb"
												src={entry.item.thumbnail_url}
												alt=""
												loading="lazy"
												onerror={(event) => {
													(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
												}}
											/>
											<div class="grow">
												<div class="admin-compact-title">
													<Marquee text={entry.item.title} speed={30} />
												</div>
												<div class="tiny muted">
													{entry.item.channel} · {entry.item.added_by}
												</div>
											</div>
											<button
												type="button"
												class="icon-btn btn btn-ghost btn-small"
												onclick={() => removeQueuedSong(entry.item.id)}
												disabled={busy}
												title="Remove from queue"
												aria-label={`Remove ${entry.item.title} from queue`}
											>
												<Icon name="x" size={15} />
											</button>
										</div>
									{/each}
								{/each}
								{#if adminQueueCollapsible}
									<button
										type="button"
										class="btn btn-ghost btn-small btn-block queue-toggle"
										onclick={() => (showAllAdminQueue = !showAllAdminQueue)}
										aria-expanded={showAllAdminQueue}
									>
										{showAllAdminQueue
											? 'Show fewer songs'
											: `Show all ${activeDetail.room.queue.length} songs`}
									</button>
								{/if}
							</div>
						{/if}
					</section>
					{:else}
					<section class="admin-invite-card stack">
						<div class="card-title">
							<span class="row"><Icon name="history" size={16} /> Recently played</span>
							<span class="pill">{activeDetail.room.history?.length ?? 0} played</span>
						</div>
						{#if !activeDetail.room.history?.length}
							<div class="empty">
								<div class="empty-icon"><Icon name="history" size={24} /></div>
								No history yet.
							</div>
						{:else}
							<div class="admin-list">
								{#each activeDetail.room.history.slice(0, 12) as entry (entry.id)}
									<div class="admin-compact-row">
										<img
											class="thumbnail admin-history-thumb"
											src={entry.thumbnail_url}
											alt=""
											loading="lazy"
											onerror={(event) => {
												(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
											}}
										/>
										<div class="grow">
											<div class="admin-compact-title">
												<Marquee text={entry.title} speed={30} />
											</div>
											<div class="tiny muted">
												{entry.added_by} · {historyReason(entry.reason)}{#if entry.score !== null && entry.score !== undefined}
													· {entry.score} pts{/if}
											</div>
										</div>
									</div>
								{/each}
							</div>
						{/if}
					</section>
					{/if}
				</section>
			{:else if selectedSummary}
				<section class="card stack admin-detail">
					<div class="card-title">
						<span class="row">
							<Icon name="settings" size={16} /> Room
							<span class="admin-detail-code">{selectedSummary.code}</span>
						</span>
					</div>
					<div class="small muted"><span class="spinner"></span> Loading room details…</div>
				</section>
			{:else}
				<section class="card admin-placeholder">
					<div class="empty">
						<div class="empty-icon"><Icon name="shield" size={24} /></div>
						Select a room to inspect sessions, guests, queue, and host controls.
					</div>
				</section>
			{/if}
		</div>
	{/if}

	{#if activeDetail}
		<nav class="bottom-nav admin-room-nav" aria-label="Room admin sections">
			<button
				type="button"
				class:active={roomTab === 'room'}
				aria-current={roomTab === 'room' ? 'page' : undefined}
				onclick={() => setRoomTab('room')}
			>
				<Icon name="home" size={19} />
				<span class="admin-nav-label">Room</span>
			</button>
			<button
				type="button"
				class:active={roomTab === 'guests'}
				aria-current={roomTab === 'guests' ? 'page' : undefined}
				onclick={() => setRoomTab('guests')}
			>
				<Icon name="users" size={19} />
				<span class="admin-nav-label">
					Guests
					{#if activeDetail.guests.length > 0}
						<span class="admin-nav-badge">{activeDetail.guests.length}</span>
					{/if}
				</span>
			</button>
			<button
				type="button"
				class:active={roomTab === 'queue'}
				aria-current={roomTab === 'queue' ? 'page' : undefined}
				onclick={() => setRoomTab('queue')}
			>
				<Icon name="music" size={19} />
				<span class="admin-nav-label">
					Up next
					{#if activeDetail.room.queue.length > 0}
						<span class="admin-nav-badge">{activeDetail.room.queue.length}</span>
					{/if}
				</span>
			</button>
			<button
				type="button"
				class:active={roomTab === 'history'}
				aria-current={roomTab === 'history' ? 'page' : undefined}
				onclick={() => setRoomTab('history')}
			>
				<Icon name="history" size={19} />
				<span class="admin-nav-label">
					History
					{#if (activeDetail.room.history?.length ?? 0) > 0}
						<span class="admin-nav-badge">{activeDetail.room.history?.length}</span>
					{/if}
				</span>
			</button>
		</nav>
	{/if}

	{#if toast}
		<div class="admin-toast" role="status">{toast}</div>
	{/if}
</main>

<ConfirmDialog
	bind:open={confirmOpen}
	title={pendingConfirm?.title ?? 'Confirm'}
	message={pendingConfirm?.message ?? ''}
	confirmLabel={pendingConfirm?.confirmLabel ?? 'Confirm'}
	cancelLabel="Cancel"
	danger={true}
	onconfirm={() => pendingConfirm?.action()}
/>

<style>
	.admin-shell {
		position: relative;
		z-index: 1;
		width: min(1240px, 100%);
		margin: 0 auto;
		padding: 1.1rem 1rem 3rem;
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.admin-shell.has-room-tabs {
		padding-bottom: 6.2rem;
	}

	.admin-room-nav {
		grid-template-columns: repeat(4, minmax(0, 1fr));
		width: min(620px, calc(100% - 1rem));
	}

	.admin-nav-label {
		display: inline-flex;
		align-items: center;
		gap: 0.28rem;
	}

	.admin-nav-badge {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 1.05rem;
		height: 1.05rem;
		padding: 0 0.24rem;
		border-radius: 999px;
		background: rgba(255, 255, 255, 0.16);
		font-size: 0.62rem;
		font-weight: 800;
		line-height: 1;
	}

	.admin-room-nav button.active .admin-nav-badge {
		background: rgba(255, 255, 255, 0.26);
	}

	.admin-header {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 0.65rem 0.8rem;
		padding: 0.35rem 0.15rem 0.4rem;
	}

	.admin-header-left {
		display: flex;
		align-items: center;
		gap: 0.65rem;
		flex-wrap: wrap;
		min-width: 0;
	}

	.admin-header-right {
		display: flex;
		align-items: center;
		gap: 0.55rem;
		justify-self: end;
	}

	.admin-brand {
		font-size: 1.1rem;
	}

	.admin-brand img {
		width: 1.9rem;
		height: 1.9rem;
		border-radius: 0.6rem;
	}

	.admin-center {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.6rem;
		min-height: 10rem;
	}

	.admin-login-card {
		width: min(430px, 100%);
		margin: 3rem auto 0;
		padding: 1.4rem;
	}

	.admin-layout {
		display: grid;
		grid-template-columns: minmax(320px, 0.9fr) minmax(0, 1.35fr);
		gap: 1rem;
		align-items: start;
	}

	.admin-rooms-card,
	.admin-detail {
		padding: 1rem;
		min-width: 0;
	}

	.admin-back {
		display: none;
	}

	.admin-detail-title {
		flex-wrap: wrap;
		gap: 0.5rem;
	}

	.admin-detail-code {
		color: var(--cyan);
		font-weight: 850;
		letter-spacing: 0.12em;
	}

	.admin-detail-close {
		margin-left: auto;
	}

	.admin-room-list {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
	}

	.admin-room-row {
		display: flex;
		align-items: center;
		gap: 0.7rem;
		padding: 0.7rem;
		width: 100%;
		text-align: left;
		color: inherit;
		font: inherit;
		border-radius: 0.9rem;
		border: 1px solid rgba(255, 255, 255, 0.1);
		background: rgba(255, 255, 255, 0.035);
		cursor: pointer;
		transition:
			border-color 0.15s ease,
			background 0.15s ease;
	}

	.admin-room-row:hover {
		border-color: rgba(255, 255, 255, 0.22);
		background: rgba(255, 255, 255, 0.065);
	}

	.admin-room-row.active {
		border-color: rgba(49, 217, 245, 0.55);
		background: rgba(49, 217, 245, 0.1);
	}

	.admin-room-code {
		font-weight: 850;
		letter-spacing: 0.12em;
		font-size: 0.92rem;
		color: var(--cyan);
		flex: 0 0 auto;
	}

	.admin-room-chevron {
		display: inline-flex;
		color: var(--muted);
		flex: 0 0 auto;
	}

	.admin-room-main {
		display: flex;
		flex-direction: column;
		gap: 0.22rem;
		min-width: 0;
		flex: 1;
	}

	.admin-room-tags {
		gap: 0.3rem;
	}

	.admin-room-meta {
		display: inline-flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 0.35rem;
	}

	.admin-room-meta-item {
		display: inline-flex;
		align-items: center;
		gap: 0.24rem;
		white-space: nowrap;
	}

	.admin-room-meta-item :global(.icon) {
		opacity: 0.78;
	}

	.admin-room-meta-sep {
		opacity: 0.55;
	}

	.admin-room-now {
		min-width: 0;
		font-size: 0.82rem;
		font-weight: 650;
	}

	.admin-room-now-title {
		display: block;
		width: 100%;
		min-width: 0;
		overflow: hidden;
	}

	.mini-conn {
		font-size: 0.64rem;
		font-weight: 750;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		padding: 0.12rem 0.4rem;
		border-radius: 999px;
		border: 1px solid rgba(255, 255, 255, 0.1);
		color: var(--muted);
	}

	.mini-conn.on {
		color: var(--green);
		border-color: rgba(74, 222, 128, 0.35);
		background: rgba(74, 222, 128, 0.08);
	}

	.admin-controls {
		display: flex;
		flex-wrap: wrap;
		gap: 0.45rem;
	}

	.admin-now-card {
		padding: 0.8rem;
		gap: 0.75rem;
		border-radius: 0.9rem;
		border: 1px solid rgba(255, 255, 255, 0.1);
		background: rgba(255, 255, 255, 0.035);
	}

	.admin-now-main {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		min-width: 0;
	}

	.admin-now-thumb {
		width: 5.8rem;
		height: 3.25rem;
		border-radius: 0.55rem;
	}

	.admin-now-title {
		font-size: 0.96rem;
		font-weight: 750;
		min-width: 0;
	}

	.admin-now-empty {
		padding: 0.4rem 0;
	}

	.admin-credentials {
		display: flex;
		flex-direction: column;
		gap: 0.45rem;
		padding: 0.7rem;
		border-radius: 0.85rem;
		border: 1px solid rgba(255, 255, 255, 0.09);
		background: rgba(255, 255, 255, 0.03);
	}

	.admin-credentials .room-code-chip,
	.admin-credentials .pin-copy,
	.admin-credentials .btn {
		min-height: 1.9rem;
		padding: 0.22rem 0.55rem;
		gap: 0.3rem;
		font-size: 0.7rem;
		line-height: 1.1;
	}

	.admin-credentials .room-code-chip {
		letter-spacing: 0.08em;
	}

	.admin-credentials .pin-copy {
		padding: 0.2rem 0.5rem;
	}

	.admin-credentials .pin-display {
		font-size: 0.82rem;
		letter-spacing: 0.12em;
	}

	.admin-pin-actions {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: 0.45rem;
		flex-wrap: wrap;
	}

	.admin-invite-card {
		padding: 0.85rem;
		gap: 0.7rem;
		border-radius: 0.9rem;
		border: 1px solid rgba(255, 255, 255, 0.1);
		background: rgba(255, 255, 255, 0.035);
	}

	.admin-invite-card .card-title {
		margin-bottom: 0;
	}

	.admin-side {
		min-width: 0;
	}

	.admin-invite-side {
		min-width: 0;
	}

	.admin-invite-mobile {
		display: none;
	}

	.admin-invite-grid {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.75rem;
	}

	.admin-invite-grid .qr-frame {
		margin: 0 auto;
		width: min(11rem, 100%);
	}

	.admin-invite-info {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 0.5rem;
		min-width: 0;
		text-align: center;
	}

	.admin-host-link {
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
		padding-top: 0.65rem;
		border-top: 1px solid rgba(255, 255, 255, 0.08);
	}

	.admin-list {
		display: flex;
		flex-direction: column;
	}

	.admin-guest-row,
	.admin-compact-row {
		display: flex;
		align-items: center;
		gap: 0.55rem;
		padding: 0.45rem 0;
		border-bottom: 1px solid rgba(255, 255, 255, 0.06);
	}

	.guest-avatar {
		position: relative;
		width: 2.45rem;
		height: 2.45rem;
		border-radius: 999px;
		display: grid;
		place-items: center;
		flex: 0 0 auto;
		font-weight: 850;
		font-size: 0.95rem;
		color: #fff;
		border: 1px solid rgba(255, 255, 255, 0.16);
		box-shadow:
			0 6px 16px rgba(0, 0, 0, 0.22),
			inset 0 1px 0 rgba(255, 255, 255, 0.16);
		opacity: 0.55;
		filter: saturate(0.7);
		transition:
			opacity 0.15s ease,
			filter 0.15s ease,
			box-shadow 0.15s ease;
	}

	.guest-avatar.variant-0 {
		background: linear-gradient(145deg, rgba(255, 79, 163, 0.34), rgba(139, 92, 246, 0.2));
	}

	.guest-avatar.variant-1 {
		background: linear-gradient(145deg, rgba(139, 92, 246, 0.34), rgba(99, 102, 241, 0.18));
	}

	.guest-avatar.variant-2 {
		background: linear-gradient(145deg, rgba(49, 217, 245, 0.28), rgba(139, 92, 246, 0.18));
	}

	.guest-avatar.variant-3 {
		background: linear-gradient(145deg, rgba(255, 79, 163, 0.26), rgba(168, 85, 247, 0.16));
	}

	.guest-avatar.online {
		opacity: 1;
		filter: none;
	}

	.guest-avatar.singing {
		box-shadow:
			0 0 0 2px rgba(74, 222, 128, 0.45),
			0 0 10px rgba(74, 222, 128, 0.2),
			inset 0 1px 0 rgba(255, 255, 255, 0.16);
	}

	.guest-avatar-status {
		position: absolute;
		right: -0.06rem;
		bottom: -0.06rem;
		width: 0.68rem;
		height: 0.68rem;
		border-radius: 999px;
		background: #6b7280;
		border: 2px solid #1a1328;
	}

	.guest-avatar-status.on {
		background: var(--green);
		box-shadow: 0 0 8px rgba(74, 222, 128, 0.65);
	}

	.admin-join-actions {
		flex: 0 0 auto;
		gap: 0.4rem;
	}

	.admin-guest-meta {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 0.28rem;
	}

	.admin-guest-singing {
		display: inline-flex;
		align-items: center;
		gap: 0.25rem;
		color: var(--green);
		font-weight: 700;
	}

	.admin-guest-row:last-child,
	.admin-compact-row:last-child {
		border-bottom: none;
	}

	.admin-compact-title {
		font-size: 0.82rem;
		font-weight: 650;
		min-width: 0;
	}

	.admin-history-thumb,
	.admin-upnext-thumb {
		width: 4rem;
		height: 2.25rem;
	}

	.admin-compact-row .icon-btn {
		flex: 0 0 auto;
	}

	.admin-placeholder {
		min-height: 12rem;
		display: grid;
		place-items: center;
	}

	.admin-toast {
		position: fixed;
		left: 50%;
		bottom: 1.3rem;
		transform: translateX(-50%);
		z-index: 80;
		padding: 0.55rem 0.95rem;
		border-radius: 999px;
		border: 1px solid rgba(49, 217, 245, 0.3);
		background: rgba(11, 6, 22, 0.94);
		color: var(--text);
		font-size: 0.82rem;
		font-weight: 700;
		box-shadow: 0 14px 40px rgba(0, 0, 0, 0.45);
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

	.pin-display {
		font-weight: 850;
		letter-spacing: 0.16em;
	}

	.muted-pill {
		opacity: 0.6;
	}

	.pill.cyan {
		background: rgba(49, 217, 245, 0.12);
		border-color: rgba(49, 217, 245, 0.38);
		color: #b7f2fc;
	}

	.break-all {
		word-break: break-all;
	}

	.spin {
		display: inline-flex;
		animation: spin 0.9s linear infinite;
	}

	@keyframes spin {
		to {
			transform: rotate(360deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.spin {
			animation: none;
		}
	}

	@media (max-width: 900px) {
		.admin-shell {
			padding: 0.85rem 0.7rem 2.6rem;
			gap: 0.8rem;
		}

		.admin-layout {
			grid-template-columns: minmax(0, 1fr);
		}

		.admin-layout.has-selection .admin-rooms-card,
		.admin-layout.has-selection .admin-placeholder {
			display: none;
		}

		.admin-layout.has-selection .admin-side {
			display: none;
		}

		.admin-invite-mobile {
			display: flex;
		}

		.admin-rooms-card,
		.admin-detail {
			padding: 0.8rem;
		}

		.admin-back {
			display: inline-flex;
			min-height: 2.3rem;
		}

		.admin-detail-close {
			display: none;
		}

		.admin-controls {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 0.5rem;
		}

		.admin-controls .btn {
			justify-content: center;
			width: 100%;
			min-height: 2.6rem;
			padding: 0.55rem 0.65rem;
		}

		.admin-controls .admin-clear-btn,
		.admin-controls .admin-end-btn {
			grid-column: 1 / -1;
		}
	}

	@media (max-width: 600px) {
		.admin-header {
			gap: 0.5rem;
		}

		.admin-header-left {
			gap: 0.45rem;
		}

		.admin-signed-in {
			display: none;
		}

		.admin-login-card {
			margin-top: 1rem;
			padding: 1.1rem;
		}

		.admin-room-row {
			align-items: center;
			padding: 0.65rem 0.6rem;
			gap: 0.55rem;
		}

		.admin-room-code {
			font-size: 0.8rem;
			align-self: center;
		}

		.admin-room-chevron {
			display: none;
		}

		.admin-room-tags {
			gap: 0.24rem;
		}

		.admin-room-tags .pill {
			font-size: 0.58rem;
			padding: 0.14rem 0.42rem;
		}

		.mini-conn {
			font-size: 0.56rem;
			padding: 0.09rem 0.32rem;
		}

		.admin-room-now {
			font-size: 0.79rem;
		}

		.admin-room-meta {
			line-height: 1.35;
		}

		.admin-credentials .btn,
		.admin-credentials .pin-copy,
		.admin-credentials .room-code-chip {
			min-height: 1.95rem;
		}

		.admin-invite-grid {
			grid-template-columns: minmax(0, 1fr);
			gap: 0.7rem;
		}

		.admin-invite-grid .qr-frame {
			margin: 0 auto;
		}

		.admin-host-row {
			align-items: flex-start;
			flex-wrap: wrap;
			gap: 0.5rem;
		}

		.admin-pin-actions {
			width: 100%;
			justify-content: space-between;
		}

		.admin-guest-row {
			flex-wrap: wrap;
		}

		.admin-guest-row .btn {
			margin-left: auto;
			min-height: 2.35rem;
		}
	}

	/* Visual refinement pass */

	.admin-shell {
		width: min(1280px, 100%);
		padding-top: 1.2rem;
	}

	.admin-header {
		padding: 0.7rem 0.85rem;
		border-radius: 20px;
		border: 1px solid rgba(255, 255, 255, 0.12);
		background: linear-gradient(145deg, rgba(255, 255, 255, 0.075), rgba(255, 255, 255, 0.025));
		box-shadow: var(--shadow-card);
		backdrop-filter: blur(16px) saturate(1.08);
	}

	.admin-center {
		min-height: 12rem;
	}

	.admin-login-card {
		margin-top: 2rem;
		padding: 1.5rem;
		border-radius: 24px;
		background: linear-gradient(155deg, rgba(255, 255, 255, 0.085), rgba(255, 255, 255, 0.03));
		box-shadow:
			0 24px 60px rgba(0, 0, 0, 0.28),
			inset 0 1px 0 rgba(255, 255, 255, 0.07);
	}

	.admin-layout {
		gap: 1.1rem;
	}

	.admin-rooms-card,
	.admin-detail {
		padding: 1.15rem;
		border-radius: 22px;
	}

	.admin-room-row {
		padding: 0.75rem;
		border-radius: 14px;
		border-color: rgba(255, 255, 255, 0.09);
		background: rgba(255, 255, 255, 0.03);
		transition:
			transform 0.16s ease,
			border-color 0.16s ease,
			background 0.16s ease,
			box-shadow 0.16s ease;
	}

	.admin-room-row:hover {
		transform: translateY(-1px);
		border-color: rgba(255, 255, 255, 0.2);
		background: rgba(255, 255, 255, 0.06);
	}

	.admin-room-row.active {
		border-color: rgba(49, 217, 245, 0.5);
		background: linear-gradient(135deg, rgba(49, 217, 245, 0.12), rgba(139, 92, 246, 0.06));
		box-shadow: inset 0 0 0 1px rgba(49, 217, 245, 0.1);
	}

	.admin-now-card {
		padding: 0.9rem;
		border-radius: 16px;
		border-color: rgba(255, 255, 255, 0.09);
		background: rgba(255, 255, 255, 0.028);
	}

	.admin-credentials,
	.admin-invite-card {
		border-radius: 16px;
		border-color: rgba(255, 255, 255, 0.09);
		background: rgba(255, 255, 255, 0.028);
	}

	.admin-room-nav {
		width: min(560px, calc(100% - 1.25rem));
		border-radius: 1.5rem;
	}

	.admin-toast {
		bottom: calc(1.3rem + env(safe-area-inset-bottom, 0px));
		border-radius: 16px;
	}

	.pin-copy {
		min-height: 2.2rem;
		border-color: rgba(49, 217, 245, 0.24);
		background: rgba(49, 217, 245, 0.075);
		transition:
			background 0.16s ease,
			border-color 0.16s ease;
	}

	.pin-copy:hover {
		border-color: rgba(49, 217, 245, 0.4);
		background: rgba(49, 217, 245, 0.13);
	}

	@media (max-width: 900px) {
		.admin-shell {
			padding-top: 0.9rem;
		}

		.admin-header {
			padding: 0.65rem 0.7rem;
			border-radius: 18px;
		}

		.admin-rooms-card,
		.admin-detail {
			padding: 1rem;
		}

		.admin-login-card {
			margin-top: 1rem;
		}
	}

	@media (max-width: 600px) {
		.admin-header {
			padding: 0.6rem 0.65rem;
		}

		.admin-login-card {
			padding: 1.1rem;
		}

		.admin-room-row {
			padding: 0.68rem 0.65rem;
		}

		.admin-room-nav {
			width: calc(100% - 1rem);
		}
	}
</style>
