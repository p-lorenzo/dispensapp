import { goto } from '$app/navigation';

export class ApiError extends Error {
	constructor(
		public status: number,
		message: string,
		public body: unknown = null
	) {
		super(message);
	}
}

/** True when the request never reached the server (offline, DNS, tunnel down). */
export function isNetworkError(err: unknown): boolean {
	return err instanceof TypeError;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
	const init: RequestInit = { method, credentials: 'same-origin', headers: {} };
	if (body instanceof FormData) {
		init.body = body;
	} else if (body !== undefined) {
		init.body = JSON.stringify(body);
		(init.headers as Record<string, string>)['Content-Type'] = 'application/json';
	}
	const res = await fetch(path, init);
	if (res.status === 401 && !path.startsWith('/api/auth/login')) {
		await goto('/login');
		throw new ApiError(401, 'Sessione scaduta');
	}
	if (!res.ok) {
		let detail: unknown = null;
		try {
			detail = await res.json();
		} catch {
			/* non-JSON error body */
		}
		const msg =
			detail && typeof detail === 'object' && 'detail' in detail && typeof detail.detail === 'string'
				? detail.detail
				: `Errore ${res.status}`;
		throw new ApiError(res.status, msg, detail);
	}
	if (res.status === 204) return undefined as T;
	return (await res.json()) as T;
}

export const api = {
	get: <T>(path: string) => request<T>('GET', path),
	post: <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {}),
	put: <T>(path: string, body: unknown) => request<T>('PUT', path, body),
	patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, body),
	del: <T = void>(path: string) => request<T>('DELETE', path)
};

export function qs(params: Record<string, string | number | boolean | null | undefined | string[]>) {
	const sp = new URLSearchParams();
	for (const [k, v] of Object.entries(params)) {
		if (v === null || v === undefined || v === '' || v === false) continue;
		if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
		else sp.set(k, String(v));
	}
	const s = sp.toString();
	return s ? `?${s}` : '';
}
