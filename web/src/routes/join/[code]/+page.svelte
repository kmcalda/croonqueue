<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getRoom, joinRoom } from '#lib/api';
	import Icon from '#lib/components/Icon.svelte';
	import RoomCodeChanger from '#lib/components/RoomCodeChanger.svelte';
	import type { RoomSnapshot } from '#lib/types';
	import { getGuestToken, setGuestToken } from '#lib/session';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let name = $state('');
	let room = $state<RoomSnapshot | null>(null);
	let loading = $state(true);
	let joining = $state(false);
	let missing = $state(false);
	let error = $state('');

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

	async function changeCode(nextCode: string) {
		await goto(`/join/${nextCode}`);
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
			setGuestToken(code, joined.token);
			await goto(`/room/${code}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not join room';
		} finally {
			joining = false;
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
			<RoomCodeChanger {code} onchange={changeCode} />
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
				{/if}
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
							<Icon name="mic" size={17} /> Join room
						{/if}
					</button>
				</form>
			</div>
		{/if}
	</div>
</main>

<style>
	.code-text {
		letter-spacing: 0.12em;
		color: var(--cyan);
	}

	.missing-room {
		display: flex;
		align-items: flex-start;
		gap: 0.55rem;
	}

	.missing-room-icon {
		display: inline-flex;
		flex: 0 0 auto;
		margin-top: 0.1rem;
		color: var(--yellow);
	}
</style>
