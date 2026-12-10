<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api.ts';
	import { renderSteps, SOURCE_LABEL, weeksAgo } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import type { Recipe } from '#lib/types.ts';

	let { backHref = '/ricette' }: { backHref?: string } = $props();

	const id = $derived(Number(page.params.id));
	let recipe = $state<Recipe | null>(null);
	let missing = $state(false);

	$effect(() => {
		void live.v.recipes;
		api
			.get<Recipe>(`/api/recipes/${id}`)
			.then((r) => (recipe = r))
			.catch(() => (missing = true));
	});
	$effect(() => {
		void live.v.week;
		activeWeek.load();
	});

	const isPet = $derived(recipe?.kind === 'pet');
	const basePath = $derived(recipe ? (recipe.kind === 'pet' ? '/pets' : '/ricette') : backHref);
	const entry = $derived(activeWeek.entriesById.get(id));
	const inWeek = $derived(Boolean(entry));

	// PUT replaces the whole recipe: resend it as is, with only `changes` applied.
	async function update(changes: Partial<Recipe>) {
		if (!recipe) return;
		const { ingredients, ...rest } = recipe;
		recipe = await api.put<Recipe>(`/api/recipes/${id}`, {
			...rest,
			...changes,
			image_url: null,
			ingredients: ingredients.map((i) => ({ name: i.name, qty: i.qty, unit: i.unit, note: i.note, raw_text: i.raw_text }))
		});
	}
	const approve = () => update({ status: 'ready' });
	const toggleSide = () => update({ is_side: !recipe?.is_side });

	async function remove() {
		if (!confirm('Eliminare questa ricetta? Verrà tolta anche dalle settimane in cui è pianificata.')) return;
		await api.del(`/api/recipes/${id}`);
		await goto(basePath, { replaceState: true });
	}
</script>

<main class="page">
	<header class="spread">
		<a class="icon-btn" href={basePath} aria-label="Indietro">‹</a>
		{#if recipe}
			<div class="row">
				<a class="btn small" href="{basePath}/{id}/modifica">Modifica</a>
				<button class="btn small danger" onclick={remove}>Elimina</button>
			</div>
		{/if}
	</header>

	{#if missing}
		<div class="empty">Ricetta non trovata.</div>
	{:else if recipe}
		{#if recipe.image_url}<img class="hero" src={recipe.image_url} alt="" />{/if}
		<h1>{recipe.title}</h1>
		<p class="muted small">
			{#if isPet}
				Dosi per {recipe.servings && recipe.servings > 1 ? `${recipe.servings} giorni` : '1 giorno'} ·
			{:else if recipe.servings}
				{recipe.servings} porzioni ·
			{/if}
			{#if recipe.prep_minutes}{recipe.prep_minutes} minuti ·{/if}
			{weeksAgo(recipe.last_planned)}
			{#if recipe.source_url}
				· <a href={recipe.source_url} target="_blank" rel="noopener noreferrer">{SOURCE_LABEL[recipe.source_type]} ↗</a>
			{/if}
		</p>
		{#if !isPet || recipe.tags.length}
			<p class="row" style="flex-wrap:wrap">
				{#if !isPet}
					<button class="chip" class:on={recipe.is_side} onclick={toggleSide} aria-pressed={recipe.is_side}>
						{recipe.is_side ? '✓ ' : ''}Contorno
					</button>
				{/if}
				{#each recipe.tags as t (t)}<span class="chip">#{t}</span>{/each}
			</p>
		{/if}

		{#if recipe.status === 'draft'}
			<div class="banner stack">
				<p style="margin:0">Importata automaticamente: controlla ingredienti e quantità.</p>
				<div class="row">
					<button class="btn primary small" onclick={approve}>Va bene così</button>
					<a class="btn small" href="{basePath}/{id}/modifica">Correggi</a>
				</div>
			</div>
		{:else if isPet && entry}
			<div class="card pet-plan spread">
				<div class="stepper" aria-label="Giorni">
					<button
						onclick={() => activeWeek.setServings(id, entry.servings - 1)}
						disabled={entry.servings <= 1}
						aria-label="Meno giorni">−</button
					>
					<span>{entry.servings} {entry.servings === 1 ? 'giorno' : 'giorni'}</span>
					<button onclick={() => activeWeek.setServings(id, entry.servings + 1)} aria-label="Più giorni">+</button>
				</div>
				<button class="btn small" onclick={() => activeWeek.toggle(id)}>Togli dalla settimana</button>
			</div>
		{:else}
			<button class="btn" class:primary={!inWeek} style="width:100%; margin:0.75rem 0" onclick={() => activeWeek.toggle(id)}>
				{#if inWeek}
					✓ In questa settimana (togli)
				{:else if isPet}
					＋ Aggiungi a questa settimana (1 giorno)
				{:else}
					＋ Aggiungi a questa settimana
				{/if}
			</button>
		{/if}

		<h2>Ingredienti {#if isPet}<span class="muted small">(per {recipe.servings && recipe.servings > 1 ? `${recipe.servings} giorni` : '1 giorno'})</span>{/if}</h2>
		<ul class="ingredients card">
			{#each recipe.ingredients as ing (ing.product_id + (ing.note ?? '') + ing.display_qty)}
				<li>
					<span>
						{ing.name}
						{#if ing.note}<span class="muted small">({ing.note})</span>{/if}
						{#if ing.is_pantry_staple}<span class="muted small" title="In dispensa">· dispensa</span>{/if}
					</span>
					<span class="muted">{ing.display_qty || 'q.b.'}</span>
				</li>
			{:else}
				<li class="muted">Nessun ingrediente.</li>
			{/each}
		</ul>

		{#if recipe.steps_md}
			<h2>Procedimento</h2>
			<!-- renderSteps escapes all input before adding markup -->
			<div class="steps">{@html renderSteps(recipe.steps_md)}</div>
		{/if}
		{#if recipe.notes}
			<h2>Note</h2>
			<p>{recipe.notes}</p>
		{/if}
	{/if}
</main>

<style>
	.hero {
		width: 100%;
		max-height: 340px;
		object-fit: cover;
		border-radius: var(--radius);
		margin: 0.5rem 0 1rem;
	}
	.pet-plan {
		padding: 0.65rem 0.9rem;
		margin: 0.75rem 0;
	}
	.stepper {
		display: inline-flex;
		align-items: center;
		border: 1px solid var(--line);
		border-radius: 999px;
	}
	.stepper button {
		border: none;
		background: none;
		width: 32px;
		height: 30px;
		cursor: pointer;
		font-size: 1rem;
	}
	.stepper button:disabled {
		opacity: 0.3;
		cursor: default;
	}
	.stepper span {
		font-size: 0.85rem;
		min-width: 4.5rem;
		text-align: center;
	}
	.ingredients {
		list-style: none;
		margin: 0;
		padding: 0.25rem 0.9rem;
	}
	.ingredients li {
		display: flex;
		justify-content: space-between;
		gap: 1rem;
		padding: 0.55rem 0;
		border-bottom: 1px solid var(--line);
	}
	.ingredients li:last-child {
		border-bottom: none;
	}
	.steps :global(li) {
		margin-bottom: 0.5rem;
	}
	.steps :global(p) {
		line-height: 1.5;
	}
</style>
