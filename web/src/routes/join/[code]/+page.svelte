<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import {
		ApiError,
		cancelJoinRequest,
		getRoom,
		joinRequestStatus,
		joinRoom
	} from '#lib/api';
	import Icon from '#lib/components/Icon.svelte';
	import type { RoomSnapshot } from '#lib/types';
	import { getGuestToken, setGuestToken } from '#lib/session';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let name = $state('');
	let room = $state<RoomSnapshot | null>(null);
	let loading = $state(true);
	let joining = $state(false);
	let missing = $state(false);
	let error = $state('');
	let pendingRequest = $state<{ id: string; name: string } | null>(null);
	let cancelling = $state(false);

	$effect(() => {
		const currentCode = code;
		const cached = (page.state as { croonqueueJoinRoom?: RoomSnapshot } | null)?.croonqueueJoinRoom;
		const hasCachedRoom = Boolean(cached && cached.code === currentCode);
		let cancelled = false;
		loading = !hasCachedRoom;
		missing = false;
		room = hasCachedRoom && cached ? cached : null;
		error = '';
		(async () => {
			const existing = getGuestToken(currentCode);
			if (existing) {
				try {
					await getRoom(currentCode, existing);
					if (!cancelled) {
						await goto(`/room/${currentCode}`, { replaceState: true });
						return;
					}
				} catch {
					// Token expired or room reset; continue to the join form.
				}
			}
			try {
				const snapshot = await getRoom(currentCode);
				if (!cancelled) {
					room = snapshot;
					missing = false;
				}
			} catch {
				if (!cancelled && !hasCachedRoom) missing = true;
			} finally {
				if (!cancelled) loading = false;
			}
		})();
		return () => {
			cancelled = true;
		};
	});

	$effect(() => {
		const request = pendingRequest;
		const currentCode = code;
		if (!request) return;
		let cancelled = false;
		let timer: ReturnType<typeof setTimeout> | null = null;
		const poll = async () => {
			if (cancelled) return;
			try {
				const result = await joinRequestStatus(currentCode, request.id);
				if (cancelled) return;
				if (result.status === 'approved' && result.token) {
					setGuestToken(currentCode, result.token);
					pendingRequest = null;
					await goto(`/room/${currentCode}`);
					return;
				}
				if (result.status === 'denied') {
					pendingRequest = null;
					error = 'Host declined your request. You can try again.';
					return;
				}
				if (result.status === 'expired') {
					pendingRequest = null;
					error = 'Join request expired. Try again.';
					return;
				}
			} catch (err) {
				if (cancelled) return;
				if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
					pendingRequest = null;
					error = 'This room is no longer available.';
					return;
				}
			}
			if (!cancelled) timer = setTimeout(poll, 1500);
		};
		timer = setTimeout(poll, 800);
		return () => {
			cancelled = true;
			if (timer) clearTimeout(timer);
		};
	});

	async function changeRoom() {
		if (cancelling) return;
		if (pendingRequest) {
			await cancelPending();
		}
		await goto('/');
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const clean = name.trim();
		if (!clean) {
			error = 'Enter a display name';
			return;
		}
		joining = true;
		error = '';
		try {
			const joined = await joinRoom(code, clean);
			if ('token' in joined) {
				setGuestToken(code, joined.token);
				await goto(`/room/${code}`);
			} else {
				pendingRequest = { id: joined.request_id, name: joined.name };
			}
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not join room';
		} finally {
			joining = false;
		}
	}

	async function cancelPending() {
		const request = pendingRequest;
		if (!request || cancelling) return;
		cancelling = true;
		pendingRequest = null;
		error = '';
		try {
			await cancelJoinRequest(code, request.id);
		} catch {
			// Best effort; the request expires on its own.
		} finally {
			cancelling = false;
		}
	}
</script>

<svelte:head><title>Join {code} — CroonQueue</title></svelte:head>

<main class="center-screen join-screen">
	<div class="compact-card stack">
		<div class="landing-hero">
			<a class="logo-halo" href="/" aria-label="CroonQueue home">
				<img class="logo" src="/app-logo-light.png" alt="CroonQueue" />
			</a>
			<span class="pill pink"><Icon name="mic" size={13} /> Guest remote</span>
			<h1>Join the party</h1>
			<p>Room <strong class="code-text">{code}</strong></p>
			<div class="change-room">
				<button
					type="button"
					class="btn btn-ghost btn-small icon-label"
					onclick={changeRoom}
					disabled={cancelling}
				>
					<Icon name="settings" size={13} /> Change room
				</button>
			</div>
		</div>

		{#if loading}
			<div class="card empty"><span class="spinner"></span> Checking room…</div>
		{:else if missing}
			<div class="card stack">
				<div class="error-box missing-room" role="alert">
					<span class="missing-room-icon"><Icon name="alert" size={20} /></span>
					<span>Room {code} was not found. It may have ended or the server restarted.</span>
				</div>
				<a class="btn btn-primary btn-block icon-label" href="/"><Icon name="home" size={16} /> Back to home</a>
			</div>
		{:else if room}
			<div class="card stack">
				<div class="row-wrap">
					<span class="pill"><Icon name="users" size={13} /> {room.guest_count}/{room.max_guests} guests</span>
					{#if room.settings.joins_locked}
						<span class="pill red"><Icon name="lock" size={13} /> Joins locked</span>
					{:else}
						<span class="pill green"><span class="pulse-dot"></span> Open</span>
					{/if}
				</div>
				{#if room.settings.joins_locked}
					<div class="notice-box">The host has locked this room. Ask them to unlock joins.</div>
				{:else if room.guest_count >= room.max_guests}
					<div class="notice-box">This room is full right now.</div>
				{:else if room.settings.strict_join && !pendingRequest}
					<div class="notice-box small">This room requires host approval before you can join.</div>
				{/if}
				{#if pendingRequest}
					<div class="stack join-waiting">
						<div class="row-wrap" style="justify-content: center">
							<span class="pill yellow"><span class="pulse-dot"></span> Waiting for approval</span>
						</div>
						<div class="small muted" style="text-align: center">
							Waiting for the host to admit <strong>{pendingRequest.name}</strong>…
						</div>
						<button
							class="btn btn-ghost btn-block"
							type="button"
							onclick={cancelPending}
							disabled={cancelling}
						>
							{#if cancelling}<span class="spinner"></span> Cancelling…{:else}Cancel request{/if}
						</button>
					</div>
				{:else}
					<form class="stack" onsubmit={submit}>
						<label class="small muted" for="guest-name">Your name</label>
						<input
							id="guest-name"
							class="input"
							bind:value={name}
							placeholder="Display name"
							maxlength="24"
							autocomplete="nickname"
							enterkeyhint="go"
							disabled={joining || room.settings.joins_locked || room.guest_count >= room.max_guests}
						/>
						{#if error}
							<div class="error-box" role="alert">{error}</div>
						{/if}
						<button
							class="btn btn-primary btn-block btn-large"
							type="submit"
							disabled={joining || room.settings.joins_locked || room.guest_count >= room.max_guests}
						>
							{#if joining}<span class="spinner"></span> Joining…{:else}
								<Icon name="mic" size={17} />
								{room.settings.strict_join ? 'Request to join' : 'Join room'}
							{/if}
						</button>
					</form>
				{/if}
			</div>
		{/if}
	</div>
</main>

<style>
	.code-text {
		letter-spacing: 0.12em;
		color: var(--cyan);
	}

	.change-room {
		display: flex;
		justify-content: center;
		margin-top: 0.45rem;
	}

	.missing-room {
		display: flex;
		align-items: flex-start;
		gap: 0.55rem;
	}

	.join-waiting {
		padding: 0.5rem 0 0.15rem;
	}

	.missing-room-icon {
		display: inline-flex;
		flex: 0 0 auto;
		margin-top: 0.1rem;
		color: var(--yellow);
	}
</style>
