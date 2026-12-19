<script lang="ts">
	import Icon from './Icon.svelte';
	import Marquee from './Marquee.svelte';

	interface Props {
		name: string;
		size?: number;
	}

	let { name, size = 13 }: Props = $props();
</script>

{#if name}
	<span class="pill pink singer-pill" title={name}>
		<Icon name="mic" {size} />
		<span class="singer-pill-name">
			<Marquee text={name} speed={28} gap={24} />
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

	.singer-pill-name :global(.marquee) {
		display: block;
		width: 100%;
	}
</style>
