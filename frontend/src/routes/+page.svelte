<script lang="ts">
	import { api, qs } from '#lib/api.ts';
	import { addDays, weekLabel, weeksAgo } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import Thumb from '#lib/components/Thumb.svelte';
	import type { PlanEntry, RecipeSummary, Week } from '#lib/types.ts';

	// null = the active week; otherwise the Monday of a week being browsed.
	let viewing = $state<string | null>(null);
	let other = $state<Week | null>(null);
	let ideas = $state<RecipeSummary[]>([]);
	let error = $state('');
	// Open "how many did you prepare?" picker: one entry at a time.
	let cooking = $state<{ recipeId: number; n: number } | null>(null);

	const week = $derived(viewing ? other : activeWeek.week);
	// Side dishes (contorni) and pet recipes are listed apart and never count as human meals.
	const humanEntries = $derived(week?.entries.filter((e) => e.recipe.kind !== 'pet') ?? []);
	const mains = $derived(humanEntries.filter((e) => !e.recipe.is_side));
	const sides = $derived(humanEntries.filter((e) => e.recipe.is_side));
	const petEntries = $derived(week?.entries.filter((e) => e.recipe.kind === 'pet') ?? []);
	const planned = $derived(humanEntries.length);
	// A plan unit is a household meal for human recipes (2 servings) and a day for pet ones.
	const step = $derived(week?.household_servings ?? 2);
	const left = (entries: PlanEntry[]) => entries.reduce((n, e) => n + e.units - e.cooked_units, 0);
	const total = (entries: PlanEntry[]) => entries.reduce((n, e) => n + e.units, 0);
	const meals = $derived(total(mains));
	const mealsLeft = $derived(left(mains));
	const petDays = $derived(total(petEntries));
	const petDaysLeft = $derived(left(petEntries));

	const isPet = (e: PlanEntry) => e.recipe.kind === 'pet';
	const unitLabel = (e: PlanEntry, n: number) =>
		isPet(e) ? (n === 1 ? 'giorno' : 'giorni') : n === 1 ? 'pasto' : 'pasti';

	async function load() {
		try {
			error = '';
			if (viewing) other = await api.get<Week>(`/api/weeks/by-date/${viewing}`);
			else await activeWeek.load();
		} catch {
			error = 'Impossibile caricare la settimana.';
		}
	}

	async function loadIdeas() {
		const list = await api.get<RecipeSummary[]>(`/api/recipes${qs({ sort: 'least_recent_planned' })}`);
		ideas = list.filter((r) => !activeWeek.ids.has(r.id)).slice(0, 8);
	}

	$effect(() => {
		void live.v.week;
		void viewing;
		load();
	});
	$effect(() => {
		void live.v.recipes;
		void activeWeek.week;
		if (!viewing) loadIdeas().catch(() => {});
	});

	function shift(days: number) {
		const base = week?.week_start;
		if (!base) return;
		const target = addDays(base, days);
		viewing = target === activeWeek.week?.week_start ? null : target;
	}

	async function mutate(fn: () => Promise<Week>) {
		const updated = await fn();
		if (viewing) other = updated;
		else activeWeek.week = updated;
	}

	const patch = (recipeId: number, body: { servings?: number; cooked_units?: number }) =>
		mutate(() => api.patch<Week>(`/api/weeks/${week!.id}/recipes/${recipeId}`, body));
	// Planned units can't drop below what is already prepared.
	function setUnits(e: PlanEntry, units: number) {
		if (units < Math.max(1, e.cooked_units)) return;
		patch(e.recipe.id, { servings: isPet(e) ? units : units * step });
	}
	function openCooking(e: PlanEntry) {
		cooking = { recipeId: e.recipe.id, n: 1 };
	}
	async function confirmCooking(e: PlanEntry) {
		if (!cooking) return;
		const n = cooking.n;
		cooking = null;
		await patch(e.recipe.id, { cooked_units: e.cooked_units + n });
	}
	const undoOne = (e: PlanEntry) => patch(e.recipe.id, { cooked_units: e.cooked_units - 1 });
	const remove = (recipeId: number) =>
		mutate(() => api.del<Week>(`/api/weeks/${week!.id}/recipes/${recipeId}`));
	const addIdea = (recipeId: number) => activeWeek.toggle(recipeId);
</script>

{#snippet entryRow(entry: PlanEntry)}
	{@const href = isPet(entry) ? `/pets/${entry.recipe.id}` : `/ricette/${entry.recipe.id}`}
	{@const remaining = entry.units - entry.cooked_units}
	<li class="card" class:done={entry.cooked}>
		<a {href}><Thumb src={entry.recipe.image_url} size={60} icon={isPet(entry) ? '🐾' : undefined} /></a>
		<div class="info">
			<a {href} class="name">{entry.recipe.title}</a>
			<div class="row controls">
				<div class="stepper" aria-label={isPet(entry) ? 'Giorni' : 'Pasti'}>
					<button
						onclick={() => setUnits(entry, entry.units - 1)}
						disabled={entry.units <= Math.max(1, entry.cooked_units)}
						aria-label="Meno {unitLabel(entry, 2)}">−</button
					>
					<span>{entry.units} {unitLabel(entry, entry.units)}</span>
					<button onclick={() => setUnits(entry, entry.units + 1)} aria-label="Più {unitLabel(entry, 2)}">+</button>
				</div>
				{#if remaining > 0}
					<button class="btn small" onclick={() => openCooking(entry)}>✓ Fatto</button>
				{/if}
			</div>
			{#if entry.cooked_units > 0}
				<p class="muted small progress">
					{#if entry.cooked}✓ tutto fatto{:else}{entry.cooked_units} {entry.cooked_units === 1 ? 'fatto' : 'fatti'} ·
						{remaining} da fare{/if}
					<button class="link" onclick={() => undoOne(entry)} aria-label="Annulla un {unitLabel(entry, 1)} fatto">↺ annulla 1</button>
				</p>
			{/if}
			{#if cooking?.recipeId === entry.recipe.id}
				<div class="cook-picker">
					<span class="small">Quanti {unitLabel(entry, 2)} hai preparato?</span>
					<div class="row">
						<div class="stepper">
							<button onclick={() => cooking && (cooking.n = Math.max(1, cooking.n - 1))} disabled={cooking.n <= 1}>−</button>
							<span>{cooking.n}</span>
							<button onclick={() => cooking && (cooking.n = Math.min(remaining, cooking.n + 1))} disabled={cooking.n >= remaining}
								>+</button
							>
						</div>
						<button class="btn primary small" onclick={() => confirmCooking(entry)}>Conferma</button>
						<button class="btn small" onclick={() => (cooking = null)}>Annulla</button>
					</div>
				</div>
			{/if}
		</div>
		<button class="icon-btn" onclick={() => remove(entry.recipe.id)} aria-label="Togli {entry.recipe.title}">✕</button>
	</li>
{/snippet}

<main class="page">
	<header class="spread">
		<button class="icon-btn" onclick={() => shift(-7)} aria-label="Settimana precedente">‹</button>
		<div class="title">
			<h1>{week?.is_active ? 'Questa settimana' : 'Settimana'}</h1>
			{#if week}<p class="muted small">{weekLabel(week.week_start)}</p>{/if}
		</div>
		<button class="icon-btn" onclick={() => shift(7)} aria-label="Settimana successiva">›</button>
	</header>

	{#if error}<p class="banner error">{error}</p>{/if}

	{#if week}
		<section class="summary card">
			<div>
				<strong>{meals}</strong> {meals === 1 ? 'pasto' : 'pasti'}
				{#if mains.length}
					<span class="muted">
						· {mealsLeft} da fare · {mains.length} {mains.length === 1 ? 'ricetta' : 'ricette'}</span
					>
				{/if}
				{#if sides.length}
					<span class="muted"> · {sides.length} {sides.length === 1 ? 'contorno' : 'contorni'}</span>
				{/if}
				{#if petEntries.length}
					<span class="muted"> · 🐾 {petDaysLeft}/{petDays} gg da fare</span>
				{/if}
			</div>
			<a class="btn primary small" href="/spesa">🛒 {week.open_items} da comprare</a>
		</section>

		{#if planned === 0}
			<div class="empty">
				<p>Nessuna ricetta scelta.</p>
				<a class="btn primary" href="/ricette">Scegli dal catalogo</a>
			</div>
		{:else}
			{#if mains.length}
				<ul class="entries">
					{#each mains as entry (entry.recipe.id)}{@render entryRow(entry)}{/each}
				</ul>
			{/if}
			{#if sides.length}
				<h2>Contorni</h2>
				<ul class="entries">
					{#each sides as entry (entry.recipe.id)}{@render entryRow(entry)}{/each}
				</ul>
			{/if}
			<a class="btn" style="width:100%; margin-top:0.75rem" href="/ricette">＋ Aggiungi ricette</a>
		{/if}

		{#if petEntries.length}
			<h2>
				🐾 Pets <span class="muted small">({petDaysLeft} {petDaysLeft === 1 ? 'giorno' : 'giorni'} da fare su {petDays})</span>
			</h2>
			<ul class="entries">
				{#each petEntries as entry (entry.recipe.id)}{@render entryRow(entry)}{/each}
			</ul>
			<a class="btn" style="width:100%; margin-top:0.5rem" href="/pets">＋ Gestisci ricette Pets</a>
		{/if}

		{#if !viewing && ideas.length}
			<h2>Idee: non le fate da un po'</h2>
			<ul class="ideas">
				{#each ideas as r (r.id)}
					<li>
						<a href="/ricette/{r.id}"><Thumb src={r.image_url} size={88} /></a>
						<a href="/ricette/{r.id}" class="small idea-title">{r.title}</a>
						<span class="muted small">{weeksAgo(r.last_planned)}</span>
						<button class="btn small" onclick={() => addIdea(r.id)}>＋</button>
					</li>
				{/each}
			</ul>
		{/if}
	{/if}
</main>

<style>
	.progress {
		margin: 0.3rem 0 0;
	}
	.link {
		border: none;
		background: none;
		padding: 0 0 0 0.4rem;
		color: var(--primary);
		cursor: pointer;
		font: inherit;
	}
	.cook-picker {
		margin-top: 0.5rem;
		padding: 0.5rem;
		border: 1px solid var(--line);
		border-radius: 0.6rem;
		display: flex;
		flex-direction: column;
		gap: 0.4rem;
	}
	header .title {
		text-align: center;
	}
	header p {
		margin: 0.1rem 0 0;
	}
	.summary {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.75rem 1rem;
		margin: 1rem 0;
	}
	.entries,
	.ideas {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.entries li {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.6rem;
		margin-bottom: 0.5rem;
	}
	.entries li.done {
		opacity: 0.6;
	}
	.info {
		flex: 1;
		min-width: 0;
	}
	.name {
		font-weight: 600;
		text-decoration: none;
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.controls {
		margin-top: 0.35rem;
		gap: 1rem;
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
	.ideas {
		display: flex;
		gap: 0.75rem;
		overflow-x: auto;
		padding-bottom: 0.5rem;
		scroll-snap-type: x mandatory;
	}
	.ideas li {
		flex: none;
		width: 96px;
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		scroll-snap-align: start;
	}
	.idea-title {
		text-decoration: none;
		font-weight: 500;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
</style>
