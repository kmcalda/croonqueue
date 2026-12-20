<script lang="ts">
	import { dev } from '$app/env';
	import { onMount } from 'svelte';
	import '../app.css';
	import AmbientBackground from '#lib/components/AmbientBackground.svelte';

	let { children } = $props();

	onMount(() => {
		(window as unknown as { __croonqueueBooted?: boolean }).__croonqueueBooted = true;
		document.getElementById('legacy-fallback')?.remove();

		if (!dev && 'serviceWorker' in navigator) {
			const path = window.location.pathname;
			const skipServiceWorker =
				path === '/tv' || path.startsWith('/tv/') || path === '/tv-check.html';
			if (!skipServiceWorker) {
				void navigator.serviceWorker.register('/service-worker.js').catch(() => {});
			}
		}
	});
</script>

<AmbientBackground />
{@render children()}
