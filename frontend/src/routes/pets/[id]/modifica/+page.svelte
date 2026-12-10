<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api.ts';
	import RecipeForm from '#lib/components/RecipeForm.svelte';
	import type { Recipe, RecipeInput } from '#lib/types.ts';

	const id = $derived(Number(page.params.id));
	let recipe = $state<Recipe | null>(null);
	let saving = $state(false);
	let error = $state('');

	$effect(() => {
		api.get<Recipe>(`/api/recipes/${id}`).then((r) => (recipe = r));
	});

	async function save(data: RecipeInput, image: File | null) {
		saving = true;
		error = '';
		try {
			await api.put<Recipe>(`/api/recipes/${id}`, data);
			if (image) {
				const form = new FormData();
				form.append('file', image);
				await api.post(`/api/recipes/${id}/image`, form);
			}
			await goto(`/pets/${id}`, { replaceState: true });
		} catch (err) {
			error = err instanceof Error ? err.message : 'Errore';
		} finally {
			saving = false;
		}
	}
</script>

<main class="page">
	<header class="row">
		<a class="icon-btn" href="/pets/{id}" aria-label="Indietro">‹</a>
		<h1>Modifica</h1>
	</header>
	{#if error}<p class="banner error">{error}</p>{/if}
	{#if recipe}
		{#key recipe.id}
			<div style="margin-top:1rem"><RecipeForm initial={recipe} kind="pet" {saving} onsave={save} /></div>
		{/key}
	{/if}
</main>
