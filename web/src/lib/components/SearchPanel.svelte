<script lang="ts">
	import type { SearchPageResponse, SearchResult } from '#lib/types';
	import { formatDuration } from '#lib/format';

	interface Props {
		search: (query: string, cursor: string | null) => Promise<SearchPageResponse>;
		add: (videoId: string) => Promise<void>;
		placeholder?: string;
	}

	let {
		search,
		add,
		placeholder = 'Search karaoke songs...'
	}: Props = $props();

	let query = $state('');
	let lastQuery = $state('');
	let results = $state<SearchResult[]>([]);
	let nextCursor = $state<string | null>(null);
	let loading = $state(false);
	let loadingMore = $state(false);
	let addingId = $state<string | null>(null);
	let addedIds = $state<string[]>([]);
	let error = $state('');
	let hasSearched = $state(false);

	async function runSearch(event?: SubmitEvent) {
		event?.preventDefault();
		const cleaned = query.trim();
		if (cleaned.length < 2) {
			error = 'Type at least 2 characters';
			return;
		}
		loading = true;
		error = '';
		hasSearched = true;
		lastQuery = cleaned;
		try {
			const page = await search(cleaned, null);
			results = page.results;
			nextCursor = page.next_cursor;
			addedIds = [];
		} catch (err) {
			error = err instanceof Error ? err.message : 'Search failed';
			results = [];
			nextCursor = null;
		} finally {
			loading = false;
		}
	}

	async function loadMore() {
		if (!nextCursor || loadingMore) return;
		loadingMore = true;
		error = '';
		try {
			const page = await search(lastQuery, nextCursor);
			const existing = new Set(results.map((item) => item.video_id));
			results = [...results, ...page.results.filter((item) => !existing.has(item.video_id))];
			nextCursor = page.next_cursor;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Could not load more results';
		} finally {
			loadingMore = false;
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
			error = err instanceof Error ? err.message : 'Could not add song';
		} finally {
			addingId = null;
		}
	}

	function isAdded(videoId: string): boolean {
		return addedIds.includes(videoId);
	}
</script>

<div class="stack">
	<form class="search-box" onsubmit={runSearch}>
		<input
			class="input grow"
			type="search"
			bind:value={query}
			{placeholder}
			autocomplete="off"
			maxlength="80"
			aria-label="Search karaoke songs"
		/>
		<button class="btn btn-primary" type="submit" disabled={loading}>
			{#if loading}<span class="spinner"></span>{:else}Search{/if}
		</button>
	</form>

	{#if error}
		<div class="error-box" role="alert">{error}</div>
	{/if}

	{#if loading}
		<div class="empty"><span class="spinner"></span> Searching karaoke songs…</div>
	{:else if hasSearched && results.length === 0 && !error}
		<div class="empty">No karaoke results found. Try another title or artist.</div>
	{:else if results.length > 0}
		<div class="card results-card">
			<div class="card-title">
				<span>Results</span>
				<span class="muted tiny">{results.length} karaoke songs</span>
			</div>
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
							<div class="title">{result.title}</div>
							<div class="meta">
								{result.channel}
								{#if result.duration_seconds > 0}
									· {formatDuration(result.duration_seconds)}
								{/if}
							</div>
						</div>
						<div class="add-col">
							<button
								class="btn btn-small"
								class:btn-success={isAdded(result.video_id)}
								onclick={() => addResult(result)}
								disabled={addingId !== null || isAdded(result.video_id)}
							>
								{#if addingId === result.video_id}
									<span class="spinner"></span>
								{:else if isAdded(result.video_id)}
									Added
								{:else}
									Add
								{/if}
							</button>
						</div>
					</div>
				{/each}
			</div>
			{#if nextCursor}
				<div class="load-more">
					<button class="btn btn-ghost btn-small" onclick={loadMore} disabled={loadingMore}>
						{#if loadingMore}<span class="spinner"></span> Loading…{:else}Load more{/if}
					</button>
				</div>
			{/if}
		</div>
	{/if}
</div>

<style>
	.results-card {
		padding-top: 0.85rem;
	}

	.add-col {
		display: flex;
		align-items: center;
	}

	.load-more {
		display: flex;
		justify-content: center;
		padding-top: 0.75rem;
	}
</style>
