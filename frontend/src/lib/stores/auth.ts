import { writable } from 'svelte/store';
import { checkAuth } from '$lib/api';

interface AuthState {
	authenticated: boolean;
	checking: boolean;
	token: string;
}

export const auth = writable<AuthState>({ authenticated: false, checking: true, token: '' });

export function setToken(token: string): void {
	auth.update((state) => ({ ...state, token }));
}

export async function initAuth(): Promise<void> {
	auth.set({ authenticated: false, checking: true, token: '' });
	try {
		const result = await checkAuth();
		auth.set({ authenticated: result.authenticated, checking: false, token: result.token || '' });
	} catch {
		auth.set({ authenticated: false, checking: false, token: '' });
	}
}
