<script lang="ts">
	import '../app.css';
	import AmbientBackground from '#lib/components/AmbientBackground.svelte';

	let { children } = $props();
</script>

<AmbientBackground />
{@render children()}
