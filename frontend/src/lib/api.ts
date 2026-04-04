const BASE_URL = '';

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
	const response = await fetch(`${BASE_URL}${path}`, {
		credentials: 'include',
		headers: {
			'Content-Type': 'application/json',
			...options.headers,
		},
		...options,
	});

	if (!response.ok) {
		const body = await response.text();
		throw new Error(`${response.status}: ${body}`);
	}

	return response.json();
}

export async function login(password: string): Promise<{ token: string }> {
	return request('/api/auth/login', {
		method: 'POST',
		body: JSON.stringify({ password }),
	});
}

export async function checkAuth(): Promise<{ authenticated: boolean; token: string }> {
	return request('/api/auth/check');
}

export async function logout(): Promise<void> {
	await request('/api/auth/logout', { method: 'POST' });
}

export async function getStatus(): Promise<any> {
	return request('/api/status');
}

export async function getChatHistory(): Promise<{ messages: { role: string; content: string }[] }> {
	return request('/api/chat/history');
}

export async function getDocuments(): Promise<any> {
	return request('/api/documents');
}

export async function uploadDocument(file: File): Promise<any> {
	const formData = new FormData();
	formData.append('file', file);

	const response = await fetch(`${BASE_URL}/api/documents/upload`, {
		method: 'POST',
		credentials: 'include',
		body: formData,
	});

	if (!response.ok) {
		const body = await response.text();
		throw new Error(`${response.status}: ${body}`);
	}

	return response.json();
}

export async function downloadDocument(url: string): Promise<any> {
	return request('/api/documents/download', {
		method: 'POST',
		body: JSON.stringify({ url }),
	});
}

export async function searchDocuments(query: string): Promise<any> {
	return request(`/api/documents/search/${encodeURIComponent(query)}`);
}

export async function getContextList(path: string = ''): Promise<{ path: string; entries: string[] }> {
	const params = path ? `?path=${encodeURIComponent(path)}` : '';
	return request(`/api/context/list${params}`);
}

export async function getContextRead(
	path: string = '',
	depth: string = 'L0'
): Promise<{ tier: string; path: string; content: string; token_estimate: number; warning: string | null }> {
	const params = new URLSearchParams({ depth });
	if (path) params.set('path', path);
	return request(`/api/context/read?${params}`);
}

export async function getConfig(): Promise<any> {
	return request('/api/context/config');
}

export async function getArticles(params: {
	source?: string;
	tag?: string;
	offset?: number;
	limit?: number;
} = {}): Promise<any> {
	const searchParams = new URLSearchParams();
	if (params.source) searchParams.set('source', params.source);
	if (params.tag) searchParams.set('tag', params.tag);
	if (params.offset) searchParams.set('offset', String(params.offset));
	if (params.limit) searchParams.set('limit', String(params.limit));
	const qs = searchParams.toString();
	return request(`/api/articles${qs ? `?${qs}` : ''}`);
}

export async function getArticle(id: number): Promise<any> {
	return request(`/api/articles/${id}`);
}

export async function searchArticles(query: string, tag: string = ''): Promise<any> {
	const params = new URLSearchParams({ q: query });
	if (tag) params.set('tag', tag);
	return request(`/api/articles/search?${params}`);
}

export async function getArticleTags(): Promise<any> {
	return request('/api/articles/tags');
}

export async function getArticleStatus(): Promise<any> {
	return request('/api/articles/status');
}

export async function ingestArticles(urls: string[]): Promise<any> {
	return request('/api/articles/ingest', {
		method: 'POST',
		body: JSON.stringify({ urls }),
	});
}
