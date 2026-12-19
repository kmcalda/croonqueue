<script lang="ts">
	import { onMount } from 'svelte';

	interface Props {
		open: boolean;
		title: string;
		message: string;
		confirmLabel?: string;
		cancelLabel?: string;
		danger?: boolean;
		onconfirm: () => void;
		oncancel?: () => void;
	}

	let {
		open = $bindable(false),
		title,
		message,
		confirmLabel = 'Confirm',
		cancelLabel = 'Cancel',
		danger = false,
		onconfirm,
		oncancel
	}: Props = $props();

	const titleId = `confirm-title-${Math.random().toString(36).slice(2, 9)}`;
	let dialog: HTMLDialogElement | null = $state(null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			dialog.returnValue = '';
			dialog.showModal();
		} else if (!open && dialog.open) {
			dialog.close();
		}
	});

	onMount(() => {
		if (!dialog || 'closedBy' in HTMLDialogElement.prototype) return;
		// Progressive fallback for browsers without `closedby="any"`.
		const isOutside = (event: PointerEvent, element: HTMLDialogElement) => {
			const rect = element.getBoundingClientRect();
			return (
				event.clientX < rect.left ||
				event.clientX > rect.right ||
				event.clientY < rect.top ||
				event.clientY > rect.bottom
			);
		};
		let pressedOutside = false;
		const onPointerDown = (event: PointerEvent) => {
			if (dialog) pressedOutside = isOutside(event, dialog);
		};
		const onPointerUp = (event: PointerEvent) => {
			const shouldDismiss = dialog && pressedOutside && isOutside(event, dialog);
			pressedOutside = false;
			if (shouldDismiss) decide('cancel');
		};
		dialog.addEventListener('pointerdown', onPointerDown);
		dialog.addEventListener('pointerup', onPointerUp);
		return () => {
			dialog?.removeEventListener('pointerdown', onPointerDown);
			dialog?.removeEventListener('pointerup', onPointerUp);
		};
	});

	function decide(result: 'confirm' | 'cancel') {
		if (!dialog || !open) return;
		const element = dialog;
		open = false;
		element.close(result);
		if (result === 'confirm') {
			onconfirm();
		} else {
			oncancel?.();
		}
	}

	function handleCancel(event: Event) {
		event.preventDefault();
		decide('cancel');
	}

	function handleClose() {
		if (dialog) dialog.returnValue = '';
	}
</script>

<dialog
	bind:this={dialog}
	class="confirm-dialog"
	aria-labelledby={titleId}
	{...({ closedby: 'any' } as any)}
	oncancel={handleCancel}
	onclose={handleClose}
>
	<div class="confirm-form">
		<h2 id={titleId}>{title}</h2>
		<p>{message}</p>
		<div class="confirm-actions">
			<!-- svelte-ignore a11y_autofocus -->
			<button type="button" class="btn btn-ghost" autofocus onclick={() => decide('cancel')}>
				{cancelLabel}
			</button>
			<button
				type="button"
				class="btn {danger ? 'btn-danger' : 'btn-primary'}"
				onclick={() => decide('confirm')}
			>
				{confirmLabel}
			</button>
		</div>
	</div>
</dialog>

<style>
	.confirm-dialog {
		width: min(27rem, calc(100vw - 2rem));
		padding: 0;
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

	.confirm-dialog:modal {
		overscroll-behavior: contain;
	}

	.confirm-dialog::backdrop {
		overflow: hidden;
		overscroll-behavior: contain;
		background: rgba(4, 2, 9, 0.72);
		backdrop-filter: blur(8px);
	}

	.confirm-form {
		display: grid;
		gap: 0.85rem;
		padding: 1.4rem;
	}

	.confirm-form h2 {
		margin: 0;
		font-size: 1.15rem;
		letter-spacing: -0.015em;
	}

	.confirm-form p {
		margin: 0;
		color: var(--muted);
		font-size: 0.89rem;
		line-height: 1.55;
	}

	.confirm-actions {
		display: flex;
		justify-content: flex-end;
		gap: 0.5rem;
		flex-wrap: wrap;
		padding-top: 0.35rem;
	}

	.confirm-actions .btn {
		min-height: 2.65rem;
		padding-inline: 1.1rem;
	}

	@media (max-width: 420px) {
		.confirm-form {
			padding: 1.15rem;
		}

		.confirm-actions .btn {
			flex: 1;
		}
	}
</style>
