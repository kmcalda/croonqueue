<script lang="ts">
	import { onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import { copyText } from '#lib/format';
	import type { RoomSnapshot } from '#lib/types';

	interface Props {
		open: boolean;
		code: string;
		room?: RoomSnapshot | null;
	}

	let { open = $bindable(false), code, room = null }: Props = $props();

	let dialog: HTMLDialogElement | null = $state(null);
	let copied = $state(false);
	let copyError = $state(false);
	let canShare = $state(false);
	let copyTimer: ReturnType<typeof setTimeout> | null = null;

	const titleId = `room-qr-title-${Math.random().toString(36).slice(2, 9)}`;
	const joinUrl = $derived(
		`${typeof window !== 'undefined' ? window.location.origin : ''}/join/${code}`
	);

	onMount(() => {
		canShare = typeof navigator !== 'undefined' && typeof navigator.share === 'function';
		return () => {
			if (copyTimer) clearTimeout(copyTimer);
		};
	});

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			dialog.returnValue = '';
			dialog.showModal();
		} else if (!open && dialog.open) {
			dialog.close();
		}
	});

	function closeDialog() {
		open = false;
		if (dialog?.open) dialog.close('close');
	}

	function handleCancel(event: Event) {
		event.preventDefault();
		closeDialog();
	}

	function handleClose() {
		open = false;
		copied = false;
		copyError = false;
		if (copyTimer) {
			clearTimeout(copyTimer);
			copyTimer = null;
		}
	}

	function handleDialogClick(event: MouseEvent) {
		if (event.target === dialog) closeDialog();
	}

	async function copyInvite() {
		copyError = false;
		const ok = await copyText(joinUrl);
		if (!ok) {
			copyError = true;
			return;
		}
		copied = true;
		if (copyTimer) clearTimeout(copyTimer);
		copyTimer = setTimeout(() => {
			copied = false;
			copyTimer = null;
		}, 1800);
	}

	async function shareInvite() {
		if (!canShare) {
			await copyInvite();
			return;
		}
		copyError = false;
		try {
			await navigator.share({
				title: `Join CroonQueue room ${code}`,
				text: `Join our karaoke room on CroonQueue! Room code: ${code}`,
				url: joinUrl
			});
		} catch (err) {
			if (err instanceof DOMException && err.name === 'AbortError') return;
			await copyInvite();
		}
	}
</script>

<dialog
	bind:this={dialog}
	class="room-qr-dialog"
	aria-labelledby={titleId}
	{...({ closedby: 'any' } as any)}
	oncancel={handleCancel}
	onclose={handleClose}
	onclick={handleDialogClick}
>
	<div class="qr-dialog-form">
		<div class="qr-dialog-head">
			<div class="qr-dialog-title">
				<span class="eyebrow">Invite friends</span>
				<h2 id={titleId}>Share room <span class="code-text">{code}</span></h2>
			</div>
			<button
				type="button"
				class="btn btn-ghost btn-small icon-btn qr-dialog-close"
				onclick={closeDialog}
				aria-label="Close share dialog"
				title="Close"
			>
				<Icon name="x" size={16} />
			</button>
		</div>

		<div class="qr-dialog-frame">
			<img src={`/api/rooms/${code}/qr.svg`} alt={`QR code to join room ${code}`} />
		</div>

		<div class="qr-dialog-info">
			<div class="strong small">Scan to join</div>
			<div class="tiny muted">
				Point a phone camera at the QR code, or share the link below.
			</div>
			<div class="qr-dialog-link" title={joinUrl}>{joinUrl}</div>
			{#if room?.settings.joins_locked}
				<div class="notice-box small">
					Joins are locked by the host. Ask the host to unlock joins before inviting friends.
				</div>
			{:else if room && room.guest_count >= room.max_guests}
				<div class="notice-box small">
					This room is full right now ({room.guest_count}/{room.max_guests}).
				</div>
			{/if}
		</div>

		{#if copyError}
			<div class="error-box small" role="alert">
				Could not copy the link. Long-press the URL above to copy it manually.
			</div>
		{/if}

		<div class="qr-dialog-actions">
			<!-- svelte-ignore a11y_autofocus -->
			<button type="button" class="btn btn-primary icon-label" onclick={copyInvite} autofocus>
				<Icon name={copied ? 'check' : 'copy'} size={15} />
				{copied ? 'Copied!' : 'Copy invite link'}
			</button>
			{#if canShare}
				<button type="button" class="btn icon-label" onclick={shareInvite}>
					<Icon name="share" size={15} /> Share
				</button>
			{/if}
			<button type="button" class="btn btn-ghost" onclick={closeDialog}>Close</button>
		</div>
	</div>
</dialog>

<style>
	.room-qr-dialog {
		width: min(30rem, calc(100vw - 2rem));
		max-height: calc(100vh - 2rem);
		max-height: calc(100dvh - 2rem);
		padding: 0;
		overflow: auto;
		border: 1px solid rgba(255, 255, 255, 0.15);
		border-radius: 22px;
		background:
			linear-gradient(155deg, rgba(255, 255, 255, 0.09), rgba(255, 255, 255, 0.035)),
			#140b25;
		color: var(--text);
		box-shadow:
			0 30px 80px rgba(0, 0, 0, 0.55),
			inset 0 1px 0 rgba(255, 255, 255, 0.08);
	}

	.room-qr-dialog::backdrop {
		background: rgba(4, 2, 9, 0.72);
		backdrop-filter: blur(8px);
	}

	.qr-dialog-form {
		display: flex;
		flex-direction: column;
		gap: 0.85rem;
		padding: 1.35rem;
	}

	.qr-dialog-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 0.6rem;
	}

	.qr-dialog-title {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
		min-width: 0;
	}

	.qr-dialog-title h2 {
		margin: 0;
		font-size: 1.15rem;
		letter-spacing: -0.015em;
	}

	.code-text {
		color: var(--cyan);
		letter-spacing: 0.1em;
	}

	.qr-dialog-close {
		flex: 0 0 auto;
	}

	.qr-dialog-frame {
		width: min(220px, 64vw);
		margin: 0 auto;
		padding: 0.65rem;
		border-radius: 1rem;
		background: #fff;
		box-shadow: 0 14px 34px rgba(0, 0, 0, 0.24);
	}

	.qr-dialog-frame img {
		display: block;
		width: 100%;
		height: auto;
	}

	.qr-dialog-info {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.35rem;
		text-align: center;
	}

	.qr-dialog-link {
		width: 100%;
		margin-top: 0.2rem;
		padding: 0.5rem 0.65rem;
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		background: var(--surface-inset);
		color: var(--muted);
		font-size: 0.74rem;
		line-height: 1.4;
		word-break: break-all;
		user-select: all;
	}

	.qr-dialog-info .notice-box {
		width: 100%;
		margin-top: 0.35rem;
		text-align: left;
	}

	.qr-dialog-actions {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: 0.5rem;
		padding-top: 0.2rem;
	}

	.qr-dialog-actions .btn {
		min-height: 2.65rem;
		padding-inline: 1rem;
	}

	@media (max-width: 420px) {
		.qr-dialog-form {
			padding: 1.15rem;
		}

		.qr-dialog-actions .btn {
			flex: 1 1 auto;
			padding-inline: 0.75rem;
		}
	}
</style>
