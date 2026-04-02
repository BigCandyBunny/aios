<script lang="ts">
	import { onMount } from 'svelte';
	import { getChatHistory } from '$lib/api';
	import { auth } from '$lib/stores/auth';

	interface ChatMessage {
		role: string;
		content: string;
	}

	let messages = $state<ChatMessage[]>([]);
	let inputText = $state('');
	let connectionStatus = $state<'connecting' | 'connected' | 'disconnected'>('connecting');
	let messagesContainer: HTMLDivElement | undefined = $state();
	let ws: WebSocket | null = null;
	let authToken = $state('');

	function scrollToBottom() {
		if (messagesContainer) {
			messagesContainer.scrollTop = messagesContainer.scrollHeight;
		}
	}

	function connectWebSocket() {
		connectionStatus = 'connecting';
		const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
		ws = new WebSocket(`${protocol}//${window.location.host}/ws/chat`);

		ws.onopen = () => {
			ws?.send(JSON.stringify({ type: 'auth', token: authToken }));
		};

		ws.onmessage = (event) => {
			try {
				const data = JSON.parse(event.data);
				if (data.type === 'auth_ok') {
					connectionStatus = 'connected';
				} else if (data.type === 'response') {
					messages = [...messages, { role: 'assistant', content: data.text }];
					scrollToBottom();
				} else if (data.type === 'status') {
					// Thinking indicator — could show in UI
				} else if (data.type === 'error') {
					messages = [...messages, { role: 'assistant', content: `Error: ${data.text}` }];
					scrollToBottom();
				}
			} catch {
				// Handle non-JSON messages
			}
		};

		ws.onclose = () => {
			connectionStatus = 'disconnected';
		};

		ws.onerror = () => {
			connectionStatus = 'disconnected';
		};
	}

	function sendMessage() {
		if (!inputText.trim() || !ws || ws.readyState !== WebSocket.OPEN) return;

		const text = inputText.trim();
		messages = [...messages, { role: 'user', content: text }];
		ws.send(JSON.stringify({ type: 'message', text }));
		inputText = '';
		scrollToBottom();
	}

	function handleKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' && !event.shiftKey) {
			event.preventDefault();
			sendMessage();
		}
	}

	onMount(() => {
		const unsubAuth = auth.subscribe((a) => {
			authToken = a.token;
		});

		getChatHistory()
			.then((history) => {
				messages = history.messages;
				scrollToBottom();
			})
			.catch(() => {
				// No history available
			});

		connectWebSocket();

		return () => {
			unsubAuth();
			if (ws) ws.close();
		};
	});
</script>

<div class="flex h-full flex-col">
	<div class="mb-4 flex items-center justify-between">
		<h1 class="text-2xl font-bold">Chat</h1>
		<span
			class="rounded px-2 py-1 text-xs font-medium
				{connectionStatus === 'connected'
				? 'bg-green-900 text-green-300'
				: connectionStatus === 'connecting'
					? 'bg-yellow-900 text-yellow-300'
					: 'bg-red-900 text-red-300'}"
		>
			{connectionStatus === 'connected'
				? 'Connected'
				: connectionStatus === 'connecting'
					? 'Connecting...'
					: 'Disconnected'}
		</span>
	</div>

	<!-- Messages -->
	<div bind:this={messagesContainer} class="flex-1 space-y-3 overflow-auto rounded-lg border border-gray-700 bg-gray-800 p-4">
		{#if messages.length === 0}
			<p class="text-center text-gray-500">No messages yet. Start a conversation.</p>
		{/if}

		{#each messages as message}
			<div class="flex {message.role === 'user' ? 'justify-end' : 'justify-start'}">
				<div
					class="max-w-[75%] rounded-lg px-4 py-2 text-sm
						{message.role === 'user'
						? 'bg-blue-600 text-white'
						: 'bg-gray-700 text-gray-100'}"
				>
					{message.content}
				</div>
			</div>
		{/each}
	</div>

	<!-- Input -->
	<div class="mt-4 flex gap-2">
		<input
			type="text"
			bind:value={inputText}
			onkeydown={handleKeydown}
			placeholder="Type a message..."
			disabled={connectionStatus !== 'connected'}
			class="flex-1 rounded border border-gray-600 bg-gray-700 px-3 py-2 text-gray-100 placeholder-gray-400 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
		/>
		<button
			onclick={sendMessage}
			disabled={connectionStatus !== 'connected' || !inputText.trim()}
			class="rounded bg-blue-600 px-4 py-2 font-medium text-white transition-colors hover:bg-blue-700 disabled:opacity-50"
		>
			Send
		</button>
	</div>
</div>
