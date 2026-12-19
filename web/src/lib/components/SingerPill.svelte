<script lang="ts">
	import Icon from './Icon.svelte';
	import Marquee from './Marquee.svelte';

	interface Props {
		name: string;
		size?: number;
	}

	let { name, size = 13 }: Props = $props();

	const trimmedName = $derived(name.trim());
	const forceScroll = $derived(trimmedName.length >= 6);
	const forcedWidth = $derived(
		forceScroll
			? `${Math.min(11, Math.max(5.25, trimmedName.length * 0.5)).toFixed(2)}rem`
			: undefined
	);
</script>

{#if name}
	<span class="pill pink singer-pill" title={name}>
		<Icon name="mic" {size} />
		<span
			class="singer-pill-name"
			class:forced={forceScroll}
			style={forcedWidth ? `--singer-name-width: ${forcedWidth}` : undefined}
		>
			<Marquee text={name} speed={28} gap={24} always={forceScroll} />
		</span>
	</span>
{/if}

<style>
	.singer-pill {
		max-width: 100%;
		min-width: 0;
	}

	.singer-pill :global(.icon) {
		color: var(--cyan);
	}

	.singer-pill-name {
		display: block;
		width: auto;
		width: max-content;
		min-width: 0;
		max-width: min(11rem, 42vw);
		overflow: hidden;
	}

	.singer-pill-name.forced {
		width: var(--singer-name-width, 5.25rem);
	}

	.singer-pill-name :global(.marquee) {
		display: block;
		width: 100%;
	}
</style>
