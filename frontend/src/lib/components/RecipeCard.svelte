<script lang="ts">
	import type { Snippet } from 'svelte';
	import { SOURCE_LABEL, weeksAgo } from '#lib/format.ts';
	import type { RecipeSummary } from '#lib/types.ts';

	let { recipe, action }: { recipe: RecipeSummary; action?: Snippet } = $props();

	const href = $derived(recipe.kind === 'pet' ? `/pets/${recipe.id}` : `/ricette/${recipe.id}`);
</script>

<article class="card">
	<a {href} class="cover">
		{#if recipe.image_url}
			<img src={recipe.image_url} alt="" loading="lazy" />
		{:else}
			<div class="ph" aria-hidden="true">{recipe.kind === 'pet' ? '🐾' : '🍲'}</div>
		{/if}
	</a>
	<div class="body">
		<a {href} class="title">{recipe.title}</a>
		<p class="muted small meta">
			{#if recipe.prep_minutes}{recipe.prep_minutes}′ ·{/if}
			{weeksAgo(recipe.last_planned)}
			{#if recipe.source_type !== 'manual'}· {SOURCE_LABEL[recipe.source_type]}{/if}
		</p>
	</div>
	{#if action}<div class="action">{@render action()}</div>{/if}
</article>

<style>
	article {
		position: relative;
		overflow: hidden;
		display: flex;
		flex-direction: column;
	}
	.cover img,
	.ph {
		display: block;
		width: 100%;
		aspect-ratio: 4 / 3;
		object-fit: cover;
		background: var(--surface-2);
	}
	.ph {
		display: grid;
		place-items: center;
		font-size: 2.5rem;
	}
	.body {
		padding: 0.6rem 0.7rem 0.7rem;
	}
	.title {
		font-weight: 600;
		text-decoration: none;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}
	.meta {
		margin: 0.25rem 0 0;
	}
	.action {
		position: absolute;
		top: 0.5rem;
		right: 0.5rem;
	}
</style>
