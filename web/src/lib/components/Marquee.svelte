<script lang="ts">
	import { untrack } from 'svelte';

	interface Props {
		text: string;
		speed?: number;
		gap?: number;
		pauseOnHover?: boolean;
		class?: string;
		always?: boolean;
	}

	let {
		text,
		speed = 42,
		gap = 48,
		pauseOnHover = true,
		class: className = '',
		always = false
	}: Props = $props();

	let container: HTMLSpanElement | null = $state(null);
	let firstText: HTMLSpanElement | null = $state(null);
	let overflowing = $state(false);
	let distance = $state(0);
	let duration = $state(10);
	let extraCopies = $state<string[]>([]);

	function measure() {
		if (!container || !firstText) return;
		const available = container.clientWidth;
		const contentWidth = firstText.getBoundingClientRect().width;
		const shouldScroll =
			contentWidth > 0 && (always || (available > 0 && contentWidth > available + 1));
		if (shouldScroll) {
			const total = contentWidth + gap;
			const copies = always ? Math.max(2, Math.ceil((available + total) / total)) : 2;
			const nextDuration = Math.max(4, total / Math.max(12, speed));
			if (!overflowing) overflowing = true;
			if (distance !== total) distance = total;
			if (duration !== nextDuration) duration = nextDuration;
			if (extraCopies.length !== copies - 1) {
				extraCopies = Array.from({ length: copies - 1 }, (_, index) => String(index));
			}
		} else {
			if (overflowing) overflowing = false;
			if (distance !== 0) distance = 0;
			if (extraCopies.length !== 0) extraCopies = [];
		}
	}

	$effect(() => {
		const currentText = text;
		const currentSpeed = speed;
		const currentAlways = always;
		void currentText;
		void currentSpeed;
		void currentAlways;
		void gap;
		if (!container || !firstText) return;
		untrack(measure);
		const observer = new ResizeObserver(() => measure());
		observer.observe(container);
		observer.observe(firstText);
		if (typeof document !== 'undefined' && document.fonts?.ready) {
			void document.fonts.ready.then(() => measure());
		}
		return () => observer.disconnect();
	});
</script>

<span
	class="marquee {className}"
	class:overflowing
	class:pause-on-hover={pauseOnHover}
	style={`--marquee-gap: ${gap}px`}
	bind:this={container}
>
	<span class="sr-only">{text}</span>
	<span
		class="marquee-track"
		style={`--marquee-duration: ${duration}s; --marquee-distance: -${distance}px`}
		aria-hidden="true"
	>
		<span class="marquee-segment">
			<span class="marquee-text" bind:this={firstText}>{text}</span>
		</span>
		{#each extraCopies as key (key)}
			<span class="marquee-segment">
				<span class="marquee-text">{text}</span>
			</span>
		{/each}
	</span>
</span>

<style>
	.sr-only {
		position: absolute;
		width: 1px;
		height: 1px;
		padding: 0;
		margin: -1px;
		overflow: hidden;
		clip: rect(0, 0, 0, 0);
		white-space: nowrap;
		border: 0;
	}

	.marquee {
		display: block;
		width: 100%;
		min-width: 0;
		max-width: 100%;
		overflow: hidden;
		white-space: nowrap;
	}

	.marquee-track {
		display: inline-flex;
		align-items: center;
		white-space: nowrap;
		will-change: transform;
	}

	.marquee.overflowing .marquee-track {
		display: flex;
		width: max-content;
		animation: marquee-scroll var(--marquee-duration, 10s) linear infinite;
	}

	.marquee.overflowing {
		--marquee-fade: 1.25rem;
		-webkit-mask-image: linear-gradient(
			to right,
			transparent 0,
			#000 var(--marquee-fade),
			#000 calc(100% - var(--marquee-fade)),
			transparent 100%
		);
		mask-image: linear-gradient(
			to right,
			transparent 0,
			#000 var(--marquee-fade),
			#000 calc(100% - var(--marquee-fade)),
			transparent 100%
		);
	}

	.marquee.pause-on-hover:hover .marquee-track,
	.marquee.pause-on-hover:focus-within .marquee-track {
		animation-play-state: paused;
	}

	.marquee-segment {
		display: inline-block;
		flex: 0 0 auto;
	}

	.marquee.overflowing .marquee-segment {
		padding-right: var(--marquee-gap, 48px);
	}

	.marquee-text {
		display: inline-block;
		white-space: nowrap;
	}

	@keyframes marquee-scroll {
		from {
			transform: translateX(0);
		}
		to {
			transform: translateX(var(--marquee-distance, 0px));
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.marquee.overflowing .marquee-track {
			animation: none;
			transform: none;
		}
	}
</style>
