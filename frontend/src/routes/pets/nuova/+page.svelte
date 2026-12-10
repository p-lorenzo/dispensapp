<script lang="ts">
	import { goto } from '$app/navigation';
	import { api, ApiError } from '#lib/api.ts';
	import RecipeForm from '#lib/components/RecipeForm.svelte';
	import type { Recipe, RecipeInput } from '#lib/types.ts';

	let saving = $state(false);
	let error = $state('');

	async function save(data: RecipeInput, image: File | null) {
		saving = true;
		error = '';
		try {
			const recipe = await api.post<Recipe>('/api/recipes', { ...data, kind: 'pet' });
			if (image) {
				const form = new FormData();
				form.append('file', image);
				await api.post(`/api/recipes/${recipe.id}/image`, form);
			}
			await goto(`/pets/${recipe.id}`, { replaceState: true });
		} catch (err) {
			if (err instanceof ApiError && err.status === 409) {
				const id = (err.body as { id?: number })?.id;
				error = 'Questa ricetta è già nel catalogo.';
				if (id) await goto(`/pets/${id}`);
			} else {
				error = err instanceof Error ? err.message : 'Errore';
			}
		} finally {
			saving = false;
		}
	}
</script>

<main class="page">
	<header class="row">
		<a class="icon-btn" href="/pets" aria-label="Indietro">‹</a>
		<h1>Nuova ricetta Pets</h1>
	</header>
	{#if error}<p class="banner error">{error}</p>{/if}
	<div style="margin-top:1rem"><RecipeForm kind="pet" {saving} onsave={save} /></div>
</main>
