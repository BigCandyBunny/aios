<script lang="ts">
	import { goto } from '$app/navigation';
	import { login } from '$lib/api';
	import { auth, setToken } from '$lib/stores/auth';

	let password = $state('');
	let error = $state('');
	let loading = $state(false);

	async function handleLogin(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		loading = true;

		try {
			const result = await login(password);
			setToken(result.token);
			auth.set({ authenticated: true, checking: false, token: result.token });
			goto('/');
		} catch (err) {
			error = err instanceof Error ? err.message : 'Login failed';
		} finally {
			loading = false;
		}
	}
</script>

<div class="flex min-h-screen items-center justify-center bg-gray-900">
	<div class="w-full max-w-sm rounded-lg border border-gray-700 bg-gray-800 p-8">
		<h1 class="mb-6 text-center text-2xl font-bold text-blue-400">AIOS</h1>

		<form onsubmit={handleLogin} class="space-y-4">
			<div>
				<label for="password" class="mb-1 block text-sm font-medium text-gray-300">
					Password
				</label>
				<input
					id="password"
					type="password"
					bind:value={password}
					class="w-full rounded border border-gray-600 bg-gray-700 px-3 py-2 text-gray-100 placeholder-gray-400 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
					placeholder="Enter password"
					required
				/>
			</div>

			{#if error}
				<p class="text-sm text-red-400">{error}</p>
			{/if}

			<button
				type="submit"
				disabled={loading}
				class="w-full rounded bg-blue-600 px-4 py-2 font-medium text-white transition-colors hover:bg-blue-700 disabled:opacity-50"
			>
				{loading ? 'Logging in...' : 'Log in'}
			</button>
		</form>
	</div>
</div>
