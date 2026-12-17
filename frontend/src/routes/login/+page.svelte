<script lang="ts">
	import { goto } from '$app/navigation';
	import { api, ApiError } from '#lib/api.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { User } from '#lib/types.ts';

	let username = $state('');
	let password = $state('');
	let error = $state('');
	let busy = $state(false);

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		error = '';
		try {
			await session.set(await api.post<User>('/api/auth/login', { username, password }));
			await goto('/');
		} catch (err) {
			const status = err instanceof ApiError ? err.status : 0;
			if (status === 401) error = 'Credenziali non valide';
			else if (status === 403) error = 'Questo account è disattivato.';
			else if (status === 429) error = 'Troppi tentativi. Riprova tra qualche minuto.';
			else error = 'Server non raggiungibile';
		} finally {
			busy = false;
		}
	}
</script>

<main class="page login">
	<img src="/icon.svg" alt="" width="72" height="72" />
	<h1>Dispensapp</h1>
	<p class="muted">Ricette, menù della settimana e spesa.</p>
	<form class="card stack" onsubmit={submit}>
		<label class="field">
			<span>Utente</span>
			<input bind:value={username} autocomplete="username" autocapitalize="none" required />
		</label>
		<label class="field">
			<span>Password</span>
			<input type="password" bind:value={password} autocomplete="current-password" required />
		</label>
		{#if error}<p class="banner error">{error}</p>{/if}
		<button class="btn primary" style="width:100%" disabled={busy}>Entra</button>
	</form>
</main>

<style>
	.login {
		text-align: center;
		padding-top: 15vh;
	}
	form {
		text-align: left;
		padding: 1.25rem;
		margin-top: 1.5rem;
	}
</style>
