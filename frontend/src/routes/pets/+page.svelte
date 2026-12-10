<script lang="ts">
	import { api, qs } from '#lib/api.ts';
	import { live } from '#lib/live.svelte.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import RecipeCard from '#lib/components/RecipeCard.svelte';
	import Thumb from '#lib/components/Thumb.svelte';
	import type { RecipeSummary } from '#lib/types.ts';

	let q = $state('');
	let debounced = $state('');
	let tags = $state<string[]>([]);
	let selectedTags = $state<string[]>([]);
	let stale = $state(false);
	let sort = $state<'recent' | 'title' | 'least_recent_planned'>('recent');
	let drafts = $state(false);
	let recipes = $state<RecipeSummary[]>([]);
	let draftCount = $state(0);
	let loading = $state(true);

	const petEntries = $derived(activeWeek.week?.entries.filter((e) => e.recipe.kind === 'pet') ?? []);
	const totalDays = $derived(petEntries.reduce((sum, e) => sum + e.servings, 0));

	let timer: ReturnType<typeof setTimeout>;
	$effect(() => {
		const value = q;
		clearTimeout(timer);
		timer = setTimeout(() => (debounced = value), 250);
	});

	$effect(() => {
		void live.v.recipes;
		const params = {
			kind: 'pet',
			q: debounced,
			tag: selectedTags,
			not_planned_weeks: stale ? 4 : null,
			sort,
			status: drafts ? 'draft' : 'ready'
		};
		loading = true;
		api
			.get<RecipeSummary[]>(`/api/recipes${qs(params)}`)
			.then((r) => (recipes = r))
			.finally(() => (loading = false));
	});

	$effect(() => {
		void live.v.recipes;
		api.get<string[]>('/api/tags?kind=pet').then((t) => (tags = t));
		api.get<RecipeSummary[]>('/api/recipes?kind=pet&status=draft').then((d) => (draftCount = d.length));
	});

	$effect(() => {
		void live.v.week;
		activeWeek.load();
	});

	function toggleTag(tag: string) {
		selectedTags = selectedTags.includes(tag) ? selectedTags.filter((t) => t !== tag) : [...selectedTags, tag];
	}
</script>

<main class="page">
	<header class="spread">
		<h1>Pets</h1>
		<a class="btn primary small" href="/pets/nuova">＋ Nuova</a>
	</header>

	{#if petEntries.length}
		<section class="planned">
			<div class="summary card">
				<div>
					<strong>{totalDays}</strong> {totalDays === 1 ? 'giorno' : 'giorni'} in settimana
					<span class="muted"> · {petEntries.length} {petEntries.length === 1 ? 'ricetta' : 'ricette'}</span>
				</div>
				<a class="btn primary small" href="/spesa">🛒 Spesa</a>
			</div>
			<ul class="entries">
				{#each petEntries as entry (entry.recipe.id)}
					<li class="card">
						<a href="/pets/{entry.recipe.id}"><Thumb src={entry.recipe.image_url} size={52} icon="🐾" /></a>
						<div class="info">
							<a href="/pets/{entry.recipe.id}" class="name">{entry.recipe.title}</a>
							<div class="stepper" aria-label="Giorni per {entry.recipe.title}">
								<button
									onclick={() => activeWeek.setServings(entry.recipe.id, entry.servings - 1)}
									disabled={entry.servings <= 1}
									aria-label="Meno giorni"
								>
									−
								</button>
								<span>{entry.servings} {entry.servings === 1 ? 'giorno' : 'giorni'}</span>
								<button
									onclick={() => activeWeek.setServings(entry.recipe.id, entry.servings + 1)}
									aria-label="Più giorni"
								>
									+
								</button>
							</div>
						</div>
						<button
							class="icon-btn"
							onclick={() => activeWeek.toggle(entry.recipe.id)}
							aria-label="Togli {entry.recipe.title}"
						>
							✕
						</button>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	<div class="filters stack">
		<input type="search" placeholder="Cerca ricetta Pets o ingrediente…" bind:value={q} />
		<div class="chips">
			<button class="chip" class:on={stale} onclick={() => (stale = !stale)}>Non fatte da 4+ sett.</button>
			{#if draftCount}
				<button class="chip" class:on={drafts} onclick={() => (drafts = !drafts)}>Da rivedere ({draftCount})</button>
			{/if}
			{#each tags as tag (tag)}
				<button class="chip" class:on={selectedTags.includes(tag)} onclick={() => toggleTag(tag)}>#{tag}</button>
			{/each}
		</div>
		<div class="spread small">
			<span class="muted">
				{recipes.length} ricett{recipes.length === 1 ? 'a' : 'e'} · dosi per 1 giorno
			</span>
			<select bind:value={sort} aria-label="Ordina" class="sort">
				<option value="recent">Più recenti</option>
				<option value="title">A–Z</option>
				<option value="least_recent_planned">Da più tempo non fatte</option>
			</select>
		</div>
	</div>

	{#if !loading && recipes.length === 0}
		<div class="empty">
			{#if q || selectedTags.length || stale}
				Nessuna ricetta trovata.
			{:else}
				<p>Nessuna ricetta Pets ancora salvata.</p>
				<a class="btn primary" href="/pets/nuova">Aggiungi la prima ricetta</a>
			{/if}
		</div>
	{/if}

	<div class="grid">
		{#each recipes as recipe (recipe.id)}
			<RecipeCard {recipe}>
				{#snippet action()}
					{#if recipe.status === 'ready'}
						{@const planned = activeWeek.entriesById.get(recipe.id)}
						<button
							class="add"
							class:in={Boolean(planned)}
							onclick={() => activeWeek.toggle(recipe.id)}
							aria-label={planned ? `Togli ${recipe.title} dalla settimana` : `Aggiungi ${recipe.title} alla settimana`}
						>
							{planned ? `${planned.servings}g` : '＋'}
						</button>
					{/if}
				{/snippet}
			</RecipeCard>
		{/each}
	</div>
</main>

<style>
	.planned {
		margin-top: 1rem;
	}
	.summary {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.65rem 0.9rem;
		margin-bottom: 0.5rem;
	}
	.entries {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.entries li {
		display: flex;
		align-items: center;
		gap: 0.7rem;
		padding: 0.5rem 0.6rem;
		margin-bottom: 0.45rem;
	}
	.info {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0.3rem;
	}
	.name {
		font-weight: 600;
		text-decoration: none;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.stepper {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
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
	.filters {
		margin: 1rem 0;
	}
	.chips {
		display: flex;
		gap: 0.4rem;
		overflow-x: auto;
		padding-bottom: 0.25rem;
	}
	.sort {
		width: auto;
		padding: 0.3rem 0.5rem;
		font-size: 0.9rem;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
		gap: 0.75rem;
	}
	.add {
		width: 40px;
		height: 40px;
		border-radius: 50%;
		border: none;
		background: var(--surface);
		box-shadow: var(--shadow);
		font-size: 1rem;
		font-weight: 600;
		cursor: pointer;
	}
	.add.in {
		background: var(--primary);
		color: var(--primary-ink);
	}
</style>
