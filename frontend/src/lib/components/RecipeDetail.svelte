<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api.ts';
	import { renderSteps, SOURCE_LABEL, weeksAgo } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { formatFactor, scaleIngredientQty, scaleText } from '#lib/scaling.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import type { Recipe } from '#lib/types.ts';

	let { backHref = '/ricette' }: { backHref?: string } = $props();

	const id = $derived(Number(page.params.id));
	let recipe = $state<Recipe | null>(null);
	let missing = $state(false);
	// Local cooking-view servings override (does not alter the weekly plan or shopping list).
	let manualServings = $state<number | null>(null);

	$effect(() => {
		void id;
		manualServings = null;
	});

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
	const householdServings = $derived(activeWeek.week?.household_servings ?? 2);

	// Pet recipes are authored per 1 day when servings is unset; human recipes need explicit base servings to scale.
	const baseServings = $derived(recipe ? (isPet ? recipe.servings || 1 : recipe.servings) : null);
	// When planned in the active week, default the cooking view to what still needs to be prepared.
	const plannedServings = $derived.by(() => {
		if (!entry) return null;
		const remainingUnits = entry.units - entry.cooked_units;
		if (remainingUnits > 0 && entry.cooked_units > 0) {
			return isPet ? remainingUnits : remainingUnits * householdServings;
		}
		return entry.servings;
	});
	const cookServings = $derived(manualServings ?? plannedServings ?? baseServings);
	const canScale = $derived(baseServings !== null && baseServings > 0 && cookServings !== null);
	const scaleFactor = $derived(canScale && baseServings && cookServings ? cookServings / baseServings : 1);
	const isScaled = $derived(Math.abs(scaleFactor - 1) > 1e-9);
	const ingredientNames = $derived(recipe?.ingredients.map((i) => i.name) ?? []);
	const servingWord = (n: number) =>
		isPet ? (n === 1 ? 'giorno' : 'giorni') : n === 1 ? 'porzione' : 'porzioni';

	function stepCookServings(delta: number) {
		if (cookServings === null) return;
		const next = Math.max(1, cookServings + delta);
		manualServings = next;
	}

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
				{#if inWeek && entry}
					✓ In questa settimana ({entry.servings} {servingWord(entry.servings)} · togli)
				{:else if isPet}
					＋ Aggiungi a questa settimana (1 giorno)
				{:else}
					＋ Aggiungi a questa settimana
				{/if}
			</button>
		{/if}

		<div class="section-head">
			<h2>
				Ingredienti
				{#if isPet && !canScale}
					<span class="muted small">(per {recipe.servings && recipe.servings > 1 ? `${recipe.servings} giorni` : '1 giorno'})</span>
				{/if}
			</h2>
			{#if canScale && cookServings !== null}
				<div class="stepper" aria-label={isPet ? 'Giorni da preparare' : 'Porzioni da preparare'}>
					<button
						onclick={() => stepCookServings(-1)}
						disabled={cookServings <= 1}
						aria-label={isPet ? 'Meno giorni da preparare' : 'Meno porzioni da preparare'}>−</button
					>
					<span>{cookServings} {servingWord(cookServings)}</span>
					<button
						onclick={() => stepCookServings(1)}
						aria-label={isPet ? 'Più giorni da preparare' : 'Più porzioni da preparare'}>+</button
					>
				</div>
			{/if}
		</div>

		{#if canScale && baseServings && cookServings !== null && (isScaled || (plannedServings && plannedServings !== cookServings))}
			<div class="scale-bar small">
				<span class="muted">
					{#if isScaled}
						Dosi adattate da {baseServings} a <strong>{cookServings}</strong> ({formatFactor(scaleFactor)})
					{:else}
						Dosi originali ({baseServings} {servingWord(baseServings)})
					{/if}
				</span>
				<span class="row">
					{#if plannedServings && cookServings !== plannedServings}
						<button class="link-btn" onclick={() => (manualServings = null)}>
							Settimana ({plannedServings})
						</button>
					{/if}
					{#if isScaled}
						<button class="link-btn" onclick={() => (manualServings = baseServings)}>
							Base ({baseServings})
						</button>
					{/if}
				</span>
			</div>
		{:else if !canScale && inWeek && !isPet}
			<p class="muted small" style="margin:0 0 0.5rem">
				Imposta le porzioni base in <a href="{basePath}/{id}/modifica">Modifica</a> per adattare automaticamente le dosi.
			</p>
		{/if}

		<ul class="ingredients card">
			{#each recipe.ingredients as ing, i (i)}
				{@const note = ing.note ? scaleText(ing.note, scaleFactor, ingredientNames) : null}
				{@const qtyText = scaleIngredientQty(ing, scaleFactor)}
				<li>
					<span>
						{ing.name}
						{#if note}<span class="muted small">({note})</span>{/if}
						{#if ing.is_pantry_staple}<span class="muted small" title="In dispensa">· dispensa</span>{/if}
					</span>
					<span class:muted={!isScaled || ing.qty === null} class:scaled-qty={isScaled && ing.qty !== null}>
						{qtyText}
					</span>
				</li>
			{:else}
				<li class="muted">Nessun ingrediente.</li>
			{/each}
		</ul>

		{#if recipe.steps_md}
			<h2>Procedimento</h2>
			{#if isScaled}
				<p class="muted small" style="margin:-0.25rem 0 0.5rem">
					Quantità nel testo adattate per {cookServings} {servingWord(cookServings ?? 1)} ({formatFactor(scaleFactor)}); tempi e temperature invariati.
				</p>
			{/if}
			<!-- renderSteps escapes all input before adding markup -->
			<div class="steps">{@html renderSteps(recipe.steps_md, { scaleFactor, ingredientNames })}</div>
		{/if}
		{#if recipe.notes}
			<h2>Note</h2>
			<p class="notes">{recipe.notes}</p>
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
	.section-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		margin: 1.25rem 0 0.5rem;
	}
	.section-head h2 {
		margin: 0;
	}
	.section-head :global(.stepper span) {
		padding: 0 0.35rem;
		white-space: nowrap;
	}
	.scale-bar {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 0.5rem;
		margin: 0 0 0.55rem;
	}
	.link-btn {
		border: none;
		background: none;
		padding: 0;
		color: var(--primary);
		cursor: pointer;
		font: inherit;
		font-weight: 500;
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
	.scaled-qty {
		color: var(--primary);
		font-weight: 600;
		white-space: nowrap;
	}
	.steps :global(h3) {
		font-size: 0.98rem;
		margin: 1rem 0 0.35rem;
	}
	.steps :global(li) {
		margin-bottom: 0.5rem;
	}
	.steps :global(p) {
		line-height: 1.5;
	}
	.steps :global(mark.scaled) {
		background: color-mix(in srgb, var(--primary) 14%, transparent);
		color: inherit;
		font-weight: 600;
		padding: 0 0.22rem;
		border-radius: 4px;
	}
	.notes {
		white-space: pre-line;
		line-height: 1.5;
	}
</style>
