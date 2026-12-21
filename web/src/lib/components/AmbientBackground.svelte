<script lang="ts">
	import Icon from '#lib/components/Icon.svelte';

	const NOTES = [
		{ icon: 'music', size: 34, cls: 'note-1' },
		{ icon: 'mic', size: 30, cls: 'note-2' },
		{ icon: 'sparkles', size: 30, cls: 'note-3' },
		{ icon: 'music', size: 28, cls: 'note-4' },
		{ icon: 'star', size: 24, cls: 'note-5' },
		{ icon: 'music', size: 26, cls: 'note-6' }
	];
	const EQ_BARS = [0, 1, 2, 3, 4, 5, 6];
</script>

<div class="ambient-stage" aria-hidden="true">
	<div class="ambient-aurora aurora-1"></div>
	<div class="ambient-aurora aurora-2"></div>
	<div class="ambient-aurora aurora-3"></div>

	<div class="ambient-beam beam-1"></div>
	<div class="ambient-beam beam-2"></div>
	<div class="ambient-beam beam-3"></div>

	<div class="ambient-orb orb-1"></div>
	<div class="ambient-orb orb-2"></div>
	<div class="ambient-orb orb-3"></div>
	<div class="ambient-orb orb-4"></div>
	<div class="ambient-orb orb-5"></div>

	{#each NOTES as note (note.cls)}
		<span class="ambient-note {note.cls}">
			<Icon name={note.icon} size={note.size} />
		</span>
	{/each}

	{#each EQ_BARS as index (index)}
		<span
			class="eq-bar eq-left"
			style={`--eq-index: ${index}; --bar-duration: ${0.9 + (index % 3) * 0.32}s; --bar-delay: -${index * 0.17}s; --bar-height: ${34 + ((index * 37) % 56)}%`}
		></span>
		<span
			class="eq-bar eq-right"
			style={`--eq-index: ${index}; --bar-duration: ${1.05 + (index % 2) * 0.3}s; --bar-delay: -${index * 0.21}s; --bar-height: ${38 + ((index * 29) % 52)}%`}
		></span>
	{/each}

	<div class="ambient-vignette"></div>
</div>

<style>
	.ambient-stage {
		position: fixed;
		top: 0;
		right: 0;
		bottom: 0;
		left: 0;
		inset: 0;
		z-index: 0;
		overflow: hidden;
		pointer-events: none;
	}

	.ambient-stage::before {
		content: '';
		position: absolute;
		top: 0;
		right: 0;
		bottom: 0;
		left: 0;
		inset: 0;
		background-image:
			radial-gradient(circle at 14% 22%, rgba(255, 255, 255, 0.5) 1px, transparent 1.8px),
			radial-gradient(circle at 78% 14%, rgba(255, 255, 255, 0.35) 1px, transparent 1.8px),
			radial-gradient(circle at 62% 68%, rgba(255, 255, 255, 0.3) 1px, transparent 1.8px),
			radial-gradient(circle at 26% 82%, rgba(255, 255, 255, 0.28) 1px, transparent 1.8px),
			radial-gradient(circle at 90% 56%, rgba(255, 255, 255, 0.25) 1px, transparent 1.8px);
		opacity: 0.45;
		animation: twinkle 7s ease-in-out infinite alternate;
	}

	.ambient-aurora {
		position: absolute;
		border-radius: 42% 58% 63% 37% / 44% 39% 61% 56%;
		opacity: 0.52;
		will-change: transform;
		mix-blend-mode: screen;
	}

	.aurora-1 {
		width: 60vw;
		height: 60vw;
		min-width: 26rem;
		min-height: 26rem;
		top: -22vw;
		left: -14vw;
		background: radial-gradient(circle at 35% 35%, rgba(255, 79, 163, 0.75), rgba(255, 79, 163, 0.12) 62%, transparent 72%);
		animation: aurora-drift-1 22s ease-in-out infinite alternate;
	}

	.aurora-2 {
		width: 56vw;
		height: 56vw;
		min-width: 24rem;
		min-height: 24rem;
		top: 8vh;
		right: -20vw;
		background: radial-gradient(circle at 50% 50%, rgba(49, 217, 245, 0.62), rgba(139, 92, 246, 0.16) 58%, transparent 72%);
		animation: aurora-drift-2 26s ease-in-out infinite alternate;
	}

	.aurora-3 {
		width: 64vw;
		height: 48vw;
		min-width: 26rem;
		min-height: 22rem;
		bottom: -24vw;
		left: 24vw;
		background: radial-gradient(circle at 50% 50%, rgba(139, 92, 246, 0.66), rgba(255, 79, 163, 0.14) 58%, transparent 72%);
		animation: aurora-drift-3 24s ease-in-out infinite alternate;
	}

	.ambient-beam {
		position: absolute;
		top: -30vh;
		width: 12vw;
		min-width: 5rem;
		height: 160vh;
		background: linear-gradient(to bottom, transparent, rgba(49, 217, 245, 0.13) 35%, rgba(255, 79, 163, 0.11) 60%, transparent);
		-webkit-mask-image: linear-gradient(to right, transparent, #000 28%, #000 72%, transparent);
		mask-image: linear-gradient(to right, transparent, #000 28%, #000 72%, transparent);
		transform-origin: top center;
		opacity: 0.75;
		will-change: transform;
	}

	.beam-1 {
		left: 12%;
		transform: rotate(22deg);
		animation: beam-sweep-1 19s ease-in-out infinite alternate;
	}

	.beam-2 {
		left: 48%;
		width: 9vw;
		background: linear-gradient(to bottom, transparent, rgba(255, 79, 163, 0.13) 40%, rgba(139, 92, 246, 0.12) 66%, transparent);
		transform: rotate(-18deg);
		animation: beam-sweep-2 24s ease-in-out infinite alternate;
	}

	.beam-3 {
		right: 4%;
		width: 14vw;
		background: linear-gradient(to bottom, transparent, rgba(139, 92, 246, 0.12) 42%, rgba(49, 217, 245, 0.12) 66%, transparent);
		transform: rotate(30deg);
		animation: beam-sweep-3 21s ease-in-out infinite alternate;
	}

	.ambient-orb {
		position: absolute;
		border-radius: 999px;
		opacity: 0.55;
		will-change: transform;
	}

	.orb-1 {
		width: 7rem;
		height: 7rem;
		left: 8%;
		top: 34%;
		background: radial-gradient(circle at 35% 35%, rgba(255, 107, 183, 0.85), rgba(255, 79, 163, 0.08) 62%, transparent 100%);
		animation: orb-float 11s ease-in-out infinite alternate;
	}

	.orb-2 {
		width: 4.5rem;
		height: 4.5rem;
		right: 12%;
		top: 26%;
		background: radial-gradient(circle at 35% 35%, rgba(82, 232, 255, 0.8), rgba(49, 217, 245, 0.06) 62%, transparent 100%);
		animation: orb-float 14s -4s ease-in-out infinite alternate;
	}

	.orb-3 {
		width: 5.5rem;
		height: 5.5rem;
		left: 22%;
		bottom: 14%;
		background: radial-gradient(circle at 35% 35%, rgba(170, 126, 255, 0.8), rgba(139, 92, 246, 0.06) 62%, transparent 100%);
		animation: orb-float 13s -7s ease-in-out infinite alternate;
	}

	.orb-4 {
		width: 3rem;
		height: 3rem;
		right: 24%;
		bottom: 22%;
		background: radial-gradient(circle at 35% 35%, rgba(255, 217, 102, 0.75), rgba(251, 191, 36, 0.05) 62%, transparent 100%);
		animation: orb-float 10s -3s ease-in-out infinite alternate;
	}

	.orb-5 {
		width: 2.2rem;
		height: 2.2rem;
		right: 8%;
		bottom: 42%;
		background: radial-gradient(circle at 35% 35%, rgba(255, 157, 214, 0.78), rgba(255, 79, 163, 0.05) 62%, transparent 100%);
		animation: orb-float 12s -6s ease-in-out infinite alternate;
	}

	.ambient-note {
		--rot: 0deg;
		position: absolute;
		width: 4rem;
		height: 4rem;
		display: grid;
		place-items: center;
		border-radius: 1.35rem;
		color: rgba(255, 255, 255, 0.8);
		background: linear-gradient(145deg, rgba(255, 79, 163, 0.2), rgba(139, 92, 246, 0.09));
		border: 1px solid rgba(255, 255, 255, 0.14);
		box-shadow: 0 18px 42px rgba(0, 0, 0, 0.24);
		transform: rotate(var(--rot));
		animation: note-drift 9s ease-in-out infinite alternate;
		will-change: transform;
	}

	.note-1 {
		top: 10%;
		left: 6%;
		--rot: -12deg;
		animation-duration: 8s;
	}

	.note-2 {
		top: 17%;
		right: 8%;
		--rot: 11deg;
		animation-duration: 10.5s;
		color: var(--cyan);
		background: linear-gradient(145deg, rgba(49, 217, 245, 0.22), rgba(139, 92, 246, 0.1));
	}

	.note-3 {
		top: 50%;
		left: 3%;
		--rot: 9deg;
		animation-duration: 12s;
		color: var(--yellow);
		background: linear-gradient(145deg, rgba(251, 191, 36, 0.17), rgba(255, 79, 163, 0.1));
	}

	.note-4 {
		top: 58%;
		right: 4%;
		--rot: -9deg;
		animation-duration: 9.5s;
		width: 3.4rem;
		height: 3.4rem;
	}

	.note-5 {
		top: 78%;
		left: 14%;
		--rot: 16deg;
		animation-duration: 11.5s;
		width: 3rem;
		height: 3rem;
		color: #ffd166;
		background: rgba(255, 255, 255, 0.04);
	}

	.note-6 {
		top: 36%;
		right: 21%;
		--rot: -14deg;
		animation-duration: 13s;
		width: 2.8rem;
		height: 2.8rem;
		opacity: 0.75;
		background: linear-gradient(145deg, rgba(139, 92, 246, 0.22), rgba(49, 217, 245, 0.09));
	}

	.eq-bar {
		position: absolute;
		bottom: 0;
		width: 0.42rem;
		height: var(--bar-height);
		border-radius: 999px 999px 0 0;
		background: linear-gradient(to top, rgba(255, 79, 163, 0.04), rgba(49, 217, 245, 0.32));
		transform-origin: bottom;
		animation: eq-bounce var(--bar-duration) ease-in-out infinite alternate;
		animation-delay: var(--bar-delay);
		opacity: 0.65;
		will-change: transform;
	}

	.eq-left {
		left: calc(1.4rem + var(--eq-index, 0) * 0.72rem);
	}

	.eq-right {
		right: calc(1.4rem + var(--eq-index, 0) * 0.72rem);
	}

	.ambient-vignette {
		position: absolute;
		top: 0;
		right: 0;
		bottom: 0;
		left: 0;
		inset: 0;
		background:
			radial-gradient(120% 90% at 50% 45%, transparent 48%, rgba(4, 2, 9, 0.55) 100%),
			linear-gradient(to bottom, rgba(4, 2, 9, 0.18), transparent 22%, transparent 78%, rgba(4, 2, 9, 0.36));
	}

	@keyframes twinkle {
		from {
			opacity: 0.22;
		}
		to {
			opacity: 0.55;
		}
	}

	@keyframes aurora-drift-1 {
		from {
			transform: translate3d(-4%, -3%, 0) scale(1) rotate(0deg);
		}
		to {
			transform: translate3d(10%, 8%, 0) scale(1.18) rotate(18deg);
		}
	}

	@keyframes aurora-drift-2 {
		from {
			transform: translate3d(5%, -6%, 0) scale(1.05) rotate(0deg);
		}
		to {
			transform: translate3d(-11%, 10%, 0) scale(1.2) rotate(-16deg);
		}
	}

	@keyframes aurora-drift-3 {
		from {
			transform: translate3d(-6%, 6%, 0) scale(1);
		}
		to {
			transform: translate3d(9%, -9%, 0) scale(1.16);
		}
	}

	@keyframes beam-sweep-1 {
		from {
			transform: rotate(18deg) translateX(-4vw);
			opacity: 0.45;
		}
		to {
			transform: rotate(28deg) translateX(6vw);
			opacity: 0.85;
		}
	}

	@keyframes beam-sweep-2 {
		from {
			transform: rotate(-23deg) translateX(5vw);
			opacity: 0.4;
		}
		to {
			transform: rotate(-11deg) translateX(-6vw);
			opacity: 0.8;
		}
	}

	@keyframes beam-sweep-3 {
		from {
			transform: rotate(24deg) translateX(-3vw);
			opacity: 0.4;
		}
		to {
			transform: rotate(34deg) translateX(4vw);
			opacity: 0.78;
		}
	}

	@keyframes orb-float {
		from {
			transform: translate3d(0, 0, 0) scale(1);
		}
		to {
			transform: translate3d(1.6rem, -2.4rem, 0) scale(1.14);
		}
	}

	@keyframes note-drift {
		from {
			transform: translateY(0) rotate(var(--rot));
		}
		to {
			transform: translateY(-22px) translateX(8px) rotate(calc(var(--rot) * -1));
		}
	}

	@keyframes eq-bounce {
		from {
			transform: scaleY(0.35);
		}
		to {
			transform: scaleY(1);
		}
	}

	@media (max-width: 640px) {
		.ambient-note {
			opacity: 0.45;
			width: 3rem;
			height: 3rem;
			border-radius: 1rem;
		}

		.note-1 {
			left: -0.5rem;
		}

		.note-2 {
			right: -0.5rem;
		}

		.note-3 {
			left: -0.6rem;
		}

		.note-4 {
			right: -0.5rem;
		}

		.note-6 {
			display: none;
		}

		.ambient-beam {
			opacity: 0.45;
		}

		.eq-bar {
			width: 0.3rem;
		}

		.eq-left {
			left: calc(0.7rem + var(--eq-index, 0) * 0.5rem);
		}

		.eq-right {
			right: calc(0.7rem + var(--eq-index, 0) * 0.5rem);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.ambient-stage *,
		.ambient-stage::before {
			animation: none !important;
		}
	}
</style>
