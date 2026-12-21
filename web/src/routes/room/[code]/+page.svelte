<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import QuotaMeter from '#lib/components/QuotaMeter.svelte';
	import RoomQrDialog from '#lib/components/RoomQrDialog.svelte';
	import SearchPanel from '#lib/components/SearchPanel.svelte';
	import SingerPill from '#lib/components/SingerPill.svelte';
	import {
		addFavorite,
		clearFavorites,
		getFavorites,
		removeFavorite,
		type FavoriteSong
	} from '#lib/favorites';
	import { copyText, formatDuration, formatMs } from '#lib/format';
	import { clearGuestToken, getGuestToken } from '#lib/session';
	import type { RoomSnapshot, SearchMode, SearchResult } from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';

	const code = $derived(String(page.params.code || '').toUpperCase());

	type QueueEntry = { item: RoomSnapshot['queue'][number]; index: number };
	type QueueTurn = { singer: string; count: number; items: QueueEntry[] };

	const COLLAPSED_QUEUE_TURNS = 3;
	const COLLAPSED_QUEUE_ITEMS = 8;

	let token = $state('');
	let room = $state<RoomSnapshot | null>(null);
	let status = $state<SocketStatus>('connecting');
	let tab = $state<'home' | 'search' | 'favorites'>('home');
	let error = $state('');
	let toast = $state('');
	let copied = $state(false);
	let busy = $state(false);
	let favorites = $state<FavoriteSong[]>([]);
	let addingFavoriteId = $state<string | null>(null);
	let confirmOpen = $state(false);
	let shareOpen = $state(false);
	let showAllQueue = $state(false);
	let pendingConfirm = $state<{
		title: string;
		message: string;
		confirmLabel: string;
		danger: boolean;
		action: () => void | Promise<void>;
	} | null>(null);
	let socket: RoomSocket | null = null;
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	const progressPercent = $derived(
		room && room.playback_duration_ms > 0
			? Math.min(100, (room.playback_position_ms / room.playback_duration_ms) * 100)
			: 0
	);

	const favoriteIds = $derived(favorites.map((favorite) => favorite.video_id));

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

	const turnText = $derived.by(() => {
		if (!room) return '';
		if (room.guest_is_singing) return "You're singing now";
		if (room.guest_songs_ahead !== null) {
			if (room.guest_songs_ahead === 0) return "You're next!";
			return `You're up after ${room.guest_songs_ahead} song${room.guest_songs_ahead === 1 ? '' : 's'}`;
		}
		return '';
	});

	const queueTurns = $derived.by(() => {
		const queue = room?.queue ?? [];
		if (!queue.length) return [];
		const turns = room?.rotation_turns?.length
			? room.rotation_turns
			: [{ singer: '', count: queue.length, song_ids: queue.map((item) => item.id) }];
		const indexById = new Map(queue.map((item, index) => [item.id, index]));
		const result: QueueTurn[] = [];
		for (const turn of turns) {
			const items: QueueEntry[] = [];
			for (const songId of turn.song_ids) {
				const index = indexById.get(songId);
				if (index !== undefined) items.push({ item: queue[index], index });
			}
			if (items.length) result.push({ singer: turn.singer, count: turn.count, items });
		}
		return result;
	});

	const visibleQueueTurns = $derived.by(() => {
		if (showAllQueue) return queueTurns;
		let remaining = COLLAPSED_QUEUE_ITEMS;
		const result: QueueTurn[] = [];
		for (const turn of queueTurns.slice(0, COLLAPSED_QUEUE_TURNS)) {
			if (remaining <= 0) break;
			const items = turn.items.slice(0, remaining);
			if (!items.length) continue;
			result.push({ ...turn, items });
			remaining -= items.length;
		}
		return result;
	});

	const queueCollapsible = $derived(
		queueTurns.length > COLLAPSED_QUEUE_TURNS ||
			(room?.queue.length ?? 0) > COLLAPSED_QUEUE_ITEMS
	);

	const ownSongsHiddenCount = $derived.by(() => {
		if (showAllQueue) return 0;
		const visibleIds = new Set(
			visibleQueueTurns.flatMap((turn) => turn.items.map((entry) => entry.item.id))
		);
		return (room?.queue ?? []).filter(
			(item) => item.owned_by_viewer && !visibleIds.has(item.id)
		).length;
	});

	const ownQueueCount = $derived(activeOwnedSongIds.length);
	const guestLimit = $derived(room?.settings.guest_song_limit ?? 10);

	onMount(() => {
		favorites = getFavorites();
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
		document.addEventListener('visibilitychange', revalidateOnResume);
		window.addEventListener('focus', revalidateOnResume);
		window.addEventListener('online', revalidateOnResume);
		return () => {
			if (toastTimer) clearTimeout(toastTimer);
			document.removeEventListener('visibilitychange', revalidateOnResume);
			window.removeEventListener('focus', revalidateOnResume);
			window.removeEventListener('online', revalidateOnResume);
			socket?.close();
		};
	});

	let fatalHandled = false;
	let revalidating = false;

	async function revalidateOnResume() {
		if (fatalHandled || revalidating || !token || document.visibilityState !== 'visible') return;
		revalidating = true;
		try {
			room = await api.getRoom(code, token);
		} catch (err) {
			if (err instanceof api.ApiError && (err.status === 404 || err.status === 401)) {
				handleFatal(err.status === 404 ? 4404 : 4401);
			}
		} finally {
			revalidating = false;
		}
	}

	function handleMessage(message: Record<string, unknown>) {
		if (message.type === 'snapshot' && message.room) {
			room = message.room as RoomSnapshot;
		}
	}

	function handleFatal(closeCode: number) {
		if (fatalHandled) return;
		fatalHandled = true;
		clearGuestToken(code);
		socket?.close();
		if (closeCode === 4404) {
			goto(`/join/${code}?missing=1`, { replaceState: true });
		} else {
			goto(`/join/${code}`, { replaceState: true });
		}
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

	function fail(err: unknown, fallback: string) {
		const message = err instanceof Error ? err.message : fallback;
		showError(message);
	}

	async function copyCode() {
		if (await copyText(code)) {
			copied = true;
			setTimeout(() => (copied = false), 1500);
		}
	}

	function askConfirm(
		title: string,
		message: string,
		confirmLabel: string,
		action: () => void | Promise<void>,
		danger = false
	) {
		pendingConfirm = { title, message, confirmLabel, danger, action };
		confirmOpen = true;
	}

	function leave() {
		askConfirm(
			'Leave this room?',
			`You'll leave the guest list and return home. Any queued songs stay in the room.`,
			'Leave room',
			doLeave,
			true
		);
	}

	function doLeave() {
		const leaveToken = token;
		clearGuestToken(code);
		socket?.close();
		try {
			sessionStorage.setItem('croonqueue.leaveNotice', code);
		} catch {
			// Storage may be unavailable; still return home.
		}
		void goto('/', { replaceState: true });
		if (leaveToken) {
			void api
				.leaveRoom(code, leaveToken, { keepalive: true })
				.catch(() => {
					// Best effort: local session is already cleared and the room may be gone.
				});
		}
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
			showToast('Removed from the queue');
		} catch (err) {
			fail(err, 'Could not remove song');
		} finally {
			busy = false;
		}
	}

	async function searchSongs(query: string, cursor: string | null, mode: SearchMode) {
		return api.guestSearch(code, token, query, cursor, mode);
	}

	async function addSong(videoId: string) {
		room = await api.guestAddSong(code, token, videoId);
		error = '';
		showToast('Added to the queue');
	}

	function isFavorite(videoId: string): boolean {
		return favoriteIds.includes(videoId);
	}

	function toggleFavorite(song: SearchResult, mode: SearchMode = 'karaoke') {
		const exists = isFavorite(song.video_id);
		if (exists) {
			favorites = removeFavorite(song.video_id, favorites);
		} else {
			favorites = addFavorite(
				{
					video_id: song.video_id,
					title: song.title,
					channel: song.channel,
					thumbnail_url: song.thumbnail_url,
					duration_seconds: song.duration_seconds,
					mode
				},
				favorites
			);
		}
		error = '';
		showToast(exists ? 'Removed from favorites' : 'Saved to favorites');
	}

	async function readdFavorite(favorite: FavoriteSong) {
		if (!token || addingFavoriteId || activeOwnedSongIds.includes(favorite.video_id)) return;
		addingFavoriteId = favorite.video_id;
		error = '';
		try {
			const page = await api.guestSearch(
				code,
				token,
				favorite.title,
				null,
				favorite.mode ?? 'karaoke'
			);
			const match =
				page.results.find((result) => result.video_id === favorite.video_id) ?? page.results[0];
			if (!match) throw new Error('Could not find that song anymore');
			room = await api.guestAddSong(code, token, match.video_id);
			showToast('Favorite added to the queue');
		} catch (err) {
			fail(err, 'Could not add favorite');
		} finally {
			addingFavoriteId = null;
		}
	}

	function clearAllFavorites() {
		askConfirm(
			'Clear all favorites?',
			'Clear all saved favorites from this browser?',
			'Clear all',
			doClearFavorites,
			true
		);
	}

	function doClearFavorites() {
		favorites = clearFavorites();
		showToast('Favorites cleared');
	}

	function switchTab(next: 'home' | 'search' | 'favorites') {
		tab = next;
		error = '';
	}
</script>

<svelte:head><title>Room {code} — CroonQueue</title></svelte:head>

<main class="guest-shell">
	<header class="guest-header">
		<a class="brand guest-brand" href="/" aria-label="CroonQueue home">
			<img src="/app-mark.png" alt="" />
			<span class="guest-brand-text">
				<span>CroonQueue</span>
				{#if room?.guest_name}
					<span class="guest-name">Joined as {room.guest_name}</span>
				{/if}
			</span>
		</a>
		<div class="row">
			<button class="room-code-chip" onclick={copyCode} title="Copy room code" aria-label={`Copy room code ${code}`}>
				<Icon name={copied ? 'check' : 'copy'} size={13} />
				{#if copied}Copied!{:else}{code}{/if}
			</button>
			<button
				class="btn btn-ghost btn-small icon-btn guest-qr-btn"
				onclick={() => (shareOpen = true)}
				aria-label="Share room QR code"
				title="Share room / QR code"
			>
				<Icon name="qr" size={16} />
			</button>
			<button
				class="btn btn-ghost btn-small icon-label guest-leave-btn"
				onclick={leave}
				aria-label="Leave room"
				title="Leave room"
			>
				<Icon name="logout" size={15} /> <span class="leave-label">Leave</span>
			</button>
		</div>
	</header>

	{#if room && status !== 'open'}
		<div class="connection-banner" role="status">
			<span class="pulse-dot"></span>
			{status === 'connecting' ? 'Reconnecting to room…' : 'Connection lost — reconnecting…'}
		</div>
	{/if}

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

	{#if !room}
		<div class="card empty">
			{#if status === 'connecting'}<span class="spinner"></span> Connecting to room…{:else}
				Connection lost. Reconnecting…
			{/if}
		</div>
	{:else}
		{#if turnText}
			<div class="turn-banner" class:waiting={!room.guest_is_singing}>
				{#if room.guest_is_singing}
					<span class="pulse-dot"></span>{turnText}
				{:else}
					<Icon name="mic" size={17} /> {turnText}
				{/if}
			</div>
		{/if}

		<div class="card now-card">
			{#if room.now_playing}
				<div class="now-card-head">
					<span class="eyebrow">Now playing</span>
					<div class="row now-card-status">
						<SingerPill name={room.now_playing.added_by} />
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
						<div class="now-title"><Marquee text={room.now_playing.title} speed={42} /></div>
						<div class="meta muted small">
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
				{:else if room.phase === 'INTRO' || room.phase === 'NEXT'}
					<div class="small muted">
						Get ready! The song starts in {room.countdown_seconds} seconds.
						{#if room.countdown_paused}(countdown paused){/if}
					</div>
				{/if}
				{#if room.can_skip && room.phase !== 'IDLE'}
					<button class="btn btn-danger btn-block" onclick={skip} disabled={busy}>
						<Icon name="skip" size={15} /> Skip this song
					</button>
				{/if}
			{:else}
				<div class="row spread">
					<span class="eyebrow">Now playing</span>
					<span class="pill"><span class="pulse-dot"></span> Waiting</span>
				</div>
				<div class="now-empty-line small muted">
					<Icon name="music" size={16} />
					{#if room.queue.length === 0}
						Waiting for the first song.
					{:else}
						Nothing playing right now — the queue is ready.
					{/if}
				</div>
			{/if}
			{#if room.notice}
				<div class="notice-box small">{room.notice}</div>
			{/if}
		</div>

		<div class="tab-content">
			{#if tab === 'home'}
				<div class="card">
					<div class="card-title">
						<span class="row"><Icon name="music" size={16} /> Up next</span>
						<div class="row up-next-head-actions">
							<span class="pill">
								<Icon name="music" size={12} />
								<span>{room.queue.length}</span>
								<span class="sr-only"> queued</span>
							</span>
							{#if room.queue.length > 0}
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
						{#if room.settings.first_come_first_served}
							<span class="pill cyan">First come, first served</span>
						{:else}
							<span class="pill">{room.settings.guest_song_limit ?? 10} per guest</span>
							<span class="pill">{room.settings.songs_per_turn ?? 2} per turn</span>
						{/if}
					</div>
					<div class="guest-quota tiny muted">
						<QuotaMeter
							used={ownQueueCount}
							limit={guestLimit}
							firstComeFirstServed={room.settings.first_come_first_served}
						/>
					</div>
					{#if room.queue.length === 0}
						<div class="empty">
							<div class="empty-icon"><Icon name="sparkles" size={24} /></div>
							<p>The queue is empty. Pick the first song or invite friends.</p>
							<div class="empty-actions">
								<button class="btn btn-small btn-primary" onclick={() => switchTab('search')}>
									<Icon name="search" size={14} /> Find a song
								</button>
								<button class="btn btn-small icon-label" onclick={() => (shareOpen = true)}>
									<Icon name="qr" size={14} /> Share room
								</button>
							</div>
						</div>
					{:else}
						<div>
							{#each visibleQueueTurns as turn, turnIndex (turnIndex)}
								<div class="turn-head">
									<span class="turn-chip">
										{turn.singer}
										<span class="turn-count">×{turn.count}</span>
									</span>
									<span class="tiny muted">Turn {turnIndex + 1}</span>
								</div>
								{#each turn.items as entry (entry.item.id)}
									<div class="queue-item" class:own-song={entry.item.can_remove}>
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
											<div class="meta">
												{entry.item.channel} · by {entry.item.added_by}
												{#if entry.item.can_remove} · your song{/if}
											</div>
										</div>
										<div class="queue-actions">
											<button
												class="star-btn"
												class:active={isFavorite(entry.item.video_id)}
												onclick={() => toggleFavorite(entry.item)}
												aria-label={isFavorite(entry.item.video_id)
													? 'Remove from favorites'
													: 'Save to favorites'}
											>
												<Icon
													name="star"
													size={15}
													filled={isFavorite(entry.item.video_id)}
												/>
											</button>
											{#if entry.item.can_remove}
												<button
													class="icon-btn btn btn-ghost btn-small"
													onclick={() => removeSong(entry.item.id)}
													disabled={busy}
													title="Remove your song"
													aria-label="Remove your song"
												>
													<Icon name="x" size={15} />
												</button>
											{/if}
										</div>
									</div>
								{/each}
							{/each}
							{#if ownSongsHiddenCount > 0}
								<div class="queue-more-note tiny muted">
									<Icon name="mic" size={13} />
									You have {ownSongsHiddenCount} more {ownSongsHiddenCount === 1 ? 'song' : 'songs'} later in the queue.
								</div>
							{/if}
							{#if queueCollapsible}
								<button
									type="button"
									class="btn btn-ghost btn-small btn-block queue-toggle"
									onclick={() => (showAllQueue = !showAllQueue)}
									aria-expanded={showAllQueue}
								>
									{showAllQueue ? 'Show fewer songs' : `Show all ${room.queue.length} songs`}
								</button>
							{/if}
						</div>
					{/if}
				</div>
			{:else if tab === 'search'}
				<SearchPanel
					search={searchSongs}
					add={addSong}
					favorites={favoriteIds}
					onToggleFavorite={toggleFavorite}
					showGenres={true}
					persistKey={`guest:${code}`}
					quota={{
						used: ownQueueCount,
						limit: guestLimit,
						firstComeFirstServed: room.settings.first_come_first_served ?? false
					}}
					inQueue={activeOwnedSongIds}
					queuedByOthers={queuedByOthers}
					playingByOthers={playingByOthers}
					nowPlayingOwnedId={nowPlayingOwnedId}
					suggest={(query) => api.guestSuggest(code, token, query)}
					onAddError={showError}
				/>
			{:else}
				<div class="card favorites-card">
					<div class="card-title">
						<span class="row"><Icon name="star" size={16} /> Favorites</span>
						<div class="row">
							<span class="pill">{favorites.length} saved</span>
							{#if favorites.length > 0}
								<button class="btn btn-ghost btn-small" onclick={clearAllFavorites}>
									Clear all
								</button>
							{/if}
						</div>
					</div>
					{#if favorites.length === 0}
						<div class="empty">
							<div class="empty-icon"><Icon name="star" size={24} /></div>
							<p>Tap the star on any song to save it here.</p>
							<button class="btn btn-small btn-primary" onclick={() => switchTab('search')}>
								<Icon name="search" size={14} /> Find songs
							</button>
						</div>
					{:else}
						<div>
							{#each favorites as favorite (favorite.video_id)}
								<div class="queue-item fav-item">
									<img
										class="thumbnail"
										src={favorite.thumbnail_url}
										alt=""
										loading="lazy"
										onerror={(event) => {
											(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
										}}
									/>
									<div class="grow">
										<div class="title"><Marquee text={favorite.title} speed={32} /></div>
										<div class="meta">
											{favorite.channel}
											{#if favorite.duration_seconds > 0}
												· {formatDuration(favorite.duration_seconds)}
											{/if}
										</div>
									</div>
									<div class="result-actions">
										<button
											class="star-btn active"
											onclick={() => toggleFavorite(favorite)}
											aria-label="Remove from favorites"
											title="Remove from favorites"
										>
											<Icon name="star" size={16} filled />
										</button>
										<button
											class="btn btn-small"
											class:btn-success={activeOwnedSongIds.includes(favorite.video_id)}
											onclick={() => readdFavorite(favorite)}
											disabled={addingFavoriteId !== null ||
												activeOwnedSongIds.includes(favorite.video_id)}
										>
											{#if addingFavoriteId === favorite.video_id}
												<span class="spinner"></span>
											{:else if nowPlayingOwnedId === favorite.video_id}
												<span class="pulse-dot"></span> Playing
											{:else if activeOwnedSongIds.includes(favorite.video_id)}
												<Icon name="check" size={14} /> Queued
											{:else}
												Add
											{/if}
										</button>
									</div>
								</div>
							{/each}
						</div>
					{/if}
				</div>
			{/if}
		</div>
	{/if}

	<ConfirmDialog
		bind:open={confirmOpen}
		title={pendingConfirm?.title ?? ''}
		message={pendingConfirm?.message ?? ''}
		confirmLabel={pendingConfirm?.confirmLabel ?? 'Confirm'}
		danger={pendingConfirm?.danger ?? false}
		onconfirm={() => {
			const action = pendingConfirm?.action;
			pendingConfirm = null;
			if (action) void action();
		}}
		oncancel={() => (pendingConfirm = null)}
	/>

	<RoomQrDialog bind:open={shareOpen} {code} {room} />

	<nav class="bottom-nav" aria-label="Guest navigation">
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
			class:active={tab === 'favorites'}
			onclick={() => switchTab('favorites')}
			aria-current={tab === 'favorites' ? 'page' : undefined}
		>
			<Icon name="star" size={19} filled={tab === 'favorites'} /> Favorites
		</button>
	</nav>
</main>

<style>
	.guest-brand-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
		overflow: hidden;
		line-height: 1.1;
	}

	.guest-brand-text > span:first-child {
		white-space: nowrap;
	}

	.guest-name {
		margin-top: 0.12rem;
		color: var(--muted);
		font-size: 0.66rem;
		font-weight: 650;
		letter-spacing: 0.01em;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		max-width: 11.5rem;
	}

	.now-card .meta {
		margin-top: 0.2rem;
	}

	.now-card .btn-block {
		margin-top: 0.1rem;
	}

	.favorites-card {
		padding-bottom: 0.75rem;
	}

	.fav-item {
		align-items: center;
	}

	.fav-item .result-actions {
		width: 5.6rem;
		align-items: center;
		flex: 0 0 auto;
	}

	.fav-item .result-actions .btn {
		width: 100%;
	}

	.fav-item .result-actions .btn-success:disabled {
		opacity: 0.92;
	}

	/* Visual refinement pass */

	.guest-brand-text > span:first-child {
		font-size: 0.98rem;
		font-weight: 800;
		letter-spacing: -0.015em;
	}

	@media (max-width: 380px) {
		.guest-brand-text > span:first-child {
			font-size: 0.92rem;
		}
	}

	.guest-name {
		max-width: 12.5rem;
		color: var(--muted);
		font-size: 0.67rem;
	}

	.now-card .meta {
		margin-top: 0.2rem;
	}

	.favorites-card {
		padding-bottom: 0.85rem;
	}

	.fav-item .result-actions {
		width: 5.8rem;
		gap: 0.4rem;
	}

	.fav-item .result-actions .btn {
		min-height: 2.35rem;
		border-radius: 999px;
	}
</style>
