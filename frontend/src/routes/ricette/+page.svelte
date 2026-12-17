<script lang="ts">
	import { api, qs } from '#lib/api.ts';
	import { live } from '#lib/live.svelte.ts';
	import { session } from '#lib/session.svelte.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import RecipeCard from '#lib/components/RecipeCard.svelte';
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

	let timer: ReturnType<typeof setTimeout>;
	$effect(() => {
		const value = q;
		clearTimeout(timer);
		timer = setTimeout(() => (debounced = value), 250);
	});

	$effect(() => {
		void live.v.recipes;
		const params = {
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
		api.get<string[]>('/api/tags').then((t) => (tags = t));
		api.get<RecipeSummary[]>('/api/recipes?status=draft').then((d) => (draftCount = d.length));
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
		<h1>Ricette</h1>
		<div class="row">
			{#if session.has('imports')}<a class="btn small" href="/ricette/importa">🔗 Da link</a>{/if}
			<a class="btn primary small" href="/ricette/nuova">＋ Nuova</a>
		</div>
	</header>

	<div class="filters stack">
		<input type="search" placeholder="Cerca per nome o ingrediente…" bind:value={q} />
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
				{recipes.length} ricett{recipes.length === 1 ? 'a' : 'e'}
				{#if activeWeek.week}· {activeWeek.week.entries.filter((e) => e.recipe.kind !== 'pet').length} in settimana{/if}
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
				<p>Il catalogo è vuoto.</p>
				<a class="btn primary" href="/ricette/nuova">Aggiungi la prima ricetta</a>
			{/if}
		</div>
	{/if}

	<div class="grid">
		{#each recipes as recipe (recipe.id)}
			<RecipeCard {recipe}>
				{#snippet action()}
					{#if recipe.status === 'ready'}
						{@const inWeek = activeWeek.ids.has(recipe.id)}
						<button
							class="add"
							class:in={inWeek}
							onclick={() => activeWeek.toggle(recipe.id)}
							aria-label={inWeek ? `Togli ${recipe.title} dalla settimana` : `Aggiungi ${recipe.title} alla settimana`}
						>
							{inWeek ? '✓' : '＋'}
						</button>
					{/if}
				{/snippet}
			</RecipeCard>
		{/each}
	</div>
</main>

<style>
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
		font-size: 1.2rem;
		cursor: pointer;
	}
	.add.in {
		background: var(--primary);
		color: var(--primary-ink);
	}
</style>
