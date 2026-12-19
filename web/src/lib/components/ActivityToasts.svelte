<script lang="ts">
	import Icon from './Icon.svelte';
	import type { ActivityEvent } from '#lib/types';

	interface Props {
		items: ActivityEvent[];
	}

	let { items }: Props = $props();
</script>

{#if items.length > 0}
	<div class="activity-toasts" aria-live="polite">
		{#each items as item (item.id)}
			<div class="activity-toast" role="status">
				<span class="activity-toast-icon">
					<Icon name={item.kind === 'guest_joined' ? 'users' : 'music'} size={15} />
				</span>
				<span class="activity-toast-text">{item.message}</span>
			</div>
		{/each}
	</div>
{/if}

<style>
	.activity-toasts {
		position: fixed;
		top: max(4.7rem, calc(env(safe-area-inset-top, 0px) + 4rem));
		right: max(1rem, env(safe-area-inset-right, 0px));
		z-index: 70;
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		gap: 0.45rem;
		width: min(calc(100vw - 2rem), 26rem);
		pointer-events: none;
	}

	.activity-toast {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		max-width: 100%;
		padding: 0.65rem 1rem;
		border-radius: 16px;
		border: 1px solid rgba(255, 255, 255, 0.14);
		background:
			linear-gradient(145deg, rgba(255, 255, 255, 0.09), rgba(255, 255, 255, 0.03)),
			rgba(9, 4, 18, 0.92);
		box-shadow: 0 18px 42px rgba(0, 0, 0, 0.45);
		backdrop-filter: blur(16px) saturate(120%);
		color: var(--text);
		font-size: 0.85rem;
		font-weight: 650;
		animation:
			activity-in 0.25s ease both,
			activity-out 0.3s ease 3.7s forwards;
	}

	.activity-toast-icon {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 1.7rem;
		height: 1.7rem;
		border-radius: 999px;
		color: var(--cyan);
		background: rgba(49, 217, 245, 0.1);
		flex: 0 0 auto;
	}

	.activity-toast-text {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	@keyframes activity-in {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}

	@keyframes activity-out {
		from {
			opacity: 1;
		}
		to {
			opacity: 0;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.activity-toast {
			animation: none;
		}
	}
</style>
