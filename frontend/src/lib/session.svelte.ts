import type { User } from './types';

class SessionState {
	user = $state<User | null>(null);
	checked = $state(false);
}

export const session = new SessionState();
