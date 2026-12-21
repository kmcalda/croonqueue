<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import Icon from '#lib/components/Icon.svelte';
	import Marquee from '#lib/components/Marquee.svelte';
	import QuotaMeter from '#lib/components/QuotaMeter.svelte';
	import { formatDuration } from '#lib/format';
	import type { SearchMode, SearchPageResponse, SearchResult } from '#lib/types';

	interface QuotaInfo {
		used: number;
		limit: number;
		firstComeFirstServed: boolean;
	}

	interface Props {
		search: (
			query: string,
			cursor: string | null,
			mode: SearchMode
		) => Promise<SearchPageResponse>;
		add: (videoId: string) => Promise<void>;
		placeholder?: string;
		favorites?: string[];
		onToggleFavorite?: (result: SearchResult, mode: SearchMode) => void;
		showGenres?: boolean;
		persistKey?: string;
		quota?: QuotaInfo;
		inQueue?: string[];
		queuedByOthers?: Record<string, string>;
		playingByOthers?: Record<string, string>;
		nowPlayingOwnedId?: string | null;
		suggest?: (query: string) => Promise<string[]>;
		onAddError?: (message: string) => void;
	}

	let {
		search,
		add,
		placeholder,
		favorites = [],
		onToggleFavorite,
		showGenres = true,
		persistKey,
		quota,
		inQueue,
		queuedByOthers = {},
		playingByOthers = {},
		nowPlayingOwnedId = null,
		suggest,
		onAddError
	}: Props = $props();

	const GENRES = [
		{ label: 'Trending', term: 'trending songs' },
		{ label: 'OPM', term: 'OPM' },
		{ label: 'Love Songs', term: 'love songs' },
		{ label: 'Pop', term: 'pop' },
		{ label: 'Rock', term: 'rock' },
		{ label: 'Dance', term: 'dance' },
		{ label: '80s', term: '80s' },
		{ label: '90s', term: '90s' },
		{ label: 'Duets', term: 'duet' },
		{ label: 'Christmas', term: 'christmas' }
	];
	const MODES: Array<{
		id: SearchMode;
		label: string;
		noun: string;
		placeholder: string;
	}> = [
		{
			id: 'karaoke',
			label: 'Karaoke',
			noun: 'karaoke songs',
			placeholder: 'Search karaoke songs...'
		},
		{
			id: 'lyrics',
			label: 'Lyrics',
			noun: 'lyric videos',
			placeholder: 'Search lyrics...'
		},
		{
			id: 'music_video',
			label: 'Official MV',
			noun: 'official music videos',
			placeholder: 'Search official music videos...'
		}
	];
	const RECENT_KEY = 'croonqueue.recentSearches';
	const storageKey = $derived(persistKey ? `croonqueue.search.${persistKey}` : null);
	let selectedMode = $state<SearchMode>('karaoke');
	const selectedModeMeta = $derived(
		MODES.find((mode) => mode.id === selectedMode) ?? MODES[0]
	);
	const effectivePlaceholder = $derived(placeholder || selectedModeMeta.placeholder);

	let query = $state('');
	let lastQuery = $state('');
	let searchSeq = 0;
	let results = $state<SearchResult[]>([]);
	let nextCursor = $state<string | null>(null);
	let loading = $state(false);
	let loadingMore = $state(false);
	let addingId = $state<string | null>(null);
	let addedIds = $state<string[]>([]);
	let error = $state('');
	let hasSearched = $state(false);
	let selectedGenre = $state('');
	let recentSearches = $state<string[]>([]);
	let sentinel: HTMLDivElement | null = $state(null);
	let hydrated = $state(false);
	let suggestions = $state<string[]>([]);
	let showSuggestions = $state(false);
	let activeSuggestion = $state(-1);
	let suggestSeq = 0;
	let suggestTimer: ReturnType<typeof setTimeout> | null = null;
	const listboxId = $props.id();

	const selectedGenreTerm = $derived(
		GENRES.find((genre) => genre.label === selectedGenre)?.term ?? ''
	);

	onMount(() => {
		try {
			const raw = localStorage.getItem(RECENT_KEY);
			if (raw) {
				const parsed: unknown = JSON.parse(raw);
				if (Array.isArray(parsed)) {
					const genreLabels = new Set(GENRES.map((genre) => genre.label.toLowerCase()));
					recentSearches = parsed
						.filter((item): item is string => typeof item === 'string')
						.filter((item) => !genreLabels.has(item.trim().toLowerCase()))
						.slice(0, 6);
					localStorage.setItem(RECENT_KEY, JSON.stringify(recentSearches));
				}
			}
		} catch {
			recentSearches = [];
		}
		if (storageKey) {
			try {
				const raw = sessionStorage.getItem(storageKey);
				if (raw) {
					const saved = JSON.parse(raw) as Record<string, unknown>;
					if (typeof saved.query === 'string') query = saved.query;
					if (typeof saved.lastQuery === 'string') lastQuery = saved.lastQuery;
					if (Array.isArray(saved.results)) results = saved.results as SearchResult[];
					if (typeof saved.nextCursor === 'string' || saved.nextCursor === null) {
						nextCursor = saved.nextCursor as string | null;
					}
					if (typeof saved.hasSearched === 'boolean') hasSearched = saved.hasSearched;
					if (typeof saved.selectedGenre === 'string' && GENRES.some((g) => g.label === saved.selectedGenre)) {
						selectedGenre = saved.selectedGenre;
					}
					if (
						typeof saved.mode === 'string' &&
						MODES.some((mode) => mode.id === saved.mode)
					) {
						selectedMode = saved.mode as SearchMode;
					}
				}
			} catch {
				// Ignore malformed session state.
			}
		}
		hydrated = true;
	});

	$effect(() => {
		if (!hydrated || !storageKey) return;
		try {
			sessionStorage.setItem(
				storageKey,
				JSON.stringify({
					query,
					lastQuery,
					results,
					nextCursor,
					hasSearched,
					selectedGenre,
					mode: selectedMode
				})
			);
		} catch {
			// Storage may be unavailable; search still works for this mount.
		}
	});

	onDestroy(() => {
		if (suggestTimer) clearTimeout(suggestTimer);
	});

	$effect(() => {
		const node = sentinel;
		if (!node) return;
		const observer = new IntersectionObserver(
			(entries) => {
				if (
					entries.some((entry) => entry.isIntersecting) &&
					nextCursor &&
					!loadingMore &&
					!loading
				) {
					void loadMore();
				}
			},
			{ rootMargin: '260px' }
		);
		observer.observe(node);
		return () => observer.disconnect();
	});

	function rememberSearch(term: string) {
		const cleaned = term.trim();
		if (cleaned.length < 2) return;
		recentSearches = [
			cleaned,
			...recentSearches.filter((item) => item.toLowerCase() !== cleaned.toLowerCase())
		].slice(0, 6);
		try {
			localStorage.setItem(RECENT_KEY, JSON.stringify(recentSearches));
		} catch {
			// ignore storage failures
		}
	}

	async function performSearch(searchQuery: string, displayTerm: string, remember = true) {
		const seq = ++searchSeq;
		const mode = selectedMode;
		loading = true;
		loadingMore = false;
		error = '';
		hasSearched = true;
		lastQuery = searchQuery;
		showSuggestions = false;
		activeSuggestion = -1;
		try {
			const page = await search(searchQuery, null, mode);
			if (seq !== searchSeq) return;
			results = page.results;
			nextCursor = page.next_cursor;
			addedIds = [];
			if (remember) rememberSearch(displayTerm || searchQuery);
		} catch (err) {
			if (seq !== searchSeq) return;
			error = err instanceof Error ? err.message : 'Search failed';
			results = [];
			nextCursor = null;
		} finally {
			if (seq === searchSeq) loading = false;
		}
	}

	async function runSearch(event?: SubmitEvent) {
		event?.preventDefault();
		showSuggestions = false;
		if (suggestTimer) clearTimeout(suggestTimer);
		const raw = query.trim();
		const combined = [raw, selectedGenreTerm].filter(Boolean).join(' ').trim();
		if (!raw && selectedGenreTerm) {
			await performSearch(selectedGenreTerm, selectedGenre, false);
			return;
		}
		if (combined.length < 2) {
			error = 'Type at least 2 characters';
			return;
		}
		await performSearch(combined, raw || selectedGenre);
	}

	function selectGenre(label: string) {
		const wasActive = selectedGenre === label;
		selectedGenre = wasActive ? '' : label;
		const term = wasActive ? '' : (GENRES.find((genre) => genre.label === label)?.term ?? '');
		const raw = query.trim();
		if (raw.length >= 2) {
			void performSearch([raw, term].filter(Boolean).join(' '), raw);
		} else if (term) {
			void performSearch(term, label, false);
		} else if (wasActive) {
			lastQuery = '';
			results = [];
			nextCursor = null;
			hasSearched = false;
			error = '';
		}
	}

	function useRecent(term: string) {
		query = term;
		selectedGenre = '';
		void performSearch(term, term);
	}

	function selectMode(mode: SearchMode) {
		if (mode === selectedMode) return;
		selectedMode = mode;
		error = '';
		searchSeq += 1;
		loading = false;
		loadingMore = false;
		addedIds = [];
		const raw = query.trim();
		const term =
			[raw, selectedGenreTerm].filter(Boolean).join(' ').trim() || lastQuery.trim();
		if (hasSearched && term.length >= 2) {
			void performSearch(term, raw || selectedGenre, raw.length >= 2);
		} else {
			results = [];
			nextCursor = null;
			hasSearched = false;
		}
	}

	function onSearchInput(event: Event) {
		const value = (event.currentTarget as HTMLInputElement).value;
		query = value;
		selectedGenre = '';
		showSuggestions = true;
		if (suggestTimer) clearTimeout(suggestTimer);
		const cleaned = value.trim();
		if (!suggest || cleaned.length < 2) {
			suggestions = [];
			activeSuggestion = -1;
			return;
		}
		suggestTimer = setTimeout(async () => {
			const seq = ++suggestSeq;
			try {
				const list = await suggest(cleaned);
				if (seq !== suggestSeq) return;
				suggestions = Array.isArray(list) ? list.slice(0, 10) : [];
				activeSuggestion = -1;
			} catch {
				if (seq === suggestSeq) {
					suggestions = [];
					activeSuggestion = -1;
				}
			}
		}, 220);
	}

	function chooseSuggestion(term: string) {
		query = term;
		showSuggestions = false;
		suggestions = [];
		activeSuggestion = -1;
		if (suggestTimer) clearTimeout(suggestTimer);
		const combined = [term, selectedGenreTerm].filter(Boolean).join(' ').trim();
		void performSearch(combined, term);
	}

	function onSearchKeydown(event: KeyboardEvent) {
		if (event.isComposing || event.keyCode === 229) return;
		if (!showSuggestions || suggestions.length === 0) return;
		if (event.key === 'ArrowDown') {
			event.preventDefault();
			activeSuggestion = (activeSuggestion + 1) % suggestions.length;
		} else if (event.key === 'ArrowUp') {
			event.preventDefault();
			activeSuggestion = (activeSuggestion - 1 + suggestions.length) % suggestions.length;
		} else if (event.key === 'Enter' && activeSuggestion >= 0) {
			event.preventDefault();
			chooseSuggestion(suggestions[activeSuggestion]);
		} else if (event.key === 'Escape') {
			event.preventDefault();
			showSuggestions = false;
		}
	}

	async function loadMore() {
		if (!nextCursor || loadingMore) return;
		const seq = searchSeq;
		const mode = selectedMode;
		loadingMore = true;
		error = '';
		try {
			const page = await search(lastQuery, nextCursor, mode);
			if (seq !== searchSeq) return;
			const existing = new Set(results.map((item) => item.video_id));
			results = [...results, ...page.results.filter((item) => !existing.has(item.video_id))];
			nextCursor = page.next_cursor;
		} catch (err) {
			if (seq !== searchSeq) return;
			error = err instanceof Error ? err.message : 'Could not load more results';
		} finally {
			if (seq === searchSeq) loadingMore = false;
		}
	}

	async function addResult(result: SearchResult) {
		if (addingId) return;
		addingId = result.video_id;
		error = '';
		try {
			await add(result.video_id);
			addedIds = [...addedIds, result.video_id];
		} catch (err) {
			const message = err instanceof Error ? err.message : 'Could not add song';
			if (onAddError) onAddError(message);
			else error = message;
		} finally {
			addingId = null;
		}
	}

	function isQueued(videoId: string): boolean {
		return inQueue !== undefined ? inQueue.includes(videoId) : addedIds.includes(videoId);
	}

	function isPlaying(videoId: string): boolean {
		return nowPlayingOwnedId === videoId;
	}

	function isFavorite(videoId: string): boolean {
		return favorites.includes(videoId);
	}
</script>

<div class="stack search-panel">
	<div class="search-sticky stack">
		<div class="mode-row" role="group" aria-label="Search type">
			{#each MODES as mode (mode.id)}
				<button
					type="button"
					class="genre-pill mode-pill"
					class:active={selectedMode === mode.id}
					aria-pressed={selectedMode === mode.id}
					onclick={() => selectMode(mode.id)}
				>
					{mode.label}
				</button>
			{/each}
		</div>
		<form class="search-box" onsubmit={runSearch}>
			<div class="search-input-wrap grow">
				<Icon name="search" size={17} class="search-input-icon" />
				<input
					class="input"
					type="search"
					role="combobox"
					value={query}
					oninput={onSearchInput}
					onkeydown={onSearchKeydown}
					onfocus={() => {
						if (suggestions.length > 0) showSuggestions = true;
					}}
					onblur={() => (showSuggestions = false)}
					placeholder={effectivePlaceholder}
					autocomplete="off"
					maxlength="80"
					spellcheck="false"
					enterkeyhint="search"
					aria-label={`Search ${selectedModeMeta.noun}`}
					aria-autocomplete="list"
					aria-expanded={showSuggestions && suggestions.length > 0}
					aria-controls={listboxId}
					aria-activedescendant={activeSuggestion >= 0 ? `${listboxId}-${activeSuggestion}` : undefined}
				/>
				{#if showSuggestions && suggestions.length > 0}
					<div
						id={listboxId}
						class="suggestions-menu"
						role="listbox"
						aria-label="Search suggestions"
					>
						{#each suggestions as suggestion, index (suggestion)}
							<button
								type="button"
								id={`${listboxId}-${index}`}
								class="suggestion-item"
								class:active={index === activeSuggestion}
								role="option"
								aria-selected={index === activeSuggestion}
								onmousedown={(event) => event.preventDefault()}
								onclick={() => chooseSuggestion(suggestion)}
							>
								<Icon name="search" size={14} />
								<span>{suggestion}</span>
							</button>
						{/each}
					</div>
				{/if}
			</div>
			<button class="btn btn-primary" type="submit" disabled={loading}>
				{#if loading}<span class="spinner"></span>{:else}Search{/if}
			</button>
		</form>

		{#if quota}
			<div class="search-quota tiny muted">
				<QuotaMeter
					used={quota.used}
					limit={quota.limit}
					firstComeFirstServed={quota.firstComeFirstServed}
					compact
				/>
			</div>
		{/if}

		{#if showGenres && !query.trim()}
			<div class="genre-row" role="group" aria-label="Karaoke genres">
				{#each GENRES as genre (genre.label)}
					<button
						type="button"
						class="genre-pill"
						class:active={selectedGenre === genre.label}
						onclick={() => selectGenre(genre.label)}
					>
						{genre.label}
					</button>
				{/each}
			</div>
		{/if}

		{#if recentSearches.length > 0 && !query.trim()}
			<div class="recent-row">
				<span class="tiny muted recent-label">Recent</span>
				{#each recentSearches as term (term)}
					<button type="button" class="recent-chip" onclick={() => useRecent(term)}>
						{term}
					</button>
				{/each}
			</div>
		{/if}
	</div>

	{#if error}
		<div class="error-box" role="alert">{error}</div>
	{/if}

	{#if loading}
		<div class="results-skeleton" aria-label={`Searching ${selectedModeMeta.noun}`}>
			{#each [0, 1, 2, 3] as item (item)}
				<div class="card skeleton-card">
					<div class="skeleton skeleton-thumb"></div>
					<div class="grow stack" style="gap: 0.45rem">
						<div class="skeleton skeleton-line" style="width: 88%"></div>
						<div class="skeleton skeleton-line" style="width: 58%"></div>
						<div class="skeleton skeleton-line" style="width: 36%"></div>
					</div>
				</div>
			{/each}
		</div>
	{:else if hasSearched && results.length === 0 && !error}
		<div class="card empty">
			<div class="empty-icon"><Icon name="search" size={24} /></div>
			No {selectedModeMeta.noun} found. Try another title or artist.
		</div>
	{:else if results.length > 0}
		<div class="results-head">
			<span class="card-title">Results</span>
			<span class="muted tiny">{results.length} {selectedModeMeta.noun}</span>
		</div>
		<div class="card results-card">
			<div>
				{#each results as result (result.video_id)}
					<div class="result-item">
						<img
							class="thumbnail"
							src={result.thumbnail_url}
							alt=""
							loading="lazy"
							onerror={(event) => {
								(event.currentTarget as HTMLImageElement).style.visibility = 'hidden';
							}}
						/>
						<div class="grow">
							<div class="title"><Marquee text={result.title} speed={32} /></div>
							<div class="meta">
								{result.channel}
								{#if result.duration_seconds > 0}
									· {formatDuration(result.duration_seconds)}
								{/if}
							</div>
							{#if playingByOthers[result.video_id] && !isPlaying(result.video_id) && !isQueued(result.video_id)}
								<div class="queued-hint">Playing now for {playingByOthers[result.video_id]}</div>
							{:else if queuedByOthers[result.video_id] && !isPlaying(result.video_id) && !isQueued(result.video_id)}
								<div class="queued-hint">Also queued by {queuedByOthers[result.video_id]}</div>
							{/if}
						</div>
						<div class="result-actions search-actions">
							{#if onToggleFavorite}
								<button
									type="button"
									class="star-btn search-star"
									class:active={isFavorite(result.video_id)}
									onclick={() => onToggleFavorite(result, selectedMode)}
									aria-label={isFavorite(result.video_id) ? 'Remove from favorites' : 'Save to favorites'}
									title={isFavorite(result.video_id) ? 'Saved' : 'Save to favorites'}
								>
									<Icon name="star" size={13} filled={isFavorite(result.video_id)} />
								</button>
							{/if}
							<button
								type="button"
								class="btn btn-small"
								class:btn-success={isPlaying(result.video_id) || isQueued(result.video_id)}
								onclick={() => addResult(result)}
								disabled={addingId !== null || isPlaying(result.video_id) || isQueued(result.video_id)}
							>
								{#if addingId === result.video_id}
									<span class="spinner"></span>
								{:else if isPlaying(result.video_id)}
									<span class="pulse-dot"></span> Playing
								{:else if isQueued(result.video_id)}
									<Icon name="check" size={14} /> Queued
								{:else}
									Add
								{/if}
							</button>
						</div>
					</div>
				{/each}
			</div>
			{#if nextCursor}
				<div class="results-sentinel" bind:this={sentinel}>
					{#if loadingMore}
						<span class="spinner"></span> Loading more {selectedModeMeta.noun}…
					{:else}
						Scroll for more
					{/if}
				</div>
			{:else if results.length >= 15}
				<div class="results-end">You've reached the end of the results.</div>
			{/if}
		</div>
	{/if}
</div>

<style>
	.search-panel {
		gap: 0.75rem;
	}

	.search-sticky {
		position: sticky;
		top: 0.55rem;
		z-index: 12;
		padding: 0.55rem;
		margin: -0.55rem;
		border-radius: var(--radius);
		background: rgba(12, 7, 24, 0.72);
		backdrop-filter: blur(16px);
		border: 1px solid transparent;
		transition: border-color 0.2s ease, background 0.2s ease;
	}

	.search-sticky:focus-within {
		border-color: rgba(49, 217, 245, 0.25);
		background: rgba(12, 7, 24, 0.86);
	}

	.mode-row {
		display: flex;
		gap: 0.35rem;
		overflow-x: auto;
		padding: 0.05rem 0.05rem 0;
		scrollbar-width: none;
	}

	.mode-row::-webkit-scrollbar {
		display: none;
	}

	.mode-pill {
		font-weight: 750;
	}

	.search-input-wrap {
		position: relative;
		display: flex;
		align-items: center;
	}

	.search-input-wrap :global(.search-input-icon) {
		position: absolute;
		left: 0.8rem;
		color: var(--muted);
		pointer-events: none;
	}

	.search-input-wrap .input {
		padding-left: 2.45rem;
	}

	.search-input-wrap .input::-webkit-search-cancel-button {
		filter: invert(0.8);
	}

	.search-quota {
		display: flex;
		align-items: center;
		gap: 0.35rem;
		padding: 0.05rem 0.15rem 0;
		line-height: 1.35;
	}

	.recent-label {
		padding-right: 0.15rem;
		white-space: nowrap;
	}

	.results-skeleton {
		display: flex;
		flex-direction: column;
		gap: 0.55rem;
	}

	.skeleton-card {
		display: flex;
		align-items: center;
		gap: 0.7rem;
		padding: 0.75rem;
	}

	.skeleton-thumb {
		width: 5.6rem;
		height: 3.15rem;
		border-radius: 0.7rem;
		flex: 0 0 auto;
	}

	.skeleton-line {
		height: 0.65rem;
		border-radius: 999px;
	}

	.results-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.15rem 0.2rem 0;
	}

	.results-card {
		padding-top: 0.35rem;
		padding-bottom: 0.75rem;
	}

	.search-actions {
		width: 5.6rem;
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		gap: 0.35rem;
		flex: 0 0 auto;
	}

	.search-actions .search-star {
		width: 1.6rem;
		height: 1.6rem;
		align-self: flex-end;
	}

	.search-actions .btn {
		width: 100%;
	}

	.search-actions .btn-success:disabled {
		opacity: 0.92;
	}

	.search-actions .star-btn {
		align-self: center;
	}

	.queued-hint {
		margin-top: 0.18rem;
		font-size: 0.68rem;
		font-weight: 650;
		color: var(--yellow);
	}

	.suggestions-menu {
		position: absolute;
		top: calc(100% + 0.35rem);
		left: 0;
		right: 0;
		z-index: 40;
		display: flex;
		flex-direction: column;
		padding: 0.3rem;
		max-height: 15rem;
		overflow-y: auto;
		border-radius: 1rem;
		border: 1px solid rgba(255, 255, 255, 0.16);
		background: rgba(14, 8, 27, 0.98);
		box-shadow: 0 18px 44px rgba(0, 0, 0, 0.45);
	}

	.suggestion-item {
		display: flex;
		align-items: center;
		gap: 0.55rem;
		width: 100%;
		border: none;
		background: transparent;
		color: var(--muted);
		text-align: left;
		padding: 0.55rem 0.65rem;
		border-radius: 0.7rem;
		font-size: 0.82rem;
	}

	.suggestion-item:hover,
	.suggestion-item.active {
		background: rgba(255, 79, 163, 0.14);
		color: var(--text);
	}

	.suggestion-item :global(.icon) {
		color: var(--cyan);
	}

	.results-sentinel {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.45rem;
		min-height: 2.4rem;
		padding-top: 0.6rem;
		color: var(--muted);
		font-size: 0.75rem;
	}

	.results-end {
		text-align: center;
		color: var(--muted);
		font-size: 0.74rem;
		padding-top: 0.7rem;
	}

	/* Visual refinement pass */

	.search-panel {
		gap: 0.9rem;
	}

	.search-sticky {
		top: 0.65rem;
		padding: 0.65rem;
		margin: -0.65rem;
		border-radius: 20px;
		border-color: rgba(255, 255, 255, 0.075);
		background: rgba(12, 7, 24, 0.78);
		box-shadow: 0 14px 32px rgba(0, 0, 0, 0.14);
	}

	.search-sticky:focus-within {
		border-color: rgba(49, 217, 245, 0.28);
		background: rgba(12, 7, 24, 0.9);
	}

	.mode-row {
		gap: 0.4rem;
		padding-bottom: 0.05rem;
	}

	.mode-pill {
		min-height: 2.25rem;
		padding: 0.4rem 0.78rem;
		font-size: 0.73rem;
	}

	.search-input-wrap :global(.search-input-icon) {
		left: 0.9rem;
		color: var(--muted);
	}

	.search-input-wrap .input {
		padding-left: 2.55rem;
	}

	.search-box .btn {
		min-width: 5.4rem;
		min-height: 2.85rem;
		border-radius: 14px;
	}

	.suggestions-menu {
		padding: 0.35rem;
		border-radius: 16px;
		border-color: rgba(255, 255, 255, 0.14);
		background: rgba(16, 9, 30, 0.97);
		box-shadow: 0 22px 50px rgba(0, 0, 0, 0.5);
	}

	.suggestion-item {
		padding: 0.62rem 0.7rem;
		border-radius: 0.75rem;
		font-size: 0.83rem;
	}

	.skeleton-card {
		border-radius: 18px;
	}

	.results-skeleton {
		gap: 0.65rem;
	}

	.results-head {
		padding: 0.2rem 0.2rem 0;
	}

	.results-card {
		padding-top: 0.35rem;
		padding-bottom: 0.85rem;
		border-radius: 22px;
	}

	.search-actions {
		width: 5.8rem;
		gap: 0.4rem;
	}

	.search-actions .btn {
		min-height: 2.35rem;
		border-radius: 999px;
	}

	.search-actions .search-star {
		width: 2.1rem;
		height: 2.1rem;
	}

	.queued-hint {
		margin-top: 0.2rem;
		font-size: 0.69rem;
		line-height: 1.3;
		color: #fde68a;
	}

	.results-sentinel {
		min-height: 2.6rem;
		padding-top: 0.75rem;
	}

	.results-end {
		padding-top: 0.8rem;
	}

	@media (max-width: 440px) {
		.search-sticky {
			top: 0.45rem;
			padding: 0.55rem;
			margin: -0.55rem;
			border-radius: 18px;
		}

		.search-box .btn {
			min-width: 4.7rem;
			padding-inline: 0.75rem;
		}

		.search-actions {
			width: 5.15rem;
		}

		.results-card .result-item {
			gap: 0.6rem;
		}

		.results-card .result-item .thumbnail {
			width: 4.9rem;
			height: 2.8rem;
		}
	}
</style>
