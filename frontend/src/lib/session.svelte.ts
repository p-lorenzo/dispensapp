import { api, ApiError } from './api';
import { clearLocalData } from './offline';
import type { Module, User } from './types';
import { activeWeek } from './week.svelte';

const USER_KEY = 'dispensapp:user';
const identity = (user: User | null) => (user ? `${user.id}:${user.household.id}` : '');

function storedUser(): User | null {
	const user = JSON.parse(localStorage.getItem(USER_KEY) ?? 'null') as User | null;
	return user?.household ? user : null;
}

class SessionState {
	user = $state<User | null>(null);
	checked = $state(false);
	/** Changes when someone else signs in, or the account moves to another household. */
	identity = $derived(identity(this.user));

	has(module: Module) {
		return this.user?.household.modules.includes(module) ?? false;
	}

	/** Load the signed-in user; offline or on server errors, the one last seen on this device. */
	async load() {
		try {
			await this.set(await api.get<User>('/api/auth/me'));
		} catch (err) {
			const signedOut = err instanceof ApiError && err.status === 401;
			this.user = signedOut ? null : (this.user ?? storedUser());
		}
		this.checked = true;
	}

	async set(user: User) {
		if (identity(storedUser()) !== identity(user)) {
			activeWeek.week = null;
			await clearLocalData();
		}
		localStorage.setItem(USER_KEY, JSON.stringify(user));
		this.user = user;
		this.checked = true;
	}

	async logout() {
		await api.post('/api/auth/logout');
		this.user = null;
		activeWeek.week = null;
		await clearLocalData();
	}
}

export const session = new SessionState();
