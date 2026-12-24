<script lang="ts">
	interface Props {
		name: string;
		size?: number;
		strokeWidth?: number;
		filled?: boolean;
		class?: string;
	}

	let { name, size = 20, strokeWidth = 2, filled = false, class: className = '' }: Props =
		$props();
</script>

<svg
	class="icon {className}"
	width={size}
	height={size}
	viewBox="0 0 24 24"
	fill={filled ? 'currentColor' : 'none'}
	stroke="currentColor"
	stroke-width={strokeWidth}
	stroke-linecap="round"
	stroke-linejoin="round"
	aria-hidden="true"
>
	{#if name === 'home'}
		<path d="M3 10.5 12 3l9 7.5" />
		<path d="M5 9.5V21h14V9.5" />
		<path d="M9 21v-6h6v6" />
	{:else if name === 'search'}
		<circle cx="11" cy="11" r="7" />
		<path d="m20 20-3.5-3.5" />
	{:else if name === 'alert'}
		<path d="M12 3 2.5 20h19L12 3z" />
		<path d="M12 9v5" />
		<path d="M12 17.2v.05" />
	{:else if name === 'fullscreen'}
		<path d="M8 3H5a2 2 0 0 0-2 2v3" />
		<path d="M16 3h3a2 2 0 0 1 2 2v3" />
		<path d="M21 16v3a2 2 0 0 1-2 2h-3" />
		<path d="M3 16v3a2 2 0 0 0 2 2h3" />
	{:else if name === 'fullscreen-exit'}
		<path d="M8 3v3a2 2 0 0 1-2 2H3" />
		<path d="M21 8h-3a2 2 0 0 1-2-2V3" />
		<path d="M3 16h3a2 2 0 0 1 2 2v3" />
		<path d="M16 21v-3a2 2 0 0 1 2-2h3" />
	{:else if name === 'star'}
		<path d="m12 2.8 2.8 5.7 6.3.9-4.6 4.4 1.1 6.3L12 17.1l-5.6 3 1.1-6.3L2.9 9.4l6.3-.9z" />
	{:else if name === 'play'}
		<path d="M7 4.5v15l12-7.5z" />
	{:else if name === 'pause'}
		<rect x="6" y="4" width="4" height="16" rx="1" />
		<rect x="14" y="4" width="4" height="16" rx="1" />
	{:else if name === 'skip'}
		<path d="M5 4.5v15l10-7.5z" />
		<path d="M19 4v16" />
	{:else if name === 'stop'}
		<rect x="5" y="5" width="14" height="14" rx="2" />
	{:else if name === 'next'}
		<path d="M4 5.5v13l8-6.5z" />
		<path d="M13 5.5v13l8-6.5z" />
	{:else if name === 'shuffle'}
		<path d="M3 7h3.5c4.5 0 6.5 10 11 10H21" />
		<path d="m18 14 3 3-3 3" />
		<path d="M3 17h3.5c1.8 0 3.2-1.6 4.5-4" />
		<path d="M14 7h1c2.4 0 3.8 1.5 5 4" />
		<path d="m18 4 3 3-3 3" />
	{:else if name === 'swap'}
		<path d="M4 8h14" />
		<path d="m15 5 3 3-3 3" />
		<path d="M20 16H6" />
		<path d="m9 13-3 3 3 3" />
	{:else if name === 'trash'}
		<path d="M4 7h16" />
		<path d="M9 7V4h6v3" />
		<path d="M6 7l1 13h10l1-13" />
		<path d="M10 11v5M14 11v5" />
	{:else if name === 'users'}
		<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
		<circle cx="9" cy="7" r="4" />
		<path d="M22 21v-2a4 4 0 0 0-3-3.9" />
		<path d="M16 3.1a4 4 0 0 1 0 7.8" />
	{:else if name === 'qr'}
		<rect x="3" y="3" width="7" height="7" rx="1" />
		<rect x="14" y="3" width="7" height="7" rx="1" />
		<rect x="3" y="14" width="7" height="7" rx="1" />
		<path d="M14 14h3v3h-3zM20 14v3h-1M14 20h3M20 20h1" />
	{:else if name === 'lock'}
		<rect x="4" y="11" width="16" height="10" rx="2" />
		<path d="M8 11V7a4 4 0 0 1 8 0v4" />
	{:else if name === 'unlock'}
		<rect x="4" y="11" width="16" height="10" rx="2" />
		<path d="M8 11V7a4 4 0 0 1 7.5-2" />
	{:else if name === 'copy'}
		<rect x="9" y="9" width="11" height="11" rx="2" />
		<path d="M5 15V6a2 2 0 0 1 2-2h9" />
	{:else if name === 'check'}
		<path d="m5 12 4 4L19 6" />
	{:else if name === 'mic'}
		<rect x="9" y="2" width="6" height="12" rx="3" />
		<path d="M5 10v1a7 7 0 0 0 14 0v-1" />
		<path d="M12 18v4M8 22h8" />
	{:else if name === 'music'}
		<path d="M9 18V5l12-2v13" />
		<circle cx="6" cy="18" r="3" />
		<circle cx="18" cy="16" r="3" />
	{:else if name === 'queue'}
		<path d="M4 6h9M4 12h7M4 18h6" />
		<path d="M17 17V5l4-1v12" />
		<circle cx="14.5" cy="17" r="2.5" />
	{:else if name === 'sparkles'}
		<path d="m12 3 1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" />
		<path d="m19 15 .7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7z" />
	{:else if name === 'x'}
		<path d="m6 6 12 12M18 6 6 18" />
	{:else if name === 'arrow-left'}
		<path d="M19 12H5M11 6l-6 6 6 6" />
	{:else if name === 'chevron-right'}
		<path d="m9 6 6 6-6 6" />
	{:else if name === 'logout'}
		<path d="M10 17l5-5-5-5" />
		<path d="M15 12H3" />
		<path d="M21 19V5a2 2 0 0 0-2-2h-6" />
	{:else if name === 'tv'}
		<rect x="3" y="5" width="18" height="13" rx="2" />
		<path d="M8 21h8M12 18v3" />
	{:else if name === 'heart'}
		<path
			d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1.1L12 21l7.8-7.5 1.1-1.1a5.5 5.5 0 0 0-.1-7.8z"
		/>
	{:else if name === 'timer'}
		<circle cx="12" cy="13" r="8" />
		<path d="M12 9v4l2.5 2M9 2h6M12 2v3" />
	{:else if name === 'history'}
		<path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
		<path d="M3 3v5h5M12 7v5l3 2" />
	{:else if name === 'shield'}
		<path d="M12 3 4 6v6c0 5 3.5 8.5 8 9 4.5-.5 8-4 8-9V6z" />
		<path d="m9 12 2 2 4-4" />
	{:else if name === 'hash'}
		<path d="M4 9h16M4 15h16M10 3 8 21M16 3l-2 18" />
	{:else if name === 'volume'}
		<path d="M11 5 6 9H3v6h3l5 4z" />
		<path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />
	{:else if name === 'volume-off'}
		<path d="M11 5 6 9H3v6h3l5 4z" />
		<path d="m16 9 5 5M21 9l-5 5" />
	{:else if name === 'settings'}
		<circle cx="12" cy="12" r="3" />
		<path
			d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7l2.8-2.8.1.1a1.7 1.7 0 0 0 1.9.3A1.7 1.7 0 0 0 10 3V2.8h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1z"
		/>
	{:else if name === 'share'}
		<circle cx="18" cy="5" r="3" />
		<circle cx="6" cy="12" r="3" />
		<circle cx="18" cy="19" r="3" />
		<path d="m8.6 10.7 6.8-4.4M8.6 13.3l6.8 4.4" />
	{:else if name === 'download'}
		<path d="M12 3v12" />
		<path d="m7 10 5 5 5-5" />
		<path d="M4 20h16" />
	{:else}
		<circle cx="12" cy="12" r="9" />
	{/if}
</svg>
