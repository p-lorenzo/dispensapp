/**
 * Offline support for the shopping list: supermarkets often have no signal.
 *
 * The last list is cached per week; check/uncheck taps made offline are queued
 * with their timestamp and replayed later. The server applies last-write-wins
 * on that timestamp, so a stale replay cannot undo a newer change from the other phone.
 */
import { api, ApiError, isNetworkError } from './api';
import type { Shopping } from './types';

const QUEUE_KEY = 'dispensapp:queue';
const cacheKey = (weekId: number) => `dispensapp:shopping:${weekId}`;

/** Forget everything saved on this device: the next person to sign in may be from another household. */
export async function clearLocalData() {
	for (const key of Object.keys(localStorage)) {
		if (key.startsWith('dispensapp:')) localStorage.removeItem(key);
	}
	// Same name as in the service worker.
	if ('caches' in window) await caches.delete('dispensapp-images').catch(() => false);
}

export interface ToggleOp {
	itemId: number;
	checked: boolean;
	at: string;
}

export function cacheShopping(data: Shopping) {
	try {
		localStorage.setItem(cacheKey(data.week_id), JSON.stringify(data));
	} catch {
		/* storage full or disabled */
	}
}

export function cachedShopping(weekId: number): Shopping | null {
	const raw = localStorage.getItem(cacheKey(weekId));
	return raw ? (JSON.parse(raw) as Shopping) : null;
}

export function pendingOps(): ToggleOp[] {
	return JSON.parse(localStorage.getItem(QUEUE_KEY) ?? '[]') as ToggleOp[];
}

function saveOps(ops: ToggleOp[]) {
	localStorage.setItem(QUEUE_KEY, JSON.stringify(ops));
}

export function queueToggle(op: ToggleOp) {
	saveOps([...pendingOps().filter((o) => o.itemId !== op.itemId), op]);
}

export function clearQueuedToggle(itemId: number) {
	const ops = pendingOps();
	const next = ops.filter((o) => o.itemId !== itemId);
	if (next.length !== ops.length) saveOps(next);
}

/** Replays queued toggles; stops at the first network failure. Returns how many are left. */
export async function flushQueue(): Promise<number> {
	let ops = pendingOps();
	for (const op of [...ops]) {
		try {
			await api.patch(`/api/shopping/items/${op.itemId}`, { checked: op.checked, at: op.at });
		} catch (err) {
			if (isNetworkError(err)) break;
			if (!(err instanceof ApiError && err.status === 404)) console.warn('dropping toggle', op, err);
		}
		ops = ops.filter((o) => o !== op);
		saveOps(ops);
	}
	return ops.length;
}

/** Apply queued toggles on top of a list fetched from the server or cache. */
export function applyPending(data: Shopping): Shopping {
	const ops = new Map(pendingOps().map((o) => [o.itemId, o]));
	if (!ops.size) return data;
	return {
		...data,
		sections: data.sections.map((s) => ({
			...s,
			items: s.items.map((i) => (ops.has(i.id) ? { ...i, checked: ops.get(i.id)!.checked } : i))
		}))
	};
}
