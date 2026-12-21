<script lang="ts">
	import { onMount } from 'svelte';
	import { onAmbientPaused } from '#lib/ambient';

	type Rgb = [number, number, number];

	const PINK: Rgb = [255, 79, 163];
	const CYAN: Rgb = [49, 217, 245];
	const PURPLE: Rgb = [139, 92, 246];
	const YELLOW: Rgb = [251, 191, 36];
	const WHITE: Rgb = [255, 255, 255];
	const TRANSPARENT: Rgb = [0, 0, 0];
	const VIGNETTE: Rgb = [4, 2, 9];

	function rgba(color: Rgb, alpha: number): string {
		return `rgba(${color[0]}, ${color[1]}, ${color[2]}, ${alpha})`;
	}

	interface DotSpec {
		fx: number;
		fy: number;
		radius: number;
		shade: number;
	}

	interface AuroraSpec {
		baseX: number;
		baseY: number;
		radius: number;
		centerColor: Rgb;
		edgeColor: Rgb;
		duration: number;
		phase: number;
		dx: number;
		dy: number;
		rotateDeg: number;
	}

	interface BeamSpec {
		xFrac: number;
		baseAngle: number;
		sweep: number;
		duration: number;
		phase: number;
		colorA: Rgb;
		colorB: Rgb;
	}

	interface OrbSpec {
		leftFrac: number;
		topFrac: number;
		fromRight: boolean;
		size: number;
		duration: number;
		phase: number;
		color: Rgb;
	}

	type NoteKind = 'music' | 'mic' | 'sparkles' | 'star';

	interface NoteSpec {
		topFrac: number;
		sideFrac: number;
		fromRight: boolean;
		size: number;
		rotation: number;
		duration: number;
		phase: number;
		colorA: Rgb;
		colorB: Rgb;
		iconColor: Rgb;
		kind: NoteKind;
		alpha: number;
	}

	// Mirrors android-tv/app/src/main/java/com/croonqueue/tv/ui/AmbientWaitingBackground.kt
	const AURORAS: AuroraSpec[] = [
		{
			baseX: -0.04,
			baseY: 0.05,
			radius: 0.34,
			centerColor: PINK,
			edgeColor: PINK,
			duration: 22,
			phase: 0,
			dx: 0.07,
			dy: 0.05,
			rotateDeg: 18
		},
		{
			baseX: 1.02,
			baseY: 0.34,
			radius: 0.32,
			centerColor: CYAN,
			edgeColor: PURPLE,
			duration: 26,
			phase: 1.4,
			dx: -0.08,
			dy: 0.07,
			rotateDeg: -16
		},
		{
			baseX: 0.56,
			baseY: 1.08,
			radius: 0.36,
			centerColor: PURPLE,
			edgeColor: PINK,
			duration: 24,
			phase: 2.7,
			dx: 0.07,
			dy: -0.06,
			rotateDeg: 12
		}
	];

	const BEAMS: BeamSpec[] = [
		{ xFrac: 0.12, baseAngle: 22, sweep: 5, duration: 19, phase: 0, colorA: CYAN, colorB: PINK },
		{ xFrac: 0.48, baseAngle: -18, sweep: 6, duration: 24, phase: 1.8, colorA: PINK, colorB: PURPLE },
		{ xFrac: 0.86, baseAngle: 30, sweep: 5, duration: 21, phase: 3.4, colorA: PURPLE, colorB: CYAN }
	];

	const ORBS: OrbSpec[] = [
		{ leftFrac: 0.08, topFrac: 0.34, fromRight: false, size: 112, duration: 11, phase: 0, color: [255, 107, 183] },
		{ leftFrac: 0.12, topFrac: 0.26, fromRight: true, size: 72, duration: 14, phase: 2.4, color: [82, 232, 255] },
		{ leftFrac: 0.22, topFrac: 0.14, fromRight: false, size: 88, duration: 13, phase: 4.8, color: [170, 126, 255] },
		{ leftFrac: 0.24, topFrac: 0.22, fromRight: true, size: 48, duration: 10, phase: 1.9, color: [255, 217, 102] },
		{ leftFrac: 0.08, topFrac: 0.42, fromRight: true, size: 35, duration: 12, phase: 3.6, color: [255, 157, 214] }
	];

	const NOTES: NoteSpec[] = [
		{ topFrac: 0.1, sideFrac: 0.06, fromRight: false, size: 64, rotation: -12, duration: 8, phase: 0, colorA: PINK, colorB: PURPLE, iconColor: WHITE, kind: 'music', alpha: 1 },
		{ topFrac: 0.17, sideFrac: 0.08, fromRight: true, size: 64, rotation: 11, duration: 10.5, phase: 1.7, colorA: CYAN, colorB: PURPLE, iconColor: CYAN, kind: 'mic', alpha: 1 },
		{ topFrac: 0.5, sideFrac: 0.03, fromRight: false, size: 64, rotation: 9, duration: 12, phase: 3.1, colorA: YELLOW, colorB: PINK, iconColor: YELLOW, kind: 'sparkles', alpha: 1 },
		{ topFrac: 0.58, sideFrac: 0.04, fromRight: true, size: 54, rotation: -9, duration: 9.5, phase: 4.4, colorA: PINK, colorB: PURPLE, iconColor: WHITE, kind: 'music', alpha: 1 },
		{ topFrac: 0.78, sideFrac: 0.14, fromRight: false, size: 48, rotation: 16, duration: 11.5, phase: 2.3, colorA: WHITE, colorB: WHITE, iconColor: [255, 209, 102], kind: 'star', alpha: 1 },
		{ topFrac: 0.36, sideFrac: 0.21, fromRight: true, size: 45, rotation: -14, duration: 13, phase: 5.2, colorA: PURPLE, colorB: CYAN, iconColor: WHITE, kind: 'music', alpha: 0.75 }
	];

	function makeDots(): DotSpec[] {
		// Simple deterministic PRNG so the 26 twinkling dots stay consistent.
		let state = 11;
		const random = () => {
			state = (state + 0x6d2b79f5) | 0;
			let t = Math.imul(state ^ (state >>> 15), 1 | state);
			t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
			return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
		};
		const dots: DotSpec[] = [];
		for (let index = 0; index < 26; index += 1) {
			const fx = random();
			const fy = random();
			const radius = 0.8 + random() * 1.4;
			const shade = 0.6 + random() * 0.4;
			dots.push({ fx, fy, radius, shade });
		}
		return dots;
	}

	const DOTS = makeDots();

	function roundRectPath(
		ctx: CanvasRenderingContext2D,
		x: number,
		y: number,
		width: number,
		height: number,
		radius: number
	): void {
		const r = Math.min(radius, width / 2, height / 2);
		ctx.beginPath();
		ctx.moveTo(x + r, y);
		ctx.lineTo(x + width - r, y);
		ctx.arcTo(x + width, y, x + width, y + r, r);
		ctx.lineTo(x + width, y + height - r);
		ctx.arcTo(x + width, y + height, x + width - r, y + height, r);
		ctx.lineTo(x + r, y + height);
		ctx.arcTo(x, y + height, x, y + height - r, r);
		ctx.lineTo(x, y + r);
		ctx.arcTo(x, y, x + r, y, r);
		ctx.closePath();
	}

	function drawDiamond(ctx: CanvasRenderingContext2D, cx: number, cy: number, r: number): void {
		ctx.beginPath();
		ctx.moveTo(cx, cy - r);
		ctx.lineTo(cx + r * 0.32, cy - r * 0.32);
		ctx.lineTo(cx + r, cy);
		ctx.lineTo(cx + r * 0.32, cy + r * 0.32);
		ctx.lineTo(cx, cy + r);
		ctx.lineTo(cx - r * 0.32, cy + r * 0.32);
		ctx.lineTo(cx - r, cy);
		ctx.lineTo(cx - r * 0.32, cy - r * 0.32);
		ctx.closePath();
		ctx.fill();
	}

	function drawNoteIcon(
		ctx: CanvasRenderingContext2D,
		note: NoteSpec,
		iconCx: number,
		iconCy: number,
		tile: number,
		dp: number
	): void {
		const i = tile * 0.22;
		const iconColor = rgba(note.iconColor, note.alpha);
		ctx.fillStyle = iconColor;
		ctx.strokeStyle = iconColor;
		ctx.lineCap = 'round';
		ctx.lineJoin = 'round';

		if (note.kind === 'music') {
			ctx.beginPath();
			ctx.arc(iconCx - i * 0.4, iconCy + i * 0.65, i * 0.34, 0, Math.PI * 2);
			ctx.fill();
			ctx.lineWidth = 2 * dp;
			ctx.beginPath();
			ctx.moveTo(iconCx - i * 0.08, iconCy + i * 0.6);
			ctx.lineTo(iconCx - i * 0.08, iconCy - i * 0.85);
			ctx.lineTo(iconCx + i * 0.75, iconCy - i * 0.55);
			ctx.lineTo(iconCx + i * 0.75, iconCy + i * 0.45);
			ctx.stroke();
		} else if (note.kind === 'mic') {
			ctx.lineWidth = 2.2 * dp;
			roundRectPath(
				ctx,
				iconCx - i * 0.42,
				iconCy - i * 0.95,
				i * 0.84,
				i * 1.25,
				i * 0.42
			);
			ctx.stroke();
			ctx.beginPath();
			ctx.ellipse(iconCx, iconCy + i * 0.145, i * 0.7, i * 0.525, 0, 0, Math.PI);
			ctx.stroke();
			ctx.beginPath();
			ctx.moveTo(iconCx, iconCy + i * 0.68);
			ctx.lineTo(iconCx, iconCy + i * 1.02);
			ctx.stroke();
		} else if (note.kind === 'sparkles') {
			drawDiamond(ctx, iconCx - i * 0.15, iconCy - i * 0.2, i * 0.78);
			drawDiamond(ctx, iconCx + i * 0.62, iconCy - i * 0.62, i * 0.34);
		} else {
			const cx = iconCx;
			const cy = iconCy + i * 0.06;
			ctx.beginPath();
			for (let point = 0; point < 10; point += 1) {
				const r = point % 2 === 0 ? i * 0.95 : i * 0.42;
				const angle = -Math.PI / 2 + (point * Math.PI) / 5;
				const px = cx + Math.cos(angle) * r;
				const py = cy + Math.sin(angle) * r;
				if (point === 0) ctx.moveTo(px, py);
				else ctx.lineTo(px, py);
			}
			ctx.closePath();
			ctx.fill();
		}
	}

	function drawAmbient(ctx: CanvasRenderingContext2D, w: number, h: number, t: number): void {
		const minDim = Math.max(w, h);
		// Match Android TV dp scaling (emulator reference viewport ≈ 914×411 dp).
		const dp = Math.min(w / 914, h / 411);

		// Base vertical gradient.
		const background = ctx.createLinearGradient(0, 0, 0, h);
		background.addColorStop(0, '#070312');
		background.addColorStop(0.5, '#14081f');
		background.addColorStop(1, '#070312');
		ctx.fillStyle = background;
		ctx.fillRect(0, 0, w, h);

		// Twinkling background dots.
		const twinkle = 0.22 + 0.33 * ((Math.sin((t / 7) * Math.PI * 2) + 1) / 2);
		for (const dot of DOTS) {
			ctx.fillStyle = rgba(WHITE, 0.42 * twinkle * dot.shade);
			ctx.beginPath();
			ctx.arc(dot.fx * w, dot.fy * h, dot.radius * dp, 0, Math.PI * 2);
			ctx.fill();
		}

		// Drifting aurora blobs.
		for (const aurora of AURORAS) {
			const angleT = (t * Math.PI * 2) / aurora.duration + aurora.phase;
			const wave = Math.sin(angleT);
			const alt = 0.5 - 0.5 * Math.cos(angleT);
			const cx = aurora.baseX * w + aurora.dx * w * wave;
			const cy = aurora.baseY * h + aurora.dy * h * wave;
			const r = minDim * aurora.radius * (1 + 0.09 * alt);
			ctx.save();
			ctx.translate(cx, cy);
			ctx.rotate(((aurora.rotateDeg * alt * 0.35) * Math.PI) / 180);
			ctx.translate(-cx, -cy);
			const grad = ctx.createRadialGradient(
				cx - r * 0.18,
				cy - r * 0.18,
				0,
				cx - r * 0.18,
				cy - r * 0.18,
				r
			);
			grad.addColorStop(0, rgba(aurora.centerColor, 0.66));
			grad.addColorStop(0.5, rgba(aurora.edgeColor, 0.16));
			grad.addColorStop(1, rgba(TRANSPARENT, 0));
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(cx, cy, r, 0, Math.PI * 2);
			ctx.fill();
			ctx.restore();
		}

		// Sweeping light beams.
		for (const beam of BEAMS) {
			const angleT = (t * Math.PI * 2) / beam.duration + beam.phase;
			const wave = Math.sin(angleT);
			const angle = beam.baseAngle + beam.sweep * wave;
			const shift = w * 0.035 * Math.sin(angleT + 0.8);
			const x = beam.xFrac * w + shift;
			ctx.save();
			ctx.translate(x, 0);
			ctx.rotate((angle * Math.PI) / 180);
			const grad = ctx.createLinearGradient(0, -h * 0.12, 0, h * 1.35);
			grad.addColorStop(0, rgba(TRANSPARENT, 0));
			grad.addColorStop(0.35, rgba(beam.colorA, 0.12));
			grad.addColorStop(0.62, rgba(beam.colorB, 0.1));
			grad.addColorStop(1, rgba(TRANSPARENT, 0));
			ctx.fillStyle = grad;
			ctx.fillRect(-w * 0.055, -h * 0.3, w * 0.11, h * 1.7);
			ctx.restore();
		}

		// Floating orbs.
		for (const orb of ORBS) {
			const angleT = (t * Math.PI * 2) / orb.duration + orb.phase;
			const wave = Math.sin(angleT);
			const alt = 0.5 - 0.5 * Math.cos(angleT);
			const radius = orb.size * dp * 0.5 * (1 + 0.14 * alt);
			const baseX = orb.fromRight ? w * (1 - orb.leftFrac) : w * orb.leftFrac;
			const cx = baseX + 20 * dp * alt;
			const cy = orb.topFrac * h - 32 * dp * alt + 8 * dp * wave;
			const glowRadius = radius * 1.35;
			const grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, glowRadius);
			grad.addColorStop(0, rgba(orb.color, 0.58));
			grad.addColorStop(0.5, rgba(orb.color, 0.08));
			grad.addColorStop(1, rgba(TRANSPARENT, 0));
			ctx.fillStyle = grad;
			ctx.beginPath();
			ctx.arc(cx, cy, glowRadius, 0, Math.PI * 2);
			ctx.fill();
		}

		// Floating note tiles.
		for (const note of NOTES) {
			const angleT = (t * Math.PI * 2) / note.duration + note.phase;
			const alt = 0.5 - 0.5 * Math.cos(angleT);
			const tile = note.size * dp;
			const baseLeft = note.fromRight ? w * (1 - note.sideFrac) - tile : w * note.sideFrac;
			const baseTop = note.topFrac * h;
			const rotation = note.rotation * (1 - 2 * alt);
			const driftX = 8 * dp * alt;
			const driftY = -22 * dp * alt;
			const centerX = baseLeft + tile / 2;
			const centerY = baseTop + tile / 2;
			ctx.save();
			ctx.translate(driftX, driftY);
			ctx.translate(centerX, centerY);
			ctx.rotate((rotation * Math.PI) / 180);
			ctx.translate(-centerX, -centerY);

			const grad = ctx.createLinearGradient(baseLeft, baseTop, baseLeft + tile, baseTop + tile);
			grad.addColorStop(0, rgba(note.colorA, 0.22 * note.alpha));
			grad.addColorStop(1, rgba(note.colorB, 0.1 * note.alpha));
			roundRectPath(ctx, baseLeft, baseTop, tile, tile, tile * 0.28);
			ctx.fillStyle = grad;
			ctx.fill();
			ctx.strokeStyle = rgba(WHITE, 0.14 * note.alpha);
			ctx.lineWidth = dp;
			ctx.stroke();

			drawNoteIcon(ctx, note, centerX, centerY, tile, dp);
			ctx.restore();
		}

		// Equalizer bars at bottom corners.
		const barWidth = 6.7 * dp;
		const leftStart = 22 * dp;
		const spacing = 11.5 * dp;
		for (let index = 0; index <= 6; index += 1) {
			const leftFrac = (34 + ((index * 37) % 56)) / 100;
			const leftDuration = 0.9 + (index % 3) * 0.32;
			const leftWave =
				0.5 - 0.5 * Math.cos((t * Math.PI * 2) / leftDuration + index * 0.17);
			const leftHeight = h * leftFrac * (0.35 + 0.65 * leftWave);
			const leftGradient = ctx.createLinearGradient(0, h - leftHeight, 0, h);
			leftGradient.addColorStop(0, rgba(PINK, 0.04));
			leftGradient.addColorStop(1, rgba(CYAN, 0.32));
			ctx.globalAlpha = 0.65;
			roundRectPath(ctx, leftStart + index * spacing, h - leftHeight, barWidth, leftHeight, barWidth);
			ctx.fillStyle = leftGradient;
			ctx.fill();
			ctx.globalAlpha = 1;

			const rightFrac = (38 + ((index * 29) % 52)) / 100;
			const rightDuration = 1.05 + (index % 2) * 0.3;
			const rightWave =
				0.5 - 0.5 * Math.cos((t * Math.PI * 2) / rightDuration + index * 0.21);
			const rightHeight = h * rightFrac * (0.35 + 0.65 * rightWave);
			const rightGradient = ctx.createLinearGradient(0, h - rightHeight, 0, h);
			rightGradient.addColorStop(0, rgba(PINK, 0.04));
			rightGradient.addColorStop(1, rgba(CYAN, 0.32));
			ctx.globalAlpha = 0.65;
			roundRectPath(
				ctx,
				w - leftStart - index * spacing - barWidth,
				h - rightHeight,
				barWidth,
				rightHeight,
				barWidth
			);
			ctx.fillStyle = rightGradient;
			ctx.fill();
			ctx.globalAlpha = 1;
		}

		// Vignette.
		const vignette = ctx.createRadialGradient(
			w * 0.5,
			h * 0.45,
			0,
			w * 0.5,
			h * 0.45,
			Math.max(w, h) * 0.72
		);
		vignette.addColorStop(0, rgba(TRANSPARENT, 0));
		vignette.addColorStop(0.48, rgba(TRANSPARENT, 0));
		vignette.addColorStop(1, rgba(VIGNETTE, 0.55));
		ctx.fillStyle = vignette;
		ctx.fillRect(0, 0, w, h);
		const edgeShade = ctx.createLinearGradient(0, 0, 0, h);
		edgeShade.addColorStop(0, rgba(VIGNETTE, 0.18));
		edgeShade.addColorStop(0.22, rgba(TRANSPARENT, 0));
		edgeShade.addColorStop(0.78, rgba(TRANSPARENT, 0));
		edgeShade.addColorStop(1, rgba(VIGNETTE, 0.36));
		ctx.fillStyle = edgeShade;
		ctx.fillRect(0, 0, w, h);
	}

	let canvas: HTMLCanvasElement | null = null;
	let stage: HTMLDivElement | null = null;

	onMount(() => {
		if (!canvas || !stage) return;
		let ctx: CanvasRenderingContext2D | null = null;
		let raf = 0;
		let elapsed = 0;
		let lastFrame = 0;
		let width = 0;
		let height = 0;
		let dpr = 1;
		let paused = false;

		const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
		let reducedMotion = motionQuery.matches;

		const resize = () => {
			if (!canvas) return;
			width = window.innerWidth;
			height = window.innerHeight;
			dpr = Math.min(window.devicePixelRatio || 1, 2);
			canvas.width = Math.max(1, Math.round(width * dpr));
			canvas.height = Math.max(1, Math.round(height * dpr));
			ctx = canvas.getContext('2d');
			draw(elapsed);
		};

		const draw = (time: number) => {
			if (!ctx) return;
			ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
			drawAmbient(ctx, width, height, reducedMotion ? 0 : time);
		};

		const frame = (now: number) => {
			if (lastFrame) elapsed += (now - lastFrame) / 1000;
			lastFrame = now;
			draw(elapsed);
			raf = window.requestAnimationFrame(frame);
		};

		const start = () => {
			if (reducedMotion || paused || raf || document.hidden) return;
			lastFrame = 0;
			raf = window.requestAnimationFrame(frame);
		};

		const stop = () => {
			if (!raf) return;
			window.cancelAnimationFrame(raf);
			raf = 0;
			lastFrame = 0;
		};

		const setPaused = (nextPaused: boolean) => {
			if (paused === nextPaused) return;
			paused = nextPaused;
			if (stage) stage.hidden = paused;
			if (paused) stop();
			else start();
		};

		const onVisibilityChange = () => {
			if (document.hidden) stop();
			else start();
		};

		const onMotionChange = () => {
			reducedMotion = motionQuery.matches;
			if (reducedMotion) {
				stop();
				draw(0);
			} else {
				start();
			}
		};

		resize();
		const unsubscribePause = onAmbientPaused(setPaused);
		window.addEventListener('resize', resize);
		document.addEventListener('visibilitychange', onVisibilityChange);
		if (typeof motionQuery.addEventListener === 'function') {
			motionQuery.addEventListener('change', onMotionChange);
		} else if (typeof motionQuery.addListener === 'function') {
			motionQuery.addListener(onMotionChange);
		}
		start();

		return () => {
			unsubscribePause();
			stop();
			window.removeEventListener('resize', resize);
			document.removeEventListener('visibilitychange', onVisibilityChange);
			if (typeof motionQuery.removeEventListener === 'function') {
				motionQuery.removeEventListener('change', onMotionChange);
			} else if (typeof motionQuery.removeListener === 'function') {
				motionQuery.removeListener(onMotionChange);
			}
		};
	});
</script>

<div class="ambient-stage" aria-hidden="true" bind:this={stage}>
	<canvas bind:this={canvas}></canvas>
</div>

<style>
	.ambient-stage {
		position: fixed;
		inset: 0;
		z-index: 0;
		overflow: hidden;
		pointer-events: none;
	}

	.ambient-stage canvas {
		display: block;
		width: 100%;
		height: 100%;
	}
</style>
