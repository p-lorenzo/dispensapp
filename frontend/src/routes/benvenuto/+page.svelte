<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api, ApiError } from '#lib/api.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { LinkPreview, User } from '#lib/types.ts';

	// In the fragment, so the token is never sent to the server as part of the address.
	let token = '';
	let account = $state<LinkPreview | null>(null);
	let password = $state('');
	let show = $state(false);
	let busy = $state(false);
	let done = $state(false);
	let error = $state('');

	const EXPIRED = 'Questo link è scaduto o è già stato usato. Chiedi che te ne mandino uno nuovo.';

	function explain(err: unknown) {
		error = err instanceof ApiError && err.status === 410 ? EXPIRED : 'Server non raggiungibile. Riprova.';
	}

	async function load() {
		error = '';
		try {
			account = await api.post<LinkPreview>('/api/auth/link', { token });
		} catch (err) {
			explain(err);
		}
	}

	onMount(() => {
		token = location.hash.slice(1);
		if (token) load();
		else error = 'Il link non è completo: aprilo di nuovo dal messaggio che hai ricevuto.';
	});

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		error = '';
		try {
			await session.set(await api.post<User>('/api/auth/link/accept', { token, password }));
			done = true;
		} catch (err) {
			explain(err);
		} finally {
			busy = false;
		}
	}
</script>

<main class="page welcome">
	<img src="/icon.svg" alt="" width="72" height="72" />
	{#if done && account}
		<h1>Tutto pronto!</h1>
		<div class="card stack box">
			<p>Se l'app ti chiede di accedere di nuovo, il tuo nome utente è:</p>
			<p class="username">{account.username}</p>
			<p class="muted small">
				Per averla come le altre app: dal menu del browser (o dal tasto Condividi su iPhone) scegli
				<strong>Aggiungi a schermata Home</strong>.
			</p>
			<button class="btn primary wide" onclick={() => goto('/', { replaceState: true })}>Inizia</button>
		</div>
	{:else if account}
		<h1>Ciao {account.display_name}!</h1>
		<p class="muted">
			{#if account.is_invite}
				Qui trovi ricette, menù della settimana e lista della spesa di <strong>{account.household}</strong>.
			{:else}
				Scegli una nuova password per il tuo account.
			{/if}
		</p>
		<form class="card stack box" onsubmit={submit}>
			<label class="field">
				<span>Il tuo nome utente</span>
				<input value={account.username} autocomplete="username" readonly />
			</label>
			<label class="field">
				<span>Scegli una password (almeno 8 caratteri)</span>
				<input
					type={show ? 'text' : 'password'}
					bind:value={password}
					autocomplete="new-password"
					autocapitalize="none"
					minlength="8"
					maxlength="200"
					required
				/>
			</label>
			<label class="row small"><input type="checkbox" bind:checked={show} /> Mostra password</label>
			<button class="btn primary wide" disabled={busy}>{account.is_invite ? 'Entra' : 'Salva ed entra'}</button>
		</form>
	{:else if !error}
		<p class="muted">Un momento…</p>
	{/if}
	{#if error}
		<p class="banner error" role="alert">{error}</p>
		<a class="btn" href="/login">Vai all'accesso</a>
	{/if}
</main>

<style>
	.welcome {
		text-align: center;
		padding-top: 10vh;
	}
	.box {
		text-align: left;
		padding: 1.25rem;
		margin: 1.5rem 0;
	}
	.wide {
		width: 100%;
	}
	input[type='checkbox'] {
		width: auto;
	}
	.username {
		font-size: 1.3rem;
		font-weight: 600;
		text-align: center;
	}
</style>
