<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import * as api from '#lib/api';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import SearchPanel from '#lib/components/SearchPanel.svelte';
	import { copyText, formatMs } from '#lib/format';
	import {
		clearHostPin,
		getHostPin,
		setHostPin
	} from '#lib/session';
	import type { HostCommand, RoomSnapshot } from '#lib/types';
	import { RoomSocket, type SocketStatus } from '#lib/ws';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let pin = $state('');
	let pinInput = $state('');
	let authChecked = $state(false);
	let authed = $state(false);
	let room = $state<RoomSnapshot | null>(null);
	let hostPinDisplay = $state('');
	let joinUrl = $state('');
	let tvConnected = $state(false);
	let status = $state<SocketStatus>('connecting');
	let error = $state('');
	let toast = $state('');
	let copied = $state(false);
	let copiedPin = $state(false);
	let submitting = $state(false);
	let busy = $state(false);
	let directPlaybackEnabled = $state(true);
	let browserResolverEnabled = $state(true);
	let confirmOpen = $state(false);
	let pendingConfirm = $state<{
		title: string;
		message: string;
		confirmLabel: string;
		action: () => void | Promise<void>;
	} | null>(null);
	let socket: RoomSocket | null = null;
	let toastTimer: ReturnType<typeof setTimeout> | null = null;

	const progressPercent = $derived(
		room && room.playback_duration_ms > 0
			? Math.min(100, (room.playback_position_ms / room.playback_duration_ms) * 100)
			: 0
	);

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

	onMount(() => {
		const stored = getHostPin(code);
		if (stored) {
			initHost(stored);
		} else {
			authChecked = true;
		}
		return () => {
			if (toastTimer) clearTimeout(toastTimer);
			socket?.close();
		};
	});

	async function initHost(candidate: string) {
		error = '';
		try {
			const state = await api.getHostState(code, candidate);
			pin = candidate;
			hostPinDisplay = state.host_pin;
			joinUrl = state.join_url;
			tvConnected = state.tv_connected;
			directPlaybackEnabled = state.direct_playback !== false;
			browserResolverEnabled = state.browser_resolver !== false;
			room = state.room;
			authed = true;
			setHostPin(code, candidate);
			connectSocket(candidate);
		} catch (err) {
			if (err instanceof api.ApiError && err.status === 401) {
				clearHostPin(code);
				error = 'That PIN is not correct. Use the PIN shown on the TV screen.';
			} else {
				error = err instanceof Error ? err.message : 'Could not open host panel';
			}
		} finally {
			authChecked = true;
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

	function connectSocket(hostPin: string) {
		socket?.close();
		socket = new RoomSocket(
			api.wsUrl(
				`/ws/rooms/${encodeURIComponent(code)}?role=host&token=${encodeURIComponent(hostPin)}`
			),
			{
				onMessage: (message) => {
					if (message.type === 'snapshot' && message.room) {
						room = message.room as RoomSnapshot;
					}
				},
				onStatus: (next) => (status = next),
				onFatal: (closeCode) => {
					authed = false;
					clearHostPin(code);
					error =
						closeCode === 4404
							? 'This room has ended or the server restarted.'
							: 'Host session is no longer valid. Enter the PIN again.';
				}
			}
		);
		socket.connect();
	}

	function signOut() {
		socket?.close();
		authed = false;
		pin = '';
		pinInput = '';
		room = null;
		clearHostPin(code);
	}

	function showToast(message: string) {
		toast = message;
		if (toastTimer) clearTimeout(toastTimer);
		toastTimer = setTimeout(() => (toast = ''), 3000);
	}

	async function runCommand(command: HostCommand) {
		if (!pin || busy) return;
		busy = true;
		error = '';
		try {
			room = await api.hostCommand(code, pin, command);
		} catch (err) {
			const message = err instanceof Error ? err.message : 'Command failed';
			error = message;
			showToast(message);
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

	async function searchSongs(query: string, cursor: string | null) {
		return api.hostSearch(code, pin, query, cursor);
	}

	async function addSong(videoId: string) {
		room = await api.hostAddSong(code, pin, videoId);
		error = '';
		showToast('Added to the queue');
	}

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
				<img class="logo" src="/app-logo-light.png" alt="CroonQueue" />
				<h1>Host panel</h1>
				<p>Room <strong class="code-text">{code}</strong></p>
			</div>
			{#if !authChecked}
				<div class="card empty"><span class="spinner"></span> Checking saved PIN…</div>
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
			<div class="brand">
				<img src="/app-mark.png" alt="" />
				<span>CroonQueue</span>
				<span class="pill">Host</span>
			</div>
			<div class="row-wrap">
				<span class="room-code-chip">{code}</span>
				<span class="pill" class:green={status === 'open'}>
					<span class="pulse-dot"></span>
					{status === 'open' ? 'Live' : status === 'connecting' ? 'Connecting…' : 'Offline'}
				</span>
				<span class="pill hide-sm">{playbackModeLabel}</span>
				<button class="btn btn-ghost btn-small icon-label" onclick={signOut}>
					<Icon name="lock" size={15} /> Lock panel
				</button>
			</div>
		</header>

		{#if toast}
			<div class="notice-box" role="status" style="margin-bottom: 0.85rem">{toast}</div>
		{/if}
		{#if error}
			<div class="error-box" role="alert" style="margin-bottom: 0.85rem">{error}</div>
		{/if}

		<div class="host-grid">
			<div class="stack">
				<section class="card stack now-playing-card">
					<div class="card-title">
						<span class="row"><Icon name="mic" size={16} /> Now playing</span>
						<span class="pill" class:pink={room?.phase === 'PLAYBACK'}>
							{phaseLabel}
						</span>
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
						{:else if room.phase === 'SCORE'}
							<div class="row">
								<span class="pill yellow">Score {room.score ?? '—'}</span>
								<span class="muted small">
									{'★'.repeat(room.score_stars ?? 0)} · next singer in {room.countdown_seconds}s
								</span>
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

					<div class="control-grid">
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
						<button
							class="btn"
							onclick={() =>
								runCommand({ command: 'pause_countdown', paused: !room?.countdown_paused })}
							disabled={busy || !isCountdown}
						>
							<Icon name={room?.countdown_paused ? 'play' : 'pause'} size={15} />
							{room?.countdown_paused ? 'Resume countdown' : 'Pause countdown'}
						</button>
						<button
							class="btn"
							onclick={() => runCommand({ command: 'shuffle' })}
							disabled={busy || (room?.queue.length ?? 0) < 2}
						>
							<Icon name="shuffle" size={16} /> Shuffle queue
						</button>
						<button
							class="btn btn-danger"
							onclick={clearQueue}
							disabled={busy || !room?.queue.length}
						>
							<Icon name="trash" size={15} /> Clear queue
						</button>
					</div>
				</section>

				<section class="card">
					<div class="card-title">
						<span class="row"><Icon name="music" size={16} /> Up next</span>
						<span class="pill">{room?.queue.length ?? 0} queued</span>
					</div>
					{#if !room?.queue.length}
						<div class="empty">
							<div class="empty-icon"><Icon name="sparkles" size={24} /></div>
							No upcoming songs. Add one from search.
						</div>
					{:else}
						<div>
							{#each room.queue as item, index (item.id)}
								<div class="queue-item">
									<span class="queue-index">{index + 1}</span>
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
										<div class="title"><Marquee text={item.title} speed={32} /></div>
										<div class="meta">{item.channel} · by {item.added_by}</div>
									</div>
									<button
										class="icon-btn btn btn-ghost btn-small"
										onclick={() => removeSong(item.id)}
										disabled={busy}
										title="Remove song"
										aria-label="Remove song"
									>
										<Icon name="x" size={15} />
									</button>
								</div>
							{/each}
						</div>
					{/if}
				</section>
			</div>

			<div class="stack">
				<section class="card stack">
					<div class="card-title">
						<span class="row"><Icon name="users" size={16} /> Guests</span>
						<span class="pill">{room?.guest_count ?? 0}/{room?.max_guests ?? 20}</span>
					</div>
					<div class="qr-frame" class:hidden-qr={room && !room.settings.qr_visible}>
						<img src={`/api/rooms/${code}/qr.svg`} alt={`QR code to join room ${code}`} />
					</div>
					<div class="small muted" style="text-align: center">
						{#if room?.settings.qr_visible}
							Scan to join, or open the link below.
						{:else}
							TV QR is hidden. Joins are {room?.settings.joins_locked ? 'locked' : 'still open'}.
						{/if}
					</div>
					<button class="btn btn-small icon-label" onclick={copyJoinUrl} title={joinUrl}>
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
					<button class="btn btn-danger btn-small icon-label" onclick={clearGuests} disabled={busy}>
						<Icon name="trash" size={14} /> Clear guest sessions
					</button>
					<div class="tiny muted">
						{status === 'open' ? 'Connected to room updates.' : 'Reconnecting to room updates…'}
					</div>
				</section>

				<section class="card">
					<div class="card-title" style="margin-bottom: 0.7rem">
						<span class="row"><Icon name="search" size={16} /> Add a song</span>
					</div>
					<SearchPanel
						search={searchSongs}
						add={addSong}
						placeholder="Search karaoke songs..."
						persistKey={`host:${code}`}
						inQueue={activeOwnedSongIds}
						queuedByOthers={queuedByOthers}
						playingByOthers={playingByOthers}
						nowPlayingOwnedId={nowPlayingOwnedId}
						suggest={(query) => api.hostSuggest(code, pin, query)}
					/>
				</section>
			</div>
		</div>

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

	@media (max-width: 560px) {
		.hide-sm {
			display: none;
		}
	}
</style>
