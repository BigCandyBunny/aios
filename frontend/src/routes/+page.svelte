<script lang="ts">
	import { onMount } from 'svelte';
	import { getStatus } from '$lib/api';

	let status = $state<any>(null);
	let error = $state('');

	onMount(async () => {
		try {
			status = await getStatus();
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
		<div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Documents Indexed</h2>
				<p class="text-3xl font-bold text-blue-400">{status.documents_indexed ?? 0}</p>
			</div>

			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Messages</h2>
				<p class="text-3xl font-bold text-blue-400">{status.messages ?? 0}</p>
			</div>

			<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">Events</h2>
				<p class="text-3xl font-bold text-blue-400">{status.events ?? 0}</p>
			</div>
		</div>

		{#if status.uptime}
			<div class="mt-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
				<h2 class="mb-1 text-sm font-medium text-gray-400">System Uptime</h2>
				<p class="text-lg text-gray-100">{status.uptime}</p>
			</div>
		{/if}
	{/if}
</div>
