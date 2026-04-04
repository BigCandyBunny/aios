<script lang="ts">
	import '../app.css';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { auth, initAuth } from '$lib/stores/auth';
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();

	let sidebarOpen = $state(false);
	let currentPath = $state('');
	let isAuthenticated = $state(false);
	let isChecking = $state(true);

	const navLinks = [
		{ href: '/', label: 'Dashboard' },
		{ href: '/chat', label: 'Chat' },
		{ href: '/documents', label: 'Documents' },
		{ href: '/articles', label: 'Articles' },
		{ href: '/context', label: 'Context' },
		{ href: '/settings', label: 'Settings' },
	];

	$effect(() => {
		const unsubPage = page.subscribe((p) => {
			currentPath = p.url.pathname;
		});
		const unsubAuth = auth.subscribe((a) => {
			isAuthenticated = a.authenticated;
			isChecking = a.checking;
		});
		initAuth();
		return () => {
			unsubPage();
			unsubAuth();
		};
	});

	$effect(() => {
		if (!isChecking && !isAuthenticated && currentPath !== '/login') {
			goto('/login');
		}
	});

	function isActive(href: string): boolean {
		if (href === '/') return currentPath === '/';
		return currentPath.startsWith(href);
	}
</script>

{#if currentPath === '/login'}
	{@render children()}
{:else if isChecking}
	<div class="flex h-screen items-center justify-center bg-gray-900 text-gray-100">
		<p>Loading...</p>
	</div>
{:else if isAuthenticated}
	<div class="flex h-screen bg-gray-900 text-gray-100">
		<!-- Mobile overlay -->
		{#if sidebarOpen}
			<button
				class="fixed inset-0 z-20 bg-black/50 md:hidden"
				onclick={() => (sidebarOpen = false)}
				aria-label="Close sidebar"
			></button>
		{/if}

		<!-- Sidebar -->
		<aside
			class="fixed z-30 flex h-full w-64 flex-col border-r border-gray-700 bg-gray-800 transition-transform md:static md:translate-x-0
				{sidebarOpen ? 'translate-x-0' : '-translate-x-full'}"
		>
			<div class="flex h-14 items-center border-b border-gray-700 px-4">
				<span class="text-lg font-bold tracking-wide text-blue-400">AIOS</span>
			</div>
			<nav class="flex-1 space-y-1 p-3">
				{#each navLinks as link}
					<a
						href={link.href}
						onclick={() => (sidebarOpen = false)}
						class="block rounded px-3 py-2 text-sm font-medium transition-colors
							{isActive(link.href)
							? 'bg-blue-600 text-white'
							: 'text-gray-300 hover:bg-gray-700 hover:text-white'}"
					>
						{link.label}
					</a>
				{/each}
			</nav>
		</aside>

		<!-- Main content -->
		<div class="flex flex-1 flex-col overflow-hidden">
			<!-- Mobile header -->
			<header class="flex h-14 items-center border-b border-gray-700 px-4 md:hidden">
				<button
					onclick={() => (sidebarOpen = !sidebarOpen)}
					class="text-gray-300 hover:text-white"
					aria-label="Toggle sidebar"
				>
					<svg class="h-6 w-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
						<path
							stroke-linecap="round"
							stroke-linejoin="round"
							stroke-width="2"
							d="M4 6h16M4 12h16M4 18h16"
						/>
					</svg>
				</button>
				<span class="ml-3 text-lg font-bold text-blue-400">AIOS</span>
			</header>

			<main class="flex-1 overflow-auto p-6">
				{@render children()}
			</main>
		</div>
	</div>
{/if}
