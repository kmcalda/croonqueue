<script lang="ts">
	import Icon from '#lib/components/Icon.svelte';

	interface Props {
		used: number;
		limit?: number;
		firstComeFirstServed?: boolean;
		compact?: boolean;
		class?: string;
	}

	let {
		used,
		limit = 10,
		firstComeFirstServed = false,
		compact = false,
		class: className = ''
	}: Props = $props();

	const safeLimit = $derived(Math.max(1, Math.floor(limit || 10)));
	const safeUsed = $derived(Math.max(0, Math.floor(used || 0)));
	const pipCount = $derived(Math.min(safeLimit, 10));
	const filledCount = $derived(Math.min(safeUsed, pipCount));
	const pips = $derived(Array.from({ length: pipCount }, (_, index) => index));
	const left = $derived(Math.max(0, safeLimit - safeUsed));
	const atLimit = $derived(!firstComeFirstServed && safeUsed >= safeLimit);
	const accessibleLabel = $derived(
		firstComeFirstServed
			? `${safeUsed} ${safeUsed === 1 ? 'song' : 'songs'} queued`
			: `${safeUsed} of ${safeLimit} ${safeLimit === 1 ? 'slot' : 'slots'} used, ${left} ${left === 1 ? 'slot' : 'slots'} left`
	);
</script>

<div
	class="quota-meter {className}"
	class:at-limit={atLimit}
	class:compact
	role="img"
	aria-label={accessibleLabel}
>
	<span class="quota-count" aria-hidden="true">
		<Icon name="queue" size={compact ? 13 : 14} />
		<span>{firstComeFirstServed ? safeUsed : `${safeUsed}/${safeLimit}`}</span>
	</span>
	{#if !firstComeFirstServed}
		<span class="quota-slots" aria-hidden="true">
			{#each pips as index (index)}
				<span class="quota-slot" class:filled={index < filledCount}></span>
			{/each}
		</span>
	{/if}
</div>

<style>
	.quota-meter {
		display: inline-flex;
		align-items: center;
		gap: 0.42rem;
		font-size: 0.74rem;
		line-height: 1.2;
		color: var(--muted);
	}

	.quota-meter.compact {
		gap: 0.34rem;
		font-size: 0.7rem;
	}

	.quota-count {
		display: inline-flex;
		align-items: center;
		gap: 0.25rem;
		color: var(--text-soft);
		font-weight: 750;
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.quota-meter.compact .quota-count {
		gap: 0.2rem;
	}

	.quota-count :global(.icon) {
		color: var(--cyan);
		flex: none;
	}

	.quota-slots {
		display: inline-flex;
		align-items: center;
		gap: 0.18rem;
	}

	.quota-slot {
		width: 0.42rem;
		height: 0.42rem;
		border-radius: 999px;
		border: 1px solid rgba(255, 255, 255, 0.24);
		background: transparent;
		flex: none;
	}

	.quota-slot.filled {
		border-color: transparent;
		background: var(--cyan);
	}

	.quota-meter.at-limit .quota-count {
		color: var(--yellow);
	}

	.quota-meter.at-limit .quota-count :global(.icon) {
		color: var(--yellow);
	}

	.quota-meter.at-limit .quota-slot.filled {
		background: var(--yellow);
	}
</style>
