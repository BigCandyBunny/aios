<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { logout, getConfig } from '$lib/api';
	import { auth } from '$lib/stores/auth';

	let config = $state<any>(null);
	let error = $state('');
	let loggingOut = $state(false);

	async function handleLogout() {
		loggingOut = true;
		try {
			await logout();
		} catch {
			// Proceed to login even if the API call fails
		}
		auth.set({ authenticated: false, checking: false, token: '' });
		goto('/login');
	}

	onMount(async () => {
		try {
			config = await getConfig();
		} catch (err) {
			error = err instanceof Error ? err.message : 'Failed to load config';
		}
	});
</script>

<div>
	<h1 class="mb-6 text-2xl font-bold">Settings</h1>

	{#if error}
		<p class="mb-4 text-sm text-red-400">{error}</p>
	{/if}

	{#if config}
		<!-- Model routing -->
		<div class="mb-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
			<h2 class="mb-3 text-sm font-medium text-gray-400">Model Routing</h2>
			<div class="grid gap-2 sm:grid-cols-2">
				{#each Object.entries(config.model_routes ?? {}) as [task, model]}
					<div class="flex items-center justify-between rounded bg-gray-900 px-3 py-2">
						<span class="text-sm text-gray-400">{task}</span>
						<span class="text-sm font-medium text-gray-200">{model}</span>
					</div>
				{/each}
			</div>
			<p class="mt-2 text-xs text-gray-500">
				Edit MODEL_ROUTE_* in .env and restart to change routing.
			</p>
		</div>

		<!-- Integrations -->
		<div class="mb-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
			<h2 class="mb-3 text-sm font-medium text-gray-400">Integrations</h2>
			<div class="space-y-2">
				<div class="flex items-center justify-between">
					<span class="text-sm text-gray-300">Context Hub</span>
					<span
						class="rounded px-2 py-0.5 text-xs font-medium
							{config.context_hub_configured
							? 'bg-green-900 text-green-300'
							: 'bg-gray-700 text-gray-500'}"
					>
						{config.context_hub_configured ? 'Connected' : 'Not configured'}
					</span>
				</div>
				<div class="flex items-center justify-between">
					<span class="text-sm text-gray-300">Ollama (Local LLM)</span>
					<span
						class="rounded px-2 py-0.5 text-xs font-medium
							{config.ollama_configured
							? 'bg-green-900 text-green-300'
							: 'bg-gray-700 text-gray-500'}"
					>
						{config.ollama_configured ? 'Connected' : 'Not configured'}
					</span>
				</div>
				<div class="flex items-center justify-between">
					<span class="text-sm text-gray-300">n8n Workflows</span>
					<span
						class="rounded px-2 py-0.5 text-xs font-medium
							{config.n8n_configured
							? 'bg-green-900 text-green-300'
							: 'bg-gray-700 text-gray-500'}"
					>
						{config.n8n_configured ? 'Connected' : 'Not configured'}
					</span>
				</div>
				<div class="flex items-center justify-between">
					<span class="text-sm text-gray-300">Gmail Check Interval</span>
					<span class="text-sm text-gray-200">{config.gmail_check_interval}s</span>
				</div>
			</div>
		</div>

		<!-- Environment -->
		<div class="mb-6 rounded-lg border border-gray-700 bg-gray-800 p-5">
			<h2 class="mb-3 text-sm font-medium text-gray-400">Environment</h2>
			<p class="text-sm text-gray-300">
				Mode: <span class="font-medium text-gray-100">{config.aios_env}</span>
			</p>
		</div>
	{:else if !error}
		<p class="text-gray-400">Loading configuration...</p>
	{/if}

	<!-- Logout -->
	<div class="rounded-lg border border-gray-700 bg-gray-800 p-5">
		<button
			onclick={handleLogout}
			disabled={loggingOut}
			class="rounded bg-red-600 px-4 py-2 font-medium text-white transition-colors hover:bg-red-700 disabled:opacity-50"
		>
			{loggingOut ? 'Logging out...' : 'Log out'}
		</button>
	</div>
</div>
