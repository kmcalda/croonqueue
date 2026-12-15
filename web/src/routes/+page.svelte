<script lang="ts">
	import { goto } from '$app/navigation';
	import { createRoom } from '#lib/api';
	import { formatRoomCodeInput } from '#lib/format';
	import { setTvToken } from '#lib/session';

	let code = $state('');
	let creating = $state(false);
	let error = $state('');

	async function startRoom() {
		if (creating) return;
		creating = true;
		error = '';
		try {
			const created = await createRoom();
			setTvToken(created.code, created.tv_token);
			await goto(`/tv/${created.code}`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not create room';
		} finally {
			creating = false;
		}
	}

	function cleanedCode(): string {
		return formatRoomCodeInput(code);
	}

	function joinAsGuest() {
		const value = cleanedCode();
		if (value.length !== 6) {
			error = 'Enter the 6-character room code';
			return;
		}
		error = '';
		goto(`/join/${value}`);
	}

	function openHost() {
		const value = cleanedCode();
		if (value.length !== 6) {
			error = 'Enter the 6-character room code';
			return;
		}
		error = '';
		goto(`/host/${value}`);
	}

	function onCodeInput(event: Event) {
		const target = event.currentTarget as HTMLInputElement;
		code = formatRoomCodeInput(target.value);
	}
</script>

<svelte:head><title>CroonQueue — Karaoke from any screen</title></svelte:head>

<main class="landing">
	<div class="landing-card">
		<div class="landing-hero">
			<img class="logo" src="/app-logo.jpeg" alt="CroonQueue" />
			<h1>CroonQueue</h1>
			<p>Turn any browser into a karaoke room. Queue songs from your phone, sing along on the big screen.</p>
		</div>

		<div class="card stack">
			<div class="eyebrow">Big screen / TV</div>
			<button class="btn btn-primary btn-block" onclick={startRoom} disabled={creating}>
				{#if creating}<span class="spinner"></span> Starting room…{:else}Start a karaoke room{/if}
			</button>
			<div class="small muted">
				Creates a room on this browser, shows a QR code for guests, and plays videos with the
				YouTube player.
			</div>
		</div>

		<div class="divider">or use a room code</div>

		<div class="card stack">
			<input
				class="input code-input"
				value={code}
				oninput={onCodeInput}
				placeholder="ABC123"
				maxlength="6"
				autocapitalize="characters"
				autocomplete="off"
				aria-label="Room code"
			/>
			<div class="row">
				<button class="btn btn-primary grow" onclick={joinAsGuest} disabled={code.length !== 6}>
					Join as guest
				</button>
				<button class="btn grow" onclick={openHost} disabled={code.length !== 6}>
					Host panel
				</button>
			</div>
		</div>

		{#if error}
			<div class="error-box" role="alert">{error}</div>
		{/if}
	</div>
</main>
