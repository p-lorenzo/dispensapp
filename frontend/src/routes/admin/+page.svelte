<script lang="ts">
	import { onMount } from 'svelte';
	import { api, ApiError, isNetworkError } from '#lib/api.ts';
	import HouseholdCard from '#lib/components/HouseholdCard.svelte';
	import type { AdminHousehold } from '#lib/types.ts';

	let households = $state<AdminHousehold[]>([]);
	let loaded = $state(false);
	let name = $state('');
	let servings = $state(2);
	let busy = $state(false);
	let error = $state('');

	async function load() {
		households = await api.get<AdminHousehold[]>('/api/admin/households');
		loaded = true;
	}

	onMount(() => {
		load().catch(() => (error = 'Impossibile caricare le famiglie.'));
	});

	async function create(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		error = '';
		try {
			await api.post('/api/admin/households', { name, servings });
			name = '';
			servings = 2;
			await load();
		} catch (err) {
			if (err instanceof ApiError && err.status === 409) error = 'Esiste già una famiglia con questo nome.';
			else error = isNetworkError(err) ? 'Serve la connessione.' : 'Creazione non riuscita.';
		} finally {
			busy = false;
		}
	}
</script>

<main class="page">
	<header class="row">
		<a class="icon-btn" href="/altro" aria-label="Indietro">‹</a>
		<h1>Famiglie</h1>
	</header>
	<p class="muted small">Ogni famiglia ha ricette, settimane e spesa separate. Qui vedi solo i numeri, non i contenuti.</p>

	{#if error}<p class="banner error" role="alert">{error}</p>{/if}

	<div class="households">
		{#each households as household (household.id)}
			<HouseholdCard {household} {households} onchange={load} />
		{/each}
	</div>

	{#if loaded}
		<h2>Nuova famiglia</h2>
		<form class="card stack" onsubmit={create}>
			<label class="field">
				<span>Nome</span>
				<input bind:value={name} required maxlength="60" placeholder="Es. Mamma e papà" />
			</label>
			<label class="field">
				<span>Persone a tavola</span>
				<input type="number" min="1" max="20" bind:value={servings} required inputmode="numeric" />
			</label>
			<button class="btn primary" disabled={busy}>Crea famiglia</button>
		</form>
	{/if}
</main>

<style>
	.households {
		display: grid;
		gap: 1rem;
		margin-top: 1rem;
	}
	form {
		padding: 1rem;
	}
</style>
