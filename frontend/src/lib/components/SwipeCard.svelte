<script lang="ts">
	import type { DinderCard } from '#lib/types.ts';

	interface Props {
		card: DinderCard;
		nextCard?: DinderCard | null;
		busy?: boolean;
		onVote: (liked: boolean) => void;
	}

	let { card, nextCard = null, busy = false, onVote }: Props = $props();

	const SWIPE_THRESHOLD = 90;

	let dx = $state(0);
	let dy = $state(0);
	let dragging = $state(false);
	let flying: 'left' | 'right' | null = $state(null);
	let showIngredients = $state(false);
	let startX = 0;
	let startY = 0;
	let pointerId: number | null = null;

	// Reset local gesture state whenever the front card changes.
	$effect(() => {
		void card.recipe.id;
		dx = 0;
		dy = 0;
		dragging = false;
		flying = null;
		showIngredients = false;
		pointerId = null;
	});

	const likeOpacity = $derived(Math.min(1, Math.max(0, (dx - 20) / 80)));
	const nopeOpacity = $derived(Math.min(1, Math.max(0, (-dx - 20) / 80)));

	export function triggerSwipe(liked: boolean) {
		if (busy || flying) return;
		flying = liked ? 'right' : 'left';
		dx = liked ? 420 : -420;
		dy = 18;
		setTimeout(() => {
			onVote(liked);
		}, 190);
	}

	function onPointerDown(e: PointerEvent) {
		if (busy || flying || showIngredients) return;
		if ((e.target as HTMLElement)?.closest('button, a')) return;
		pointerId = e.pointerId;
		startX = e.clientX;
		startY = e.clientY;
		dragging = true;
		(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
	}

	function onPointerMove(e: PointerEvent) {
		if (!dragging || e.pointerId !== pointerId) return;
		dx = e.clientX - startX;
		dy = (e.clientY - startY) * 0.25;
	}

	function onPointerEnd(e: PointerEvent) {
		if (!dragging || e.pointerId !== pointerId) return;
		dragging = false;
		pointerId = null;
		if (dx > SWIPE_THRESHOLD) {
			triggerSwipe(true);
		} else if (dx < -SWIPE_THRESHOLD) {
			triggerSwipe(false);
		} else {
			dx = 0;
			dy = 0;
		}
	}

	const transformStyle = $derived(
		`translate3d(${dx}px, ${dy}px, 0) rotate(${dx / 18}deg)`
	);
</script>

<div class="deck">
	{#if nextCard}
		<div class="swipe-card card behind" aria-hidden="true">
			<div class="hero">
				{#if nextCard.recipe.image_url}
					<img src={nextCard.recipe.image_url} alt="" draggable="false" />
				{:else}
					<span class="placeholder">{nextCard.recipe.is_side ? '🥗' : '🍽️'}</span>
				{/if}
			</div>
			<div class="body">
				<h2>{nextCard.recipe.title}</h2>
			</div>
		</div>
	{/if}

	<article
		class="swipe-card card front"
		class:dragging
		class:flying={flying !== null}
		style:transform={transformStyle}
		onpointerdown={onPointerDown}
		onpointermove={onPointerMove}
		onpointerup={onPointerEnd}
		onpointercancel={onPointerEnd}
	>
		<div class="hero">
			{#if card.recipe.image_url}
				<img src={card.recipe.image_url} alt={card.recipe.title} draggable="false" />
			{:else}
				<span class="placeholder" aria-hidden="true">{card.recipe.is_side ? '🥗' : '🍽️'}</span>
			{/if}

			{#if likeOpacity > 0.02 || flying === 'right'}
				<span class="stamp like" style:opacity={flying === 'right' ? 1 : likeOpacity}>SÌ ♥</span>
			{/if}
			{#if nopeOpacity > 0.02 || flying === 'left'}
				<span class="stamp nope" style:opacity={flying === 'left' ? 1 : nopeOpacity}>NOPE ✕</span>
			{/if}

			<span class="badge-kind">
				{card.recipe.is_side ? '🥗 Contorno' : '🍽️ Piatto principale'}
			</span>
		</div>

		<div class="body">
			<h2>{card.recipe.title}</h2>
			<p class="meta muted small">
				<span>👥 {card.servings} pers.</span>
				{#if card.recipe.prep_minutes}
					<span>· ⏱ {card.recipe.prep_minutes} min</span>
				{/if}
			</p>

			{#if card.recipe.tags.length}
				<div class="tags">
					{#each card.recipe.tags as tag (tag)}
						<span class="tag">{tag}</span>
					{/each}
				</div>
			{/if}

			{#if card.ingredients.length}
				<button
					type="button"
					class="ing-toggle"
					aria-expanded={showIngredients}
					onclick={() => (showIngredients = !showIngredients)}
				>
					<span>Ingredienti ({card.ingredients.length})</span>
					<span>{showIngredients ? '▲' : '▼'}</span>
				</button>
			{/if}
		</div>

		{#if showIngredients}
			<div class="ing-sheet">
				<div class="spread">
					<strong>Ingredienti ({card.servings} pers.)</strong>
					<button type="button" class="icon-btn" onclick={() => (showIngredients = false)} aria-label="Chiudi ingredienti">
						✕
					</button>
				</div>
				<ul>
					{#each card.ingredients as line, i (i)}
						<li>{line}</li>
					{/each}
				</ul>
			</div>
		{/if}
	</article>
</div>

<style>
	.deck {
		position: relative;
		width: 100%;
		max-width: 420px;
		height: 440px;
		margin: 0 auto;
		user-select: none;
	}
	.swipe-card {
		position: absolute;
		inset: 0;
		display: flex;
		flex-direction: column;
		overflow: hidden;
		border-radius: 20px;
	}
	.behind {
		transform: scale(0.95) translateY(12px);
		opacity: 0.65;
		pointer-events: none;
	}
	.front {
		touch-action: none;
		cursor: grab;
		transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.2s ease;
	}
	.front.dragging {
		cursor: grabbing;
		transition: none;
	}
	.front.flying {
		opacity: 0;
		pointer-events: none;
	}
	.hero {
		position: relative;
		flex: 1;
		min-height: 220px;
		background: var(--surface-2);
		display: grid;
		place-items: center;
		overflow: hidden;
	}
	.hero img {
		width: 100%;
		height: 100%;
		object-fit: cover;
		pointer-events: none;
	}
	.placeholder {
		font-size: 4rem;
		opacity: 0.55;
	}
	.badge-kind {
		position: absolute;
		bottom: 0.7rem;
		left: 0.7rem;
		padding: 0.22rem 0.65rem;
		border-radius: 999px;
		background: rgb(26 25 22 / 0.72);
		color: #fff;
		font-size: 0.78rem;
		font-weight: 600;
		backdrop-filter: blur(4px);
	}
	.stamp {
		position: absolute;
		top: 1rem;
		padding: 0.3rem 0.75rem;
		border-radius: 10px;
		font-size: 1.25rem;
		font-weight: 800;
		letter-spacing: 0.06em;
		border: 3px solid currentColor;
		background: rgb(255 255 255 / 0.85);
		pointer-events: none;
	}
	.stamp.like {
		left: 1rem;
		color: var(--primary);
		transform: rotate(-10deg);
	}
	.stamp.nope {
		right: 1rem;
		color: var(--danger);
		transform: rotate(10deg);
	}
	.body {
		padding: 0.9rem 1rem 1rem;
		display: flex;
		flex-direction: column;
		gap: 0.45rem;
	}
	.body h2 {
		margin: 0;
		font-size: 1.25rem;
		line-height: 1.25;
	}
	.meta {
		margin: 0;
		display: flex;
		gap: 0.4rem;
		flex-wrap: wrap;
	}
	.tags {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
	}
	.tag {
		font-size: 0.78rem;
		padding: 0.15rem 0.55rem;
		border-radius: 999px;
		background: var(--surface-2);
		color: var(--muted);
	}
	.ing-toggle {
		margin-top: 0.2rem;
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.45rem 0.75rem;
		border-radius: 10px;
		border: 1px solid var(--line);
		background: var(--surface-2);
		font-size: 0.85rem;
		font-weight: 500;
		cursor: pointer;
	}
	.ing-sheet {
		position: absolute;
		inset: 0;
		background: var(--surface);
		padding: 1rem;
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		overflow-y: auto;
		touch-action: pan-y;
	}
	.ing-sheet ul {
		margin: 0;
		padding-left: 1.2rem;
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
		font-size: 0.95rem;
	}
</style>
