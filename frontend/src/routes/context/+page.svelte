<script lang="ts">
	import { onMount } from 'svelte';
	import { getContextList, getContextRead } from '$lib/api';

	let currentPath = $state('');
	let entries = $state<string[]>([]);
	let content = $state('');
	let contentTier = $state('');
	let loading = $state(true);
	let error = $state('');

	const breadcrumbs = $derived(() => {
		if (!currentPath) return [{ label: 'Root', path: '' }];
		const parts = currentPath.split('/');
		const crumbs = [{ label: 'Root', path: '' }];
		let accumulated = '';
		for (const part of parts) {
			accumulated = accumulated ? `${accumulated}/${part}` : part;
			crumbs.push({ label: part, path: accumulated });
		}
		return crumbs;
	});

	async function loadDirectory(path: string) {
		loading = true;
		error = '';
		content = '';
		contentTier = '';
		currentPath = path;

		try {
			const result = await getContextList(path);
			entries = result.entries;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load directory';
			entries = [];
		} finally {
			loading = false;
		}
	}

	async function loadContent(path: string, depth: string) {
		loading = true;
		error = '';

		try {
			const result = await getContextRead(path, depth);
			content = result.content;
			contentTier = result.tier;
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load content';
		} finally {
			loading = false;
		}
	}

	function handleEntryClick(entry: string) {
		const fullPath = currentPath ? `${currentPath}/${entry}` : entry;
		const cleanEntry = entry.replace(/\/$/, '');
		const cleanPath = currentPath ? `${currentPath}/${cleanEntry}` : cleanEntry;

		if (entry.endsWith('/')) {
			loadDirectory(cleanPath);
		} else if (entry.endsWith('.md')) {
			loadContent(cleanPath, 'L2');
		}
	}

	function handleBreadcrumbClick(path: string) {
		loadDirectory(path);
	}

	async function loadOverview() {
		if (currentPath) {
			await loadContent(currentPath, 'L1');
		} else {
			await loadContent('', 'L0');
		}
	}

	onMount(() => {
		loadDirectory('');
	});
</script>

<div class="flex h-full flex-col">
	<div class="mb-4 flex items-center justify-between">
		<h1 class="text-2xl font-bold">Context Hub</h1>
		<button
			onclick={loadOverview}
			disabled={loading}
			class="rounded bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
		>
			{currentPath ? 'Overview' : 'Scan Areas'}
		</button>
	</div>

	<!-- Breadcrumbs -->
	<nav class="mb-4 flex items-center gap-1 text-sm text-gray-400">
		{#each breadcrumbs() as crumb, i}
			{#if i > 0}
				<span class="text-gray-600">/</span>
			{/if}
			<button
				onclick={() => handleBreadcrumbClick(crumb.path)}
				class="hover:text-blue-400 {crumb.path === currentPath ? 'text-gray-100 font-medium' : ''}"
			>
				{crumb.label}
			</button>
		{/each}
	</nav>

	{#if error}
		<p class="mb-4 text-sm text-red-400">{error}</p>
	{/if}

	<div class="flex flex-1 gap-4 overflow-hidden">
		<!-- File tree -->
		<div
			class="w-64 shrink-0 overflow-auto rounded-lg border border-gray-700 bg-gray-800 p-3"
		>
			{#if loading && !content}
				<p class="text-sm text-gray-500">Loading...</p>
			{:else if entries.length === 0}
				<p class="text-sm text-gray-500">Empty directory</p>
			{:else}
				<ul class="space-y-0.5">
					{#each entries as entry}
						<li>
							<button
								onclick={() => handleEntryClick(entry)}
								class="w-full rounded px-2 py-1 text-left text-sm transition-colors hover:bg-gray-700
									{entry.endsWith('/') ? 'text-blue-400' : 'text-gray-300'}"
							>
								{#if entry.endsWith('/')}
									<span class="mr-1">+</span>
								{:else}
									<span class="mr-1 text-gray-600">-</span>
								{/if}
								{entry}
							</button>
						</li>
					{/each}
				</ul>
			{/if}
		</div>

		<!-- Content viewer -->
		<div class="flex-1 overflow-auto rounded-lg border border-gray-700 bg-gray-800 p-4">
			{#if loading && content === ''}
				<p class="text-gray-500">Select a file or click Overview.</p>
			{:else if content}
				{#if contentTier}
					<div class="mb-3 text-xs text-gray-500">
						Tier: {contentTier}
					</div>
				{/if}
				<div class="prose prose-invert max-w-none whitespace-pre-wrap text-sm text-gray-200">
					{content}
				</div>
			{:else}
				<p class="text-gray-500">Select a file or click Overview to browse the context hub.</p>
			{/if}
		</div>
	</div>
</div>
