<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import SearchPanel from '#lib/components/SearchPanel.svelte';
	import { copyText, formatMs } from '#lib/format';
	import { clearGuestToken, getGuestToken } from '#lib/session';
	import type { RoomSnapshot } from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let token = $state('');
	let room = $state<RoomSnapshot | null>(null);
	let status = $state<SocketStatus>('connecting');
	let tab = $state<'home' | 'search'>('home');
	let error = $state('');
	let toast = $state('');
	let copied = $state(false);
	let busy = $state(false);
	let socket: RoomSocket | null = null;
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	const progressPercent = $derived(
		room && room.playback_duration_ms > 0
			? Math.min(100, (room.playback_position_ms / room.playback_duration_ms) * 100)
			: 0
	);

	const turnText = $derived.by(() => {
		if (!room) return '';
		if (room.guest_is_singing) return "You're singing now";
		if (room.guest_songs_ahead !== null) {
			if (room.guest_songs_ahead === 0) return "You're next!";
			return `You're up after ${room.guest_songs_ahead} song${room.guest_songs_ahead === 1 ? '' : 's'}`;
		}
		return '';
	});

	onMount(() => {
		const stored = getGuestToken(code);
		if (!stored) {
			goto(`/join/${code}`, { replaceState: true });
			return;
		}
		token = stored;
		socket = new RoomSocket(
			api.wsUrl(
				`/ws/rooms/${encodeURIComponent(code)}?role=guest&token=${encodeURIComponent(stored)}`
			),
			{
				onMessage: handleMessage,
				onStatus: (next) => (status = next),
				onFatal: handleFatal
			}
		);
		socket.connect();
		return () => {
			if (toastTimer) clearTimeout(toastTimer);
			socket?.close();
		};
	});

	function handleMessage(message: Record<string, unknown>) {
		if (message.type === 'snapshot' && message.room) {
			room = message.room as RoomSnapshot;
		}
	}

	function handleFatal(closeCode: number) {
		clearGuestToken(code);
		if (closeCode === 4404) {
			goto(`/join/${code}?missing=1`, { replaceState: true });
		} else {
			goto(`/join/${code}`, { replaceState: true });
		}
	}

	function showToast(message: string) {
		toast = message;
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 3000);
	}

	function fail(err: unknown, fallback: string) {
		const message = err instanceof Error ? err.message : fallback;
		error = message;
		showToast(message);
	}

	async function copyCode() {
		if (await copyText(code)) {
			copied = true;
			setTimeout(() => (copied = false), 1500);
		}
	}

	async function leave() {
		if (!window.confirm('Leave this room and free your guest slot?')) return;
		try {
			if (token) await api.leaveRoom(code, token);
		} catch {
			// The room may already be gone; always clear local state.
		}
		clearGuestToken(code);
		socket?.close();
		await goto(`/join/${code}`, { replaceState: true });
	}

	async function skip() {
		if (!token || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.guestSkip(code, token);
		} catch (err) {
			fail(err, 'Could not skip');
		} finally {
			busy = false;
		}
	}

	async function removeSong(itemId: string) {
		if (!token || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.guestRemoveSong(code, token, itemId);
		} catch (err) {
			fail(err, 'Could not remove song');
		} finally {
			busy = false;
		}
	}

	async function searchSongs(query: string, cursor: string | null) {
		return api.guestSearch(code, token, query, cursor);
	}

	async function addSong(videoId: string) {
		room = await api.guestAddSong(code, token, videoId);
		error = '';
		showToast('Added to the queue');
	}

	function switchTab(next: 'home' | 'search') {
		tab = next;
		error = '';
	}
</script>

<svelte:head><title>Room {code} — CroonQueue</title></svelte:head>

<main class="guest-shell">
	<header class="guest-header">
		<div class="brand">
			<img src="/app-icon.jpeg" alt="" />
			<span>CroonQueue</span>
		</div>
		<div class="row">
			<button class="room-code-chip" onclick={copyCode} title="Copy room code">
				{#if copied}Copied!{:else}{code}{/if}
			</button>
			<button class="btn btn-ghost btn-small" onclick={leave}>Leave</button>
		</div>
	</header>

	{#if toast}
		<div class="notice-box toast" role="status">{toast}</div>
	{/if}

	{#if !room}
		<div class="card empty">
			{#if status === 'connecting'}<span class="spinner"></span> Connecting to room…{:else}
				Connection lost. Reconnecting…
			{/if}
		</div>
	{:else}
		{#if turnText}
			<div class="turn-banner" class:waiting={!room.guest_is_singing} style="margin-bottom: 0.85rem">
				{#if room.guest_is_singing}
					<span class="pulse-dot"></span>{turnText}
				{:else}
					🎤 {turnText}
				{/if}
			</div>
		{/if}

		<div class="card now-card">
			{#if room.now_playing}
				<div class="row spread">
					<span class="eyebrow">Now playing</span>
					{#if room.phase === 'INTRO' || room.phase === 'NEXT'}
						<span class="pill pink">Starts in {room.countdown_seconds}s</span>
					{:else if room.phase === 'SCORE'}
						<span class="pill yellow">Score {room.score ?? '—'} ⭐</span>
					{:else if room.playback === 'PAUSED'}
						<span class="pill yellow">Paused</span>
					{:else}
						<span class="pill green"><span class="pulse-dot"></span> {room.playback ?? 'Playing'}</span>
					{/if}
				</div>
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
						<div class="now-title">{room.now_playing.title}</div>
						<div class="meta muted small">
							{room.now_playing.channel} · queued by {room.now_playing.added_by}
						</div>
					</div>
				</div>
				{#if room.phase === 'PLAYBACK'}
					<div>
						<div class="progress">
							<div class="progress-bar" style={`width: ${progressPercent}%`}></div>
						</div>
						<div class="row spread tiny muted" style="margin-top: 0.3rem">
							<span>{formatMs(room.playback_position_ms)}</span>
							<span>{formatMs(room.playback_duration_ms)}</span>
						</div>
					</div>
				{:else if room.phase === 'INTRO' || room.phase === 'NEXT'}
					<div class="small muted">
						Get ready! The song starts in {room.countdown_seconds} seconds.
						{#if room.countdown_paused}(countdown paused){/if}
					</div>
				{/if}
				{#if room.can_skip && room.phase !== 'IDLE'}
					<button class="btn btn-danger btn-block" onclick={skip} disabled={busy}>
						Skip this song
					</button>
				{/if}
			{:else}
				<span class="eyebrow">Now playing</span>
				<div class="empty">Nothing is playing yet. Add the first karaoke song!</div>
			{/if}
			{#if room.notice}
				<div class="notice-box small">{room.notice}</div>
			{/if}
			{#if error}
				<div class="error-box small" role="alert">{error}</div>
			{/if}
		</div>

		<div class="tab-content">
			{#if tab === 'home'}
				<div class="card">
					<div class="card-title">
						<span>Up next</span>
						<span class="pill">{room.queue.length} queued</span>
					</div>
					{#if room.queue.length === 0}
						<div class="empty">
							The queue is empty.
							<button class="btn btn-small btn-primary" onclick={() => switchTab('search')}>
								Find a song
							</button>
						</div>
					{:else}
						<div>
							{#each room.queue as item, index (item.id)}
								<div class="queue-item">
									<span class="muted tiny" style="width: 1.2rem; text-align: right">{index + 1}</span>
									<img
										class="thumbnail"
										src={item.thumbnail_url}
										alt=""
										loading="lazy"
										onerror={(event) => {
											(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
										}}
									/>
									<div class="grow">
										<div class="title">{item.title}</div>
										<div class="meta">{item.channel} · by {item.added_by}</div>
									</div>
									{#if item.can_remove}
										<button
											class="btn btn-ghost btn-small"
											onclick={() => removeSong(item.id)}
											disabled={busy}
											title="Remove your song"
										>
											✕
										</button>
									{/if}
								</div>
							{/each}
						</div>
					{/if}
				</div>
			{:else}
				<SearchPanel search={searchSongs} add={addSong} />
			{/if}
		</div>
	{/if}

	<nav class="bottom-nav" aria-label="Guest navigation">
		<button class:active={tab === 'home'} onclick={() => switchTab('home')}>
			<span aria-hidden="true">🏠</span> Home
		</button>
		<button class:active={tab === 'search'} onclick={() => switchTab('search')}>
			<span aria-hidden="true">🔎</span> Search
		</button>
	</nav>
</main>

<style>
	.toast {
		margin-bottom: 0.85rem;
	}

	.now-card .meta {
		margin-top: 0.2rem;
	}

	.now-card .btn-block {
		margin-top: 0.1rem;
	}
</style>
