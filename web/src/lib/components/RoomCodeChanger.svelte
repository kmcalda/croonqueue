<script lang="ts">
	import Icon from './Icon.svelte';
	import { formatRoomCodeInput } from '#lib/format';

	interface Props {
		code: string;
		onchange: (nextCode: string) => void | Promise<void>;
	}

	let { code, onchange }: Props = $props();
	let editing = $state(false);
	let value = $state('');
	let error = $state('');
	let busy = $state(false);

	function start() {
		value = '';
		error = '';
		editing = true;
	}

	function cancel() {
		if (busy) return;
		editing = false;
		error = '';
	}

	function onInput(event: Event) {
		const target = event.currentTarget as HTMLInputElement;
		value = formatRoomCodeInput(target.value);
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		const next = formatRoomCodeInput(value);
		if (next.length !== 6) {
			error = 'Enter the 6-character room code';
			return;
		}
		if (next === code) {
			editing = false;
			error = '';
			return;
		}
		error = '';
		busy = true;
		try {
			await onchange(next);
			editing = false;
		} finally {
			busy = false;
		}
	}
</script>

<div class="code-change">
	{#if editing}
		<form class="code-change-form" onsubmit={submit}>
			<input
				class="input code-input"
				value={value}
				oninput={onInput}
				placeholder="ABC123"
				maxlength="6"
				autocapitalize="characters"
				autocomplete="off"
				enterkeyhint="go"
				spellcheck="false"
				aria-label="New room code"
			/>
			<button class="btn btn-primary btn-small" type="submit" disabled={busy || value.length !== 6}>
				{busy ? '…' : 'Go'}
			</button>
			<button
				class="btn btn-ghost btn-small icon-only"
				type="button"
				onclick={cancel}
				disabled={busy}
				aria-label="Cancel room code change"
			>
				<Icon name="x" size={14} />
			</button>
		</form>
		{#if error}
			<div class="error-box small" role="alert">{error}</div>
		{/if}
	{:else}
		<button class="btn btn-ghost btn-small icon-label" type="button" onclick={start}>
			<Icon name="settings" size={13} /> Change room code
		</button>
	{/if}
</div>

<style>
	.code-change {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.4rem;
		margin-top: 0.45rem;
	}

	.code-change-form {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.4rem;
		flex-wrap: wrap;
	}

	.code-change-form .code-input {
		width: 8.5rem;
		min-height: 2.65rem;
		text-align: center;
		letter-spacing: 0.12em;
	}

	.icon-only {
		padding-inline: 0.55rem;
	}
</style>
