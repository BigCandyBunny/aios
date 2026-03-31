import { writable } from 'svelte/store';
import { checkAuth } from '$lib/api';

interface AuthState {
	authenticated: boolean;
	checking: boolean;
}

export const auth = writable<AuthState>({ authenticated: false, checking: true });

export async function initAuth(): Promise<void> {
	auth.set({ authenticated: false, checking: true });
	try {
		const result = await checkAuth();
		auth.set({ authenticated: result.authenticated, checking: false });
	} catch {
		auth.set({ authenticated: false, checking: false });
	}
}
