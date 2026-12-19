<script lang="ts">
	import { onMount } from 'svelte';
	import '../app.css';
	import AmbientBackground from '#lib/components/AmbientBackground.svelte';

	let { children } = $props();

	onMount(() => {
		(window as unknown as { __croonqueueBooted?: boolean }).__croonqueueBooted = true;
		document.getElementById('legacy-fallback')?.remove();
	});
</script>

<AmbientBackground />
{@render children()}
