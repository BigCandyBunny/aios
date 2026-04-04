<script lang="ts">
	import { onMount } from 'svelte';
	import {
		getArticles,
		getArticle,
		searchArticles,
		getArticleTags,
		getArticleStatus,
		ingestArticles,
	} from '$lib/api';

	let articles = $state<any[]>([]);
	let tags = $state<{ tag: string; count: number }[]>([]);
	let pipelineStatus = $state<any>(null);
	let selectedArticle = $state<any>(null);

	let searchQuery = $state('');
	let selectedTag = $state('');
	let ingestUrls = $state('');
	let error = $state('');
	let loading = $state(true);
	let ingesting = $state(false);
	let totalCount = $state(0);
	let currentOffset = $state(0);
	const pageSize = 50;

	async function loadArticles() {
		loading = true;
		error = '';
		selectedArticle = null;

		try {
			const result = await getArticles({
				tag: selectedTag,
				offset: currentOffset,
				limit: pageSize,
			});
			articles = result.articles ?? [];
			totalCount = result.total ?? 0;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load articles';
		} finally {
			loading = false;
		}
	}

	async function handleSearch() {
		if (!searchQuery.trim()) {
			currentOffset = 0;
			await loadArticles();
			return;
		}
		loading = true;
		error = '';
		selectedArticle = null;

		try {
			const result = await searchArticles(searchQuery.trim(), selectedTag);
			articles = result.articles ?? [];
			totalCount = result.count ?? 0;
			currentOffset = 0;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Search failed';
		} finally {
			loading = false;
		}
	}

	async function handleTagFilter(tag: string) {
		selectedTag = tag === selectedTag ? '' : tag;
		currentOffset = 0;
		searchQuery = '';
		await loadArticles();
	}

	async function handleIngest() {
		const urls = ingestUrls
			.split('\n')
			.map((u) => u.trim())
			.filter((u) => u.startsWith('http'));
		if (urls.length === 0) return;

		ingesting = true;
		error = '';

		try {
			const result = await ingestArticles(urls);
			ingestUrls = '';
			await Promise.all([loadArticles(), loadStatus()]);
			alert(`${result.registered} URLs queued for download, ${result.duplicates} duplicates`);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Ingest failed';
		} finally {
			ingesting = false;
		}
	}

	async function viewArticle(id: number) {
		try {
			selectedArticle = await getArticle(id);
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load article';
		}
	}

	async function loadStatus() {
		try {
			pipelineStatus = await getArticleStatus();
		} catch {
			/* ignore */
		}
	}

	async function loadTags() {
		try {
			const result = await getArticleTags();
			tags = result.tags ?? [];
		} catch {
			/* ignore */
		}
	}

	function nextPage() {
		if (currentOffset + pageSize < totalCount) {
			currentOffset += pageSize;
			loadArticles();
		}
	}

	function prevPage() {
		if (currentOffset > 0) {
			currentOffset = Math.max(0, currentOffset - pageSize);
			loadArticles();
		}
	}

	onMount(() => {
		Promise.all([loadArticles(), loadTags(), loadStatus()]);
	});
</script>

<div>
	<h1 class="mb-6 text-2xl font-bold">Articles</h1>

	<!-- Pipeline status bar -->
	{#if pipelineStatus}
		<div class="mb-6 grid gap-3 sm:grid-cols-4">
			<div class="rounded border border-gray-700 bg-gray-800 px-4 py-3">
				<p class="text-xs text-gray-400">Total</p>
				<p class="text-xl font-bold text-blue-400">{pipelineStatus.total}</p>
			</div>
			<div class="rounded border border-gray-700 bg-gray-800 px-4 py-3">
				<p class="text-xs text-gray-400">Downloaded</p>
				<p class="text-xl font-bold text-green-400">{pipelineStatus.download_completed}</p>
			</div>
			<div class="rounded border border-gray-700 bg-gray-800 px-4 py-3">
				<p class="text-xs text-gray-400">Summarized</p>
				<p class="text-xl font-bold text-green-400">{pipelineStatus.summarize_completed}</p>
			</div>
			<div class="rounded border border-gray-700 bg-gray-800 px-4 py-3">
				<p class="text-xs text-gray-400">Synced to Hub</p>
				<p class="text-xl font-bold text-green-400">{pipelineStatus.synced}</p>
			</div>
		</div>
	{/if}

	<!-- Search and ingest -->
	<div class="mb-6 space-y-4">
		<div class="flex gap-2">
			<input
				type="text"
				bind:value={searchQuery}
				placeholder="Search articles by title..."
				onkeydown={(e) => e.key === 'Enter' && handleSearch()}
				class="flex-1 rounded border border-gray-600 bg-gray-700 px-3 py-2 text-gray-100 placeholder-gray-400 focus:border-blue-500 focus:outline-none"
			/>
			<button
				onclick={handleSearch}
				class="rounded bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700"
			>
				Search
			</button>
		</div>

		<!-- URL ingest -->
		<details class="rounded border border-gray-700 bg-gray-800">
			<summary class="cursor-pointer px-4 py-2 text-sm font-medium text-gray-300 hover:text-white"
				>Ingest new articles</summary
			>
			<div class="border-t border-gray-700 p-4">
				<textarea
					bind:value={ingestUrls}
					placeholder="Paste article URLs (one per line)..."
					rows="3"
					class="w-full rounded border border-gray-600 bg-gray-700 px-3 py-2 text-sm text-gray-100 placeholder-gray-400 focus:border-blue-500 focus:outline-none"
				></textarea>
				<button
					onclick={handleIngest}
					disabled={ingesting || !ingestUrls.trim()}
					class="mt-2 rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
				>
					{ingesting ? 'Ingesting...' : 'Ingest URLs'}
				</button>
			</div>
		</details>
	</div>

	<!-- Tag filter -->
	{#if tags.length > 0}
		<div class="mb-4 flex flex-wrap gap-2">
			{#each tags as t}
				<button
					onclick={() => handleTagFilter(t.tag)}
					class="rounded-full px-3 py-1 text-xs font-medium transition-colors
						{selectedTag === t.tag
						? 'bg-blue-600 text-white'
						: 'bg-gray-700 text-gray-300 hover:bg-gray-600'}"
				>
					{t.tag} ({t.count})
				</button>
			{/each}
		</div>
	{/if}

	{#if error}
		<p class="mb-4 text-sm text-red-400">{error}</p>
	{/if}

	<!-- Article detail view -->
	{#if selectedArticle}
		<div class="mb-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
			<div class="mb-4 flex items-start justify-between">
				<h2 class="text-lg font-bold text-gray-100">
					{selectedArticle.header ?? selectedArticle.title}
				</h2>
				<button
					onclick={() => (selectedArticle = null)}
					class="shrink-0 rounded px-2 py-1 text-xs text-gray-400 hover:bg-gray-700 hover:text-white"
				>
					Close
				</button>
			</div>

			{#if selectedArticle.abstract_line1}
				<div class="mb-4 space-y-1 border-l-2 border-blue-500 pl-3 text-sm text-gray-300">
					<p>{selectedArticle.abstract_line1}</p>
					<p>{selectedArticle.abstract_line2}</p>
					<p>{selectedArticle.abstract_line3}</p>
				</div>
			{/if}

			<div class="mb-3 flex flex-wrap gap-2 text-xs">
				{#if selectedArticle.primary_tag}
					<span class="rounded-full bg-blue-900 px-2 py-0.5 text-blue-300"
						>{selectedArticle.primary_tag}</span
					>
				{/if}
				{#if selectedArticle.source_url && !selectedArticle.source_url.startsWith('notion://')}
					<a
						href={selectedArticle.source_url}
						target="_blank"
						rel="noopener"
						class="text-blue-400 hover:underline">Source</a
					>
				{/if}
			</div>

			{#if selectedArticle.raw_markdown}
				<details class="mt-4">
					<summary
						class="cursor-pointer text-sm font-medium text-gray-400 hover:text-white"
						>Full content ({selectedArticle.word_count} words)</summary
					>
					<pre
						class="mt-2 max-h-96 overflow-auto rounded bg-gray-900 p-4 text-sm text-gray-300"
						>{selectedArticle.raw_markdown}</pre
					>
				</details>
			{/if}
		</div>
	{/if}

	<!-- Article list -->
	{#if loading}
		<p class="text-gray-400">Loading articles...</p>
	{:else if articles.length === 0}
		<p class="text-gray-500">No articles found.</p>
	{:else}
		<div class="space-y-2">
			{#each articles as article}
				<button
					onclick={() => viewArticle(article.id)}
					class="w-full rounded-lg border border-gray-700 bg-gray-800 p-4 text-left transition-colors hover:border-gray-600"
				>
					<div class="flex items-start justify-between gap-3">
						<div class="min-w-0 flex-1">
							<h3 class="truncate font-medium text-gray-100">
								{article.header ?? article.title}
							</h3>
							{#if article.abstract_line1}
								<p class="mt-1 truncate text-sm text-gray-400">
									{article.abstract_line1}
								</p>
							{/if}
						</div>
						<div class="flex shrink-0 items-center gap-2">
							{#if article.primary_tag}
								<span class="rounded-full bg-gray-700 px-2 py-0.5 text-xs text-gray-300"
									>{article.primary_tag}</span
								>
							{/if}
							<span
								class="rounded-full px-2 py-0.5 text-xs
									{article.source === 'medium'
									? 'bg-green-900 text-green-300'
									: 'bg-purple-900 text-purple-300'}"
							>
								{article.source}
							</span>
						</div>
					</div>
				</button>
			{/each}
		</div>

		<!-- Pagination -->
		<div class="mt-4 flex items-center justify-between text-sm text-gray-400">
			<span>
				Showing {currentOffset + 1}–{Math.min(currentOffset + pageSize, totalCount)} of {totalCount}
			</span>
			<div class="flex gap-2">
				<button
					onclick={prevPage}
					disabled={currentOffset === 0}
					class="rounded bg-gray-700 px-3 py-1 hover:bg-gray-600 disabled:opacity-50"
				>
					Previous
				</button>
				<button
					onclick={nextPage}
					disabled={currentOffset + pageSize >= totalCount}
					class="rounded bg-gray-700 px-3 py-1 hover:bg-gray-600 disabled:opacity-50"
				>
					Next
				</button>
			</div>
		</div>
	{/if}
</div>
