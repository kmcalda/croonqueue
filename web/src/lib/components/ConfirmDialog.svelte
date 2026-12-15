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
		width: min(26rem, calc(100vw - 2rem));
		padding: 0;
		border: 1px solid rgba(255, 255, 255, 0.16);
		border-radius: 1.3rem;
		background:
			linear-gradient(145deg, rgba(255, 255, 255, 0.1), rgba(255, 255, 255, 0.045)),
			#140b25;
		color: var(--text);
		box-shadow: 0 28px 80px rgba(0, 0, 0, 0.55);
	}

	.confirm-dialog:modal {
		overscroll-behavior: contain;
	}

	.confirm-dialog::backdrop {
		overflow: hidden;
		overscroll-behavior: contain;
		background: rgba(4, 2, 9, 0.68);
		backdrop-filter: blur(6px);
	}

	.confirm-form {
		display: grid;
		gap: 0.75rem;
		padding: 1.25rem;
	}

	.confirm-form h2 {
		margin: 0;
		font-size: 1.1rem;
	}

	.confirm-form p {
		margin: 0;
		color: var(--muted);
		font-size: 0.88rem;
		line-height: 1.5;
	}

	.confirm-actions {
		display: flex;
		justify-content: flex-end;
		gap: 0.5rem;
		flex-wrap: wrap;
		padding-top: 0.25rem;
	}
</style>
