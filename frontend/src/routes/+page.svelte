<script lang="ts">
	import { onMount } from 'svelte';
	import { getStatus, getChatHistory, getArticleStatus } from '$lib/api';

	let status = $state<any>(null);
	let articleStatus = $state<any>(null);
	let recentMessages = $state<{ role: string; content: string }[]>([]);
	let error = $state('');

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
</script>

<div>
	<h1 class="mb-6 text-2xl font-bold">AIOS Dashboard</h1>

	{#if error}
		<p class="text-red-400">{error}</p>
	{:else if !status}
		<p class="text-gray-400">Loading status...</p>
	{:else}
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
				<ul class="space-y-2">
					{#each recentMessages as msg}
						<li class="flex gap-2 text-sm">
							<span
								class="shrink-0 rounded px-1.5 py-0.5 text-xs font-medium
									{msg.role === 'user'
									? 'bg-blue-900 text-blue-300'
									: 'bg-gray-700 text-gray-300'}"
							>
								{msg.role}
							</span>
							<span class="truncate text-gray-300">{msg.content}</span>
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
