<script lang="ts">
	import { api, qs } from '#lib/api.ts';
	import { weekLabel, weeksAgo } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import Thumb from '#lib/components/Thumb.svelte';
	import type { PlanEntry, RecipeSummary, Week } from '#lib/types.ts';

	let ideas = $state<RecipeSummary[]>([]);
	let error = $state('');
	// Open "how many did you prepare?" picker: one entry at a time.
	let cooking = $state<{ recipeId: number; n: number } | null>(null);
	let confirmClose = $state(false);
	let closing = $state(false);

	const week = $derived(activeWeek.week);
	// Side dishes (contorni) and pet recipes are listed apart and never count as human meals.
	const humanEntries = $derived(week?.entries.filter((e) => e.recipe.kind !== 'pet') ?? []);
	const mains = $derived(humanEntries.filter((e) => !e.recipe.is_side));
	const sides = $derived(humanEntries.filter((e) => e.recipe.is_side));
	const petEntries = $derived(week?.entries.filter((e) => e.recipe.kind === 'pet') ?? []);
	const planned = $derived(humanEntries.length);
	// A plan unit is a household meal for human recipes (2 servings) and a day for pet ones.
	const remainingMains = $derived(mains.filter((e) => !e.cooked).length);
	const remainingSides = $derived(sides.filter((e) => !e.cooked).length);
	const remainingPets = $derived(petEntries.filter((e) => !e.cooked).length);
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
			await activeWeek.load();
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
		load();
	});
	$effect(() => {
		void live.v.recipes;
		void activeWeek.week;
		loadIdeas().catch(() => {});
	});

	async function mutate(fn: () => Promise<Week>) {
		activeWeek.week = await fn();
	}

	async function closeWeek() {
		closing = true;
		error = '';
		try {
			await activeWeek.close();
			confirmClose = false;
		} catch {
			error = 'Impossibile concludere la settimana.';
		} finally {
			closing = false;
		}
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
		<div>
			<h1>Questa settimana</h1>
			{#if week}<p class="muted small">{weekLabel(week.week_start, week.closed_at)}</p>{/if}
		</div>
		{#if week}
			<button class="btn small" onclick={() => (confirmClose = true)}>Concludi settimana</button>
		{/if}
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

		<a class="dinder-cta card" href="/dinder">
			<span class="dinder-icon" aria-hidden="true">🔥</span>
			<div class="dinder-copy">
				<strong>Dinder · Cosa cuciniamo oggi?</strong>
				<span class="muted small">
					{#if remainingMains > 0}
						{remainingMains} {remainingMains === 1 ? 'ricetta' : 'ricette'}{#if remainingSides > 0} e {remainingSides} {remainingSides === 1 ? 'contorno' : 'contorni'}{/if} da scegliere per pranzo o cena
					{:else}
						Apri per vedere i match di oggi o fare swipe
					{/if}
				</span>
			</div>
			<span class="dinder-arrow" aria-hidden="true">›</span>
		</a>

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

		{#if ideas.length}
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

{#if confirmClose && week}
	<div class="modal-backdrop" role="presentation" onclick={() => !closing && (confirmClose = false)}>
		<div
			class="modal card stack"
			role="dialog"
			aria-modal="true"
			aria-labelledby="close-week-title"
			tabindex="-1"
			onclick={(e) => e.stopPropagation()}
			onkeydown={(e) => e.key === 'Escape' && !closing && (confirmClose = false)}
		>
			<h2 id="close-week-title" style="margin:0">Concludi questa settimana?</h2>
			<p class="small muted" style="margin:0">
				Il ciclo aperto <strong>{weekLabel(week.week_start, week.closed_at)}</strong> verrà archiviato nello storico e
				ripartirete da una nuova settimana pulita (con i soli prodotti ricorrenti "Sempre").
			</p>
			<ul class="close-summary small">
				<li>{remainingMains} {remainingMains === 1 ? 'ricetta principale' : 'ricette principali'} da fare</li>
				{#if remainingSides > 0}
					<li>{remainingSides} {remainingSides === 1 ? 'contorno' : 'contorni'} da fare</li>
				{/if}
				{#if remainingPets > 0}
					<li>{remainingPets} {remainingPets === 1 ? 'ricetta Pets' : 'ricette Pets'} da fare</li>
				{/if}
				<li>{week.open_items} {week.open_items === 1 ? 'prodotto ancora da comprare' : 'prodotti ancora da comprare'} in spesa</li>
			</ul>
			<div class="row" style="justify-content:flex-end">
				<button class="btn" disabled={closing} onclick={() => (confirmClose = false)}>Annulla</button>
				<button class="btn primary" disabled={closing} onclick={closeWeek}>
					{closing ? 'Chiusura…' : 'Concludi e inizia nuova'}
				</button>
			</div>
		</div>
	</div>
{/if}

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
	header p {
		margin: 0.1rem 0 0;
	}
	.summary {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		padding: 0.75rem 1rem;
		margin: 1rem 0 0.75rem;
	}
	.dinder-cta {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.8rem 1rem;
		margin: 0 0 1rem;
		text-decoration: none;
		border-color: color-mix(in srgb, var(--accent) 55%, var(--line));
		background: linear-gradient(
			135deg,
			color-mix(in srgb, var(--accent) 16%, var(--surface)),
			var(--surface)
		);
	}
	.dinder-icon {
		font-size: 1.6rem;
		line-height: 1;
	}
	.dinder-copy {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
	}
	.dinder-arrow {
		font-size: 1.5rem;
		color: var(--muted);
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
	.modal-backdrop {
		position: fixed;
		inset: 0;
		z-index: 40;
		background: rgb(0 0 0 / 0.45);
		display: grid;
		place-items: center;
		padding: 1rem;
	}
	.modal {
		width: min(100%, 420px);
		padding: 1.25rem;
	}
	.close-summary {
		margin: 0;
		padding-left: 1.25rem;
		color: var(--text);
	}
	.close-summary li + li {
		margin-top: 0.25rem;
	}
</style>
