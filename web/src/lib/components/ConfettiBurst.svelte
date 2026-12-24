<script lang="ts">
	import { onMount } from 'svelte';

	let { hold = false }: { hold?: boolean } = $props();

	interface ConfettiPiece {
		x: number;
		phase: number;
		speed: number;
		size: number;
		color: string;
		spin: number;
		drift: number;
	}

	const COLORS = ['#FF5FB0', '#FFD25A', '#9B6BFF', '#6FD8FF', '#FFFFFF'];
	const PIECES = 64;
	const DELAY_MS = 2300;
	const DURATION_MS = 2500;
	const MAX_CANVAS_DPR = 1.5;
	const MAX_CANVAS_PIXELS = 1_200_000;
	const FADE_OUT_MS = 350;

	let canvas: HTMLCanvasElement | null = $state(null);

	onMount(() => {
		if (!canvas) return;
		if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

		const context = canvas.getContext('2d');
		if (!context) return;

		const pieces: ConfettiPiece[] = Array.from({ length: PIECES }, () => ({
			x: Math.random(),
			phase: Math.random(),
			speed: 0.7 + Math.random() * 0.8,
			size: 4 + Math.random() * 6,
			color: COLORS[Math.floor(Math.random() * COLORS.length)],
			spin: -180 + Math.random() * 360,
			drift: -0.06 + Math.random() * 0.12
		}));

		let width = 0;
		let height = 0;
		let frameId: number | null = null;
		let startTimer: ReturnType<typeof setTimeout> | null = null;

		const resize = () => {
			if (!canvas) return;
			width = window.innerWidth;
			height = window.innerHeight;
			const maxDprForBudget = Math.sqrt(
				MAX_CANVAS_PIXELS / Math.max(1, width * height)
			);
			const scale = Math.min(
				window.devicePixelRatio || 1,
				MAX_CANVAS_DPR,
				maxDprForBudget
			);
			canvas.width = Math.max(1, Math.round(width * scale));
			canvas.height = Math.max(1, Math.round(height * scale));
			canvas.style.width = `${width}px`;
			canvas.style.height = `${height}px`;
			context.setTransform(scale, 0, 0, scale, 0, 0);
		};

		const draw = (progress: number, fadeOut: number) => {
			context.clearRect(0, 0, width, height);
			if (progress <= 0 || fadeOut <= 0) return;
			for (const piece of pieces) {
				const y = height * ((((progress * piece.speed + piece.phase) % 1) * 1.1) - 0.05);
				const x =
					width *
					(piece.x + piece.drift * Math.sin(progress * 2 * Math.PI + piece.phase));
				const fade = Math.min(1, Math.max(0, 0.35 + 0.65 * (1 - y / height)));
				context.save();
				context.translate(x, y);
				context.rotate((piece.spin * progress * Math.PI) / 180);
				context.globalAlpha = fade * fadeOut;
				context.fillStyle = piece.color;
				context.fillRect(-piece.size / 2, -piece.size / 4, piece.size, piece.size * 0.55);
				context.restore();
			}
		};

		let startTime = 0;
		let fadeStart: number | null = null;
		const frame = (now: number) => {
			const elapsed = now - startTime;
			if (hold) {
				if (fadeStart !== null) fadeStart = null;
				draw(elapsed / DURATION_MS, 1);
				frameId = requestAnimationFrame(frame);
				return;
			}
			if (fadeStart === null && elapsed >= DURATION_MS - FADE_OUT_MS) {
				fadeStart = now;
			}
			if (fadeStart !== null) {
				const fadeElapsed = now - fadeStart;
				if (fadeElapsed >= FADE_OUT_MS) {
					context.clearRect(0, 0, width, height);
					frameId = null;
					return;
				}
				draw(elapsed / DURATION_MS, 1 - fadeElapsed / FADE_OUT_MS);
			} else {
				draw(elapsed / DURATION_MS, 1);
			}
			frameId = requestAnimationFrame(frame);
		};

		resize();
		window.addEventListener('resize', resize);
		startTimer = setTimeout(() => {
			startTime = performance.now();
			frameId = requestAnimationFrame(frame);
		}, DELAY_MS);

		return () => {
			window.removeEventListener('resize', resize);
			if (startTimer) clearTimeout(startTimer);
			if (frameId !== null) cancelAnimationFrame(frameId);
		};
	});
</script>

<canvas class="tv-confetti-canvas" bind:this={canvas} aria-hidden="true"></canvas>

<style>
	.tv-confetti-canvas {
		position: absolute;
		top: 0;
		right: 0;
		bottom: 0;
		left: 0;
		inset: 0;
		width: 100%;
		height: 100%;
		pointer-events: none;
		z-index: 2;
	}
</style>
