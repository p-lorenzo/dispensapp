/**
 * Live change notifications from /api/events (SSE).
 *
 * Pages read `live.v.<topic>` inside an $effect and refetch when it changes, so a
 * check-off on one phone shows up on the other within a second.
 */
type Topic = 'recipes' | 'week' | 'products' | 'recurring' | 'dinder' | 'imports' | 'household';

class Live {
	v = $state<Record<Topic, number>>({
		recipes: 0,
		week: 0,
		products: 0,
		recurring: 0,
		dinder: 0,
		imports: 0,
		household: 0
	});
	connected = $state(false);
	online = $state(typeof navigator === 'undefined' ? true : navigator.onLine);
	#source: EventSource | null = null;
	#listening = false;

	start() {
		if (this.#source) return;
		this.#listen();
		this.#connect();
	}

	#listen() {
		if (this.#listening) return;
		this.#listening = true;
		window.addEventListener('online', () => {
			this.online = true;
			this.bumpAll();
		});
		window.addEventListener('offline', () => (this.online = false));
		document.addEventListener('visibilitychange', () => {
			// Mobile browsers freeze background tabs; catch up when the app is reopened.
			if (document.visibilityState === 'visible') this.bumpAll();
		});
	}

	stop() {
		this.#source?.close();
		this.#source = null;
		this.connected = false;
	}

	bumpAll() {
		for (const k of Object.keys(this.v) as Topic[]) this.v[k]++;
	}

	#connect() {
		const es = new EventSource('/api/events');
		this.#source = es;
		es.addEventListener('open', () => {
			const wasDown = !this.connected;
			this.connected = true;
			if (wasDown) this.bumpAll();
		});
		es.addEventListener('change', (ev) => {
			try {
				const { topic } = JSON.parse((ev as MessageEvent).data) as { topic: Topic };
				if (topic in this.v) this.v[topic]++;
			} catch {
				/* ignore malformed */
			}
		});
		es.addEventListener('error', () => {
			this.connected = false;
		});
	}
}

export const live = new Live();
