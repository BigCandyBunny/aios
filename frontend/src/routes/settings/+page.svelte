<script lang="ts">
	import { goto } from '$app/navigation';
	import { logout } from '$lib/api';
	import { auth } from '$lib/stores/auth';

	let loggingOut = $state(false);

	async function handleLogout() {
		loggingOut = true;
		try {
			await logout();
		} catch {
			// Proceed to login even if the API call fails
		}
		auth.set({ authenticated: false, checking: false });
		goto('/login');
	}
</script>

<div>
	<h1 class="mb-6 text-2xl font-bold">Settings</h1>
	<div class="rounded-lg border border-gray-700 bg-gray-800 p-6">
		<p class="mb-6 text-gray-400">Settings management will be available in a future update.</p>
		<button
			onclick={handleLogout}
			disabled={loggingOut}
			class="rounded bg-red-600 px-4 py-2 font-medium text-white transition-colors hover:bg-red-700 disabled:opacity-50"
		>
			{loggingOut ? 'Logging out...' : 'Log out'}
		</button>
	</div>
</div>
