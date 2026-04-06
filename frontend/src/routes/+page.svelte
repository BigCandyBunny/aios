<script lang="ts">
	import { onMount } from 'svelte';
	import { getStatus, getChatHistory, getArticleStatus, searchArticles } from '$lib/api';

	let status = $state<any>(null);
	let articleStatus = $state<any>(null);
	let recentMessages = $state<{ role: string; content: string }[]>([]);
	let error = $state('');
	let searchQuery = $state('');
	let searchResults = $state<any[]>([]);
	let searching = $state(false);

	onMount(async () => {
		try {
			const [statusResult, historyResult, articleResult] = await Promise.all([
				getStatus(),
				getChatHistory().catch(() => ({ messages: [] })),
				getArticleStatus().catch(() => null),
			]);
			status = statusResult;
			recentMessages = historyResult.messages.slice(-5);
			articleStatus = articleResult;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load status';
		}
	});

	async function handleSearch() {
		const q = searchQuery.trim();
		if (!q) return;
		searching = true;
		try {
			const result = await searchArticles(q);
			searchResults = result.articles ?? [];
		} catch {
			searchResults = [];
		} finally {
			searching = false;
		}
	}
</script>

<div>
	<h1 class="mb-6 text-2xl font-bold">AIOS Dashboard</h1>

	{#if error}
		<p class="text-red-400">{error}</p>
	{:else if !status}
		<p class="text-gray-400">Loading status...</p>
	{:else}
		<!-- Quick search -->
		<div class="mb-6 rounded-lg border border-gray-700 bg-gray-800 p-4">
			<form onsubmit={(e) => { e.preventDefault(); handleSearch(); }} class="flex gap-2">
				<input
					type="text"
					bind:value={searchQuery}
					placeholder="Search articles..."
					class="flex-1 rounded border border-gray-600 bg-gray-900 px-3 py-2 text-sm text-gray-200 placeholder-gray-500 focus:border-blue-500 focus:outline-none"
				/>
				<button
					type="submit"
					disabled={searching}
					class="rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-50"
				>
					{searching ? 'Searching...' : 'Search'}
				</button>
			</form>
			{#if searchResults.length > 0}
				<ul class="mt-3 space-y-2">
					{#each searchResults.slice(0, 5) as article}
						<li class="text-sm">
							<a
								href="/articles"
								class="text-blue-400 hover:underline"
							>
								{article.header ?? article.title}
							</a>
							{#if article.primary_tag}
								<span class="ml-2 rounded bg-gray-700 px-1.5 py-0.5 text-xs text-gray-400">{article.primary_tag}</span>
							{/if}
							{#if article.abstract_line1}
								<p class="mt-0.5 text-xs text-gray-500">{article.abstract_line1}</p>
							{/if}
						</li>
					{/each}
					{#if searchResults.length > 5}
						<li class="text-xs text-gray-500">
							+ {searchResults.length - 5} more results. <a href="/articles" class="text-blue-400 hover:underline">View all in Articles</a>
						</li>
					{/if}
				</ul>
			{:else if searchQuery && !searching}
				<p class="mt-2 text-sm text-gray-500">No results found.</p>
			{/if}
		</div>

		<!-- Stats cards -->
		<div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Version</h2>
				<p class="text-2xl font-bold text-blue-400">{status.version ?? '—'}</p>
			</div>

			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Documents Indexed</h2>
				<p class="text-2xl font-bold text-blue-400">{status.documents?.indexed ?? 0}</p>
			</div>

			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Messages</h2>
				<p class="text-2xl font-bold text-blue-400">{status.messages?.total ?? 0}</p>
			</div>

			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Events</h2>
				<p class="text-2xl font-bold text-blue-400">{status.events?.total ?? 0}</p>
			</div>
		</div>

		<!-- Article pipeline -->
		{#if articleStatus}
			<div class="mt-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-3 text-sm font-medium text-gray-400">Article Pipeline</h2>
				<div class="grid gap-3 sm:grid-cols-4">
					<div>
						<p class="text-xs text-gray-500">Total Articles</p>
						<p class="text-lg font-bold text-blue-400">{articleStatus.total}</p>
					</div>
					<div>
						<p class="text-xs text-gray-500">Downloaded</p>
						<p class="text-lg font-bold text-green-400">{articleStatus.download_completed}</p>
					</div>
					<div>
						<p class="text-xs text-gray-500">Summarized</p>
						<p class="text-lg font-bold text-green-400">{articleStatus.summarize_completed}</p>
					</div>
					<div>
						<p class="text-xs text-gray-500">Synced to Hub</p>
						<p class="text-lg font-bold text-green-400">{articleStatus.synced}</p>
					</div>
				</div>
				{#if articleStatus.download_pending > 0 || articleStatus.summarize_pending > 0}
					<div class="mt-2 text-xs text-yellow-400">
						{#if articleStatus.download_pending > 0}
							{articleStatus.download_pending} pending download
						{/if}
						{#if articleStatus.summarize_pending > 0}
							{articleStatus.summarize_pending > 0 ? ' | ' : ''}{articleStatus.summarize_pending} pending summarization
						{/if}
					</div>
				{/if}
			</div>
		{/if}

		<!-- Recent activity -->
		<div class="mt-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
			<h2 class="mb-3 text-sm font-medium text-gray-400">Recent Messages</h2>
			{#if recentMessages.length === 0}
				<p class="text-sm text-gray-500">No messages yet. Start a conversation in Chat.</p>
			{:else}
				<ul class="space-y-3">
					{#each recentMessages as msg}
						<li class="flex gap-2">
							<span
								class="mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-xs font-medium
									{msg.role === 'user'
									? 'bg-blue-900 text-blue-300'
									: 'bg-gray-700 text-gray-300'}"
							>
								{msg.role}
							</span>
							<span class="line-clamp-2 text-gray-300">{msg.content}</span>
						</li>
					{/each}
				</ul>
			{/if}
		</div>

		{#if status.error}
			<div class="mt-4 rounded-lg border border-red-800 bg-red-900/20 p-4">
				<p class="text-sm text-red-400">{status.error}</p>
			</div>
		{/if}
	{/if}
</div>
