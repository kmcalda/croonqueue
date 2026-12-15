<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getRoom, joinRoom } from '#lib/api';
	import type { RoomSnapshot } from '#lib/types';
	import { getGuestToken, setGuestToken } from '#lib/session';

	const code = $derived(String(page.params.code || '').toUpperCase());

	let name = $state('');
	let room = $state<RoomSnapshot | null>(null);
	let loading = $state(true);
	let joining = $state(false);
	let missing = $state(false);
	let error = $state('');

	onMount(() => {
		let cancelled = false;
		(async () => {
			const existing = getGuestToken(code);
			if (existing) {
				try {
					await getRoom(code, existing);
					if (!cancelled) {
						await goto(`/room/${code}`, { replaceState: true });
						return;
					}
				} catch {
					// Token expired or room reset; continue to the join form.
				}
			}
			try {
				const snapshot = await getRoom(code);
				if (!cancelled) room = snapshot;
			} catch {
				if (!cancelled) missing = true;
			} finally {
				if (!cancelled) loading = false;
			}
		})();
		return () => {
			cancelled = true;
		};
	});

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

<main class="center-screen">
	<div class="compact-card stack">
		<div class="landing-hero">
			<img class="logo" src="/app-logo.jpeg" alt="CroonQueue" />
			<h1>Join the party</h1>
			<p>Room <strong class="code-text">{code}</strong></p>
		</div>

		{#if loading}
			<div class="card empty"><span class="spinner"></span> Checking room…</div>
		{:else if missing}
			<div class="card stack">
				<div class="error-box">Room {code} was not found. It may have ended or the server restarted.</div>
				<a class="btn btn-primary btn-block" href="/">Back to home</a>
			</div>
		{:else if room}
			<div class="card stack">
				<div class="row-wrap">
					<span class="pill">{room.guest_count}/{room.max_guests} guests</span>
					{#if room.settings.joins_locked}
						<span class="pill red">Joins locked</span>
					{:else}
						<span class="pill green">Open</span>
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
						disabled={joining || room.settings.joins_locked || room.guest_count >= room.max_guests}
					/>
					{#if error}
						<div class="error-box" role="alert">{error}</div>
					{/if}
					<button
						class="btn btn-primary btn-block"
						type="submit"
						disabled={joining || room.settings.joins_locked || room.guest_count >= room.max_guests}
					>
						{#if joining}<span class="spinner"></span> Joining…{:else}Join room{/if}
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
</style>
