<script lang="ts">
	import { api } from '#lib/api.ts';
	import { dayLabel } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import SwipeCard from '#lib/components/SwipeCard.svelte';
	import Thumb from '#lib/components/Thumb.svelte';
	import type { DinderCard, DinderSlot, DinderToday, MealSlot } from '#lib/types.ts';

	let data = $state<DinderToday | null>(null);
	let selected = $state<MealSlot | null>(null);
	let busy = $state(false);
	let error = $state('');
	let cardRef = $state<SwipeCard | undefined>(undefined);

	const slot = $derived<DinderSlot | null>(data && selected ? data[selected] : null);
	const deck = $derived<DinderCard[]>(
		slot
			? slot.current_round === 'mains'
				? slot.remaining_mains
				: slot.current_round === 'sides'
					? slot.remaining_sides
					: []
			: []
	);
	const currentCard = $derived(deck[0] ?? null);
	const nextCard = $derived(
		deck[1] ?? (slot?.current_round === 'mains' ? (slot.remaining_sides[0] ?? null) : null)
	);
	const isFirstSide = $derived(
		slot !== null &&
			slot.current_round === 'sides' &&
			slot.total_mains > 0 &&
			slot.remaining_sides.length === slot.total_sides
	);

	async function load() {
		try {
			error = '';
			data = await api.get<DinderToday>('/api/dinder/today');
		} catch {
			error = 'Impossibile caricare Dinder.';
		}
	}

	$effect(() => {
		void live.v.dinder;
		void live.v.week;
		load();
	});

	async function handleVote(liked: boolean) {
		if (!selected || !currentCard || busy) return;
		busy = true;
		error = '';
		try {
			data = await api.post<DinderToday>(`/api/dinder/today/${selected}/votes`, {
				recipe_id: currentCard.recipe.id,
				liked
			});
		} catch {
			error = 'Impossibile salvare lo swipe.';
			await load();
		} finally {
			busy = false;
		}
	}

	async function undo() {
		if (!selected || !slot?.can_undo || busy) return;
		busy = true;
		error = '';
		try {
			data = await api.del<DinderToday>(`/api/dinder/today/${selected}/votes/last`);
		} catch {
			error = 'Impossibile annullare lo swipe.';
			await load();
		} finally {
			busy = false;
		}
	}

	async function resetSlot(scope: 'me' | 'all') {
		if (!selected || busy) return;
		if (
			scope === 'all' &&
			slot?.results_ready &&
			!confirm('Azzerare gli swipe di entrambi per questo pasto e rivotare da capo?')
		) {
			return;
		}
		busy = true;
		error = '';
		try {
			data = await api.post<DinderToday>(`/api/dinder/today/${selected}/reset`, { scope });
		} catch {
			error = 'Impossibile resettare la sessione.';
			await load();
		} finally {
			busy = false;
		}
	}

	async function toggleCooked(card: DinderCard) {
		if (!data || busy) return;
		busy = true;
		error = '';
		try {
			const nextUnits = card.cooked ? Math.max(0, card.cooked_units - 1) : card.cooked_units + 1;
			await api.patch(`/api/weeks/${data.week_id}/recipes/${card.recipe.id}`, {
				cooked_units: nextUnits
			});
			await load();
		} catch {
			error = 'Impossibile aggiornare la ricetta.';
		} finally {
			busy = false;
		}
	}

	function slotStatus(s: DinderSlot): { text: string; tone: 'match' | 'wait' | 'progress' | 'idle' } {
		if (s.results_ready) {
			const mains = s.matched_mains?.length ?? 0;
			const sides = s.matched_sides?.length ?? 0;
			if (mains > 0) {
				const extra = sides > 0 ? ` + ${sides} ${sides === 1 ? 'contorno' : 'contorni'}` : '';
				return { text: `🔥 ${mains} match${extra}`, tone: 'match' };
			}
			if (sides > 0) {
				return { text: `🥗 ${sides} ${sides === 1 ? 'contorno' : 'contorni'} in comune`, tone: 'match' };
			}
			return { text: 'Nessun match', tone: 'idle' };
		}
		if (s.my_completed) {
			if (!s.household_ready) return { text: 'In attesa di un secondo membro', tone: 'wait' };
			return { text: `⏳ In attesa di ${s.waiting_for.join(', ')}`, tone: 'wait' };
		}
		if (s.total_count === 0) return { text: 'Nessuna ricetta rimasta', tone: 'idle' };
		if (s.voted_count > 0) return { text: `In corso · ${s.voted_count}/${s.total_count}`, tone: 'progress' };
		const parts = [`${s.total_mains} ${s.total_mains === 1 ? 'piatto' : 'piatti'}`];
		if (s.total_sides > 0) parts.push(`${s.total_sides} ${s.total_sides === 1 ? 'contorno' : 'contorni'}`);
		return { text: `Inizia · ${parts.join(' + ')}`, tone: 'idle' };
	}

	function slotName(m: MealSlot): string {
		return m === 'lunch' ? 'Pranzo' : 'Cena';
	}

	function onKeydown(e: KeyboardEvent) {
		if (!currentCard || busy) return;
		if (e.key === 'ArrowLeft') {
			e.preventDefault();
			cardRef?.triggerSwipe(false);
		} else if (e.key === 'ArrowRight') {
			e.preventDefault();
			cardRef?.triggerSwipe(true);
		} else if ((e.key === 'Backspace' || e.key === 'z') && slot?.can_undo) {
			e.preventDefault();
			undo();
		}
	}
</script>

<svelte:window onkeydown={onKeydown} />

{#snippet matchRow(card: DinderCard)}
	<li class="match-item card" class:cooked={card.cooked}>
		<a href="/ricette/{card.recipe.id}">
			<Thumb src={card.recipe.image_url} size={64} icon={card.recipe.is_side ? '🥗' : '🍽️'} />
		</a>
		<div class="match-info">
			<a href="/ricette/{card.recipe.id}" class="match-title">{card.recipe.title}</a>
			<p class="muted small" style="margin:0.15rem 0 0">
				{card.servings} pers.{card.recipe.prep_minutes ? ` · ${card.recipe.prep_minutes} min` : ''}{#if card.units > 1} · {card.cooked_units}/{card.units} fatti{/if}
			</p>
		</div>
		<button
			class="btn small"
			class:primary={!card.cooked}
			disabled={busy}
			onclick={() => toggleCooked(card)}
		>
			{card.cooked ? '✓ Fatta' : 'Cuciniamo questa'}
		</button>
	</li>
{/snippet}

<main class="page">
	<header class="spread">
		<div>
			<a href="/" class="back small muted">‹ Settimana</a>
			<h1>🔥 Dinder</h1>
			{#if data}<p class="muted small" style="margin:0.1rem 0 0">{dayLabel(data.day)}</p>{/if}
		</div>
		{#if selected}
			<button class="btn small" onclick={() => (selected = null)}>Cambia pasto</button>
		{/if}
	</header>

	{#if error}<p class="banner error" style="margin-top:0.75rem">{error}</p>{/if}

	{#if data && !selected}
		<p class="muted small" style="margin:1rem 0 0.75rem">
			Scegli il pasto di oggi e fai swipe sulle ricette rimaste della settimana. I match compaiono solo quando
			entrambi avete finito.
		</p>
		<div class="slot-grid">
			{#each (['lunch', 'dinner'] as MealSlot[]) as m (m)}
				{@const info = slotStatus(data[m])}
				<button class="slot-card card" onclick={() => (selected = m)}>
					<span class="slot-emoji" aria-hidden="true">{m === 'lunch' ? '☀️' : '🌙'}</span>
					<div class="slot-copy">
						<strong>{slotName(m)}</strong>
						<span class="status-pill {info.tone}">{info.text}</span>
					</div>
					<span class="slot-arrow" aria-hidden="true">›</span>
				</button>
			{/each}
		</div>
	{:else if data && selected && slot}
		<div class="slot-tabs" role="tablist" aria-label="Pasto di oggi">
			{#each (['lunch', 'dinner'] as MealSlot[]) as m (m)}
				<button
					role="tab"
					aria-selected={selected === m}
					class:active={selected === m}
					onclick={() => (selected = m)}
				>
					{m === 'lunch' ? '☀️ Pranzo' : '🌙 Cena'}
				</button>
			{/each}
		</div>

		{#if slot.results_ready}
			{@const mains = slot.matched_mains ?? []}
			{@const sides = slot.matched_sides ?? []}
			{#if mains.length === 0 && sides.length === 0}
				<section class="state-box card stack">
					<span class="big-emoji" aria-hidden="true">🤷</span>
					<h2 style="margin:0">Nessun match per {slotName(selected).toLowerCase()}</h2>
					<p class="muted small" style="margin:0">
						Nessuna ricetta in comune stavolta — i singoli swipe restano segreti.
					</p>
					<button class="btn primary" disabled={busy} onclick={() => resetSlot('all')}>
						🔄 Rifai sessione
					</button>
				</section>
			{:else}
				<section class="results stack">
					<div class="match-banner card">
						<strong>🎉 Match per {slotName(selected).toLowerCase()}!</strong>
						<span class="muted small">Scegliete cosa preparare: "Cuciniamo questa" la segna fatta nella settimana.</span>
					</div>

					{#if mains.length > 0}
						<h2>🍽️ Piatti principali ({mains.length})</h2>
						<ul class="match-list">
							{#each mains as card (card.recipe.id)}{@render matchRow(card)}{/each}
						</ul>
					{:else}
						<p class="banner">Nessun piatto principale in comune, ma avete matchato dei contorni!</p>
					{/if}

					{#if sides.length > 0}
						<h2>🥗 Contorni ({sides.length})</h2>
						<ul class="match-list">
							{#each sides as card (card.recipe.id)}{@render matchRow(card)}{/each}
						</ul>
					{/if}

					<button class="btn" style="width:100%" disabled={busy} onclick={() => resetSlot('all')}>
						🔄 Rifai sessione
					</button>
				</section>
			{/if}
		{:else if slot.my_completed}
			<section class="state-box card stack">
				<span class="big-emoji" aria-hidden="true">⏳</span>
				{#if !slot.household_ready}
					<h2 style="margin:0">Swipe completati!</h2>
					<p class="muted small" style="margin:0">
						Al momento c'è un solo account registrato nell'app. Quando sarà presente anche l'altro membro, i match
						compariranno qui.
					</p>
				{:else}
					<h2 style="margin:0">In attesa di {slot.waiting_for.join(', ')}</h2>
					<p class="muted small" style="margin:0">
						I tuoi swipe per {slotName(selected).toLowerCase()} sono salvati. Appena anche {slot.waiting_for.join(', ')}
						finisce, i match appariranno qui in tempo reale.
					</p>
				{/if}
				<div class="row" style="justify-content:center; flex-wrap:wrap">
					{#if slot.can_undo}
						<button class="btn" disabled={busy} onclick={undo}>↩ Annulla ultimo swipe</button>
					{/if}
					<button class="btn" disabled={busy} onclick={() => resetSlot('me')}>🔄 Rifai i miei swipe</button>
				</div>
			</section>
		{:else if slot.total_count === 0}
			<section class="state-box card stack">
				<span class="big-emoji" aria-hidden="true">🧺</span>
				<h2 style="margin:0">Nessuna ricetta rimasta</h2>
				<p class="muted small" style="margin:0">
					Tutte le ricette della settimana sono già state cucinate oppure il piano è ancora vuoto.
				</p>
				<a class="btn primary" href="/ricette">Scegli dal catalogo</a>
			</section>
		{:else if currentCard}
			<section class="swipe-stage">
				<div class="progress-head spread">
					<span class="round-pill">
						{slot.current_round === 'mains' ? '🍽️ Piatti principali' : '🥗 Contorni'}
					</span>
					<span class="muted small">{slot.voted_count + 1} / {slot.total_count}</span>
				</div>
				<div class="progress-bar" aria-hidden="true">
					<div style:width="{Math.round((slot.voted_count / slot.total_count) * 100)}%"></div>
				</div>

				{#if isFirstSide}
					<p class="banner round-note">Piatti principali finiti! Ora fai swipe sui contorni della settimana.</p>
				{/if}

				<SwipeCard bind:this={cardRef} card={currentCard} {nextCard} {busy} onVote={handleVote} />

				<div class="controls">
					<button
						class="circle undo"
						disabled={!slot.can_undo || busy}
						onclick={undo}
						aria-label="Annulla ultimo swipe"
						title="Annulla ultimo swipe"
					>
						↩
					</button>
					<button
						class="circle nope"
						disabled={busy}
						onclick={() => cardRef?.triggerSwipe(false)}
						aria-label="Scarta"
						title="Scarta"
					>
						✕
					</button>
					<button
						class="circle like"
						disabled={busy}
						onclick={() => cardRef?.triggerSwipe(true)}
						aria-label="Mi va"
						title="Mi va"
					>
						♥
					</button>
					<span class="spacer" aria-hidden="true"></span>
				</div>
			</section>
		{/if}
	{/if}
</main>

<style>
	.back {
		display: inline-block;
		text-decoration: none;
		margin-bottom: 0.15rem;
	}
	.slot-grid {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.slot-card {
		display: flex;
		align-items: center;
		gap: 0.9rem;
		padding: 1.1rem 1rem;
		width: 100%;
		text-align: left;
		cursor: pointer;
	}
	.slot-emoji {
		font-size: 2rem;
		line-height: 1;
	}
	.slot-copy {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0.3rem;
		align-items: flex-start;
	}
	.slot-copy strong {
		font-size: 1.15rem;
	}
	.slot-arrow {
		font-size: 1.5rem;
		color: var(--muted);
	}
	.status-pill {
		font-size: 0.82rem;
		padding: 0.18rem 0.6rem;
		border-radius: 999px;
		background: var(--surface-2);
		color: var(--muted);
	}
	.status-pill.match {
		background: color-mix(in srgb, var(--primary) 18%, var(--surface));
		color: var(--primary);
		font-weight: 600;
	}
	.status-pill.wait {
		background: color-mix(in srgb, var(--accent) 22%, var(--surface));
		color: var(--text);
		font-weight: 500;
	}
	.status-pill.progress {
		color: var(--text);
		font-weight: 500;
	}
	.slot-tabs {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 0.4rem;
		margin: 0.9rem 0 1rem;
		padding: 0.25rem;
		border-radius: 999px;
		background: var(--surface-2);
	}
	.slot-tabs button {
		border: none;
		background: transparent;
		border-radius: 999px;
		padding: 0.5rem 0.75rem;
		font-weight: 600;
		cursor: pointer;
		color: var(--muted);
	}
	.slot-tabs button.active {
		background: var(--surface);
		color: var(--text);
		box-shadow: var(--shadow);
	}
	.swipe-stage {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.round-pill {
		font-size: 0.85rem;
		font-weight: 600;
	}
	.progress-bar {
		height: 6px;
		border-radius: 999px;
		background: var(--surface-2);
		overflow: hidden;
	}
	.progress-bar > div {
		height: 100%;
		background: var(--primary);
		transition: width 0.2s ease;
	}
	.round-note {
		margin: 0;
		text-align: center;
	}
	.controls {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 1.25rem;
		margin-top: 0.35rem;
	}
	.circle {
		display: grid;
		place-items: center;
		border-radius: 50%;
		border: 2px solid var(--line);
		background: var(--surface);
		box-shadow: var(--shadow);
		cursor: pointer;
		transition: transform 0.12s ease;
	}
	.circle:active:not(:disabled) {
		transform: scale(0.92);
	}
	.circle:disabled {
		opacity: 0.35;
		cursor: default;
	}
	.circle.undo {
		width: 44px;
		height: 44px;
		font-size: 1.15rem;
		color: var(--muted);
	}
	.circle.nope {
		width: 62px;
		height: 62px;
		font-size: 1.65rem;
		color: var(--danger);
		border-color: color-mix(in srgb, var(--danger) 45%, var(--line));
	}
	.circle.like {
		width: 62px;
		height: 62px;
		font-size: 1.7rem;
		color: var(--primary);
		border-color: color-mix(in srgb, var(--primary) 50%, var(--line));
	}
	.spacer {
		width: 44px;
	}
	.state-box {
		padding: 2rem 1.25rem;
		text-align: center;
		display: flex;
		flex-direction: column;
		align-items: center;
	}
	.big-emoji {
		font-size: 2.75rem;
		line-height: 1;
	}
	.match-banner {
		padding: 0.9rem 1rem;
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
		border-color: color-mix(in srgb, var(--primary) 45%, var(--line));
		background: color-mix(in srgb, var(--primary) 10%, var(--surface));
	}
	.match-list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 0.55rem;
	}
	.match-item {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.6rem 0.75rem;
	}
	.match-item.cooked {
		opacity: 0.7;
	}
	.match-info {
		flex: 1;
		min-width: 0;
	}
	.match-title {
		font-weight: 600;
		text-decoration: none;
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
</style>
