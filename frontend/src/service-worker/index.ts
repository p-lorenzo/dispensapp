import { self } from '$app/service-worker';
import { immutable, assets } from '$app/manifest';
import { version } from '$app/env';

// App shell is cached at install so the PWA opens without signal; API data is
// cached by the pages themselves (see lib/offline.ts), never by the worker.
const CACHE = `dispensapp-${version}`;
// Survives app updates: stored photos are immutable.
const IMAGES = 'dispensapp-images';
const SHELL = ['/', ...immutable.map((f) => f.path), ...assets.map((f) => f.path)];

self.addEventListener('install', (event) => {
	event.waitUntil(
		caches
			.open(CACHE)
			.then((cache) => cache.addAll(SHELL))
			.then(() => self.skipWaiting())
	);
});

self.addEventListener('activate', (event) => {
	event.waitUntil(
		caches
			.keys()
			.then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== IMAGES).map((k) => caches.delete(k))))
			.then(() => self.clients.claim())
	);
});

self.addEventListener('fetch', (event) => {
	const req = event.request;
	if (req.method !== 'GET') return;
	const url = new URL(req.url);
	if (url.origin !== self.location.origin) return;

	if (url.pathname.startsWith('/api/images/')) {
		// Recipe photos never change once stored: cache-first keeps the catalog browsable offline.
		event.respondWith(
			caches.open(IMAGES).then(async (cache) => {
				const hit = await cache.match(req);
				if (hit) return hit;
				const res = await fetch(req);
				if (res.ok) cache.put(req, res.clone());
				return res;
			})
		);
		return;
	}
	if (url.pathname.startsWith('/api/')) return;

	if (req.mode === 'navigate') {
		// SPA: any route renders from the cached shell when the network is unavailable.
		event.respondWith(fetch(req).catch(async () => (await caches.match('/')) ?? Response.error()));
		return;
	}
	event.respondWith(caches.match(req).then((hit) => hit ?? fetch(req)));
});
