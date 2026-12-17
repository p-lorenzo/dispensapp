<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '#lib/api.ts';
	import type { IngredientInput, Product, Recipe, RecipeInput, RecipeKind, SourceType } from '#lib/types.ts';

	let {
		initial = null,
		kind = undefined,
		saving = false,
		onsave
	}: {
		initial?: Recipe | null;
		kind?: RecipeKind;
		saving?: boolean;
		onsave: (data: RecipeInput, image: File | null) => void;
	} = $props();

	type Row = IngredientInput & { key: number };
	let nextKey = 0;
	const row = (i?: Partial<IngredientInput>): Row => ({
		key: nextKey++,
		name: i?.name ?? '',
		qty: i?.qty ?? null,
		unit: i?.unit ?? null,
		note: i?.note ?? null
	});

	// Snapshot of the recipe being edited; the form owns its state from here on.
	const start = untrack(() => initial);
	const recipeKind: RecipeKind = untrack(() => initial?.kind ?? kind ?? 'human');
	const isPet = recipeKind === 'pet';
	let title = $state(start?.title ?? '');
	let sourceUrl = $state(start?.source_url ?? '');
	let servings = $state<number | null>(start?.servings ?? (isPet ? 1 : 2));
	let prep = $state<number | null>(start?.prep_minutes ?? null);
	let tags = $state(start?.tags.join(', ') ?? '');
	let steps = $state(start?.steps_md ?? '');
	let notes = $state(start?.notes ?? '');
	let isSide = $state(start?.is_side ?? false);
	let rows = $state<Row[]>(
		start?.ingredients.length
			? start.ingredients.map((i) => row({ name: i.name, qty: i.qty, unit: i.unit, note: i.note }))
			: [row(), row(), row()]
	);
	let image = $state<File | null>(null);
	let suggestions = $state<Product[]>([]);

	function guessSource(url: string): SourceType {
		if (/tiktok\.com/.test(url)) return 'tiktok';
		if (/(youtube\.com|youtu\.be)/.test(url)) return 'youtube';
		if (/instagram\.com/.test(url)) return 'instagram';
		return url ? 'web' : 'manual';
	}

	async function suggest(q: string) {
		if (q.trim().length < 2) return;
		suggestions = await api.get<Product[]>(`/api/products?q=${encodeURIComponent(q)}&limit=8`);
	}

	function submit(e: SubmitEvent) {
		e.preventDefault();
		const data: RecipeInput = {
			title: title.trim(),
			kind: recipeKind,
			source_type: guessSource(sourceUrl.trim()),
			source_url: sourceUrl.trim() || null,
			servings: isPet ? servings || 1 : servings || null,
			prep_minutes: prep || null,
			steps_md: steps,
			notes,
			tags: tags
				.split(',')
				.map((t) => t.trim())
				.filter(Boolean),
			// Saving from the form is the human review: drafts become catalog recipes.
			status: 'ready',
			is_side: isPet ? false : isSide,
			ingredients: rows
				.filter((r) => r.name.trim())
				.map(({ name, qty, unit, note }) => ({
					name: name.trim(),
					qty: qty === null || Number.isNaN(qty) ? null : qty,
					unit: unit?.trim() || null,
					note: note?.trim() || null
				}))
		};
		onsave(data, image);
	}
</script>

<form class="stack" onsubmit={submit}>
	<label class="field">
		<span>Titolo</span>
		<input bind:value={title} required />
	</label>

	<label class="field">
		<span>Link originale (TikTok, Instagram, sito)</span>
		<input type="url" bind:value={sourceUrl} placeholder="https://…" inputmode="url" />
	</label>

	{#if isPet}
		<p class="banner small" style="margin:0">
			Inserisci gli ingredienti per <strong>1 giorno</strong>: nella pianificazione potrai scegliere per quanti giorni
			prepararla.
		</p>
		<div class="grid2">
			<label class="field">
				<span>Minuti</span>
				<input type="number" min="0" bind:value={prep} inputmode="numeric" />
			</label>
			<label class="field">
				<span>Foto</span>
				<input type="file" accept="image/*" onchange={(e) => (image = e.currentTarget.files?.[0] ?? null)} />
			</label>
		</div>
	{:else}
		<div class="grid3">
			<label class="field">
				<span>Porzioni</span>
				<input type="number" min="1" bind:value={servings} inputmode="numeric" />
			</label>
			<label class="field">
				<span>Minuti</span>
				<input type="number" min="0" bind:value={prep} inputmode="numeric" />
			</label>
			<label class="field">
				<span>Foto</span>
				<input type="file" accept="image/*" onchange={(e) => (image = e.currentTarget.files?.[0] ?? null)} />
			</label>
		</div>
	{/if}

	<label class="field">
		<span>Tag (separati da virgola)</span>
		<input bind:value={tags} placeholder={isPet ? 'pollo, riso, estiva' : 'veloce, legumi, forno'} />
	</label>

	{#if !isPet}
		<label class="row side">
			<input type="checkbox" bind:checked={isSide} />
			<span>Contorno <span class="muted small">(in settimana va tra i contorni e non conta come pasto)</span></span>
		</label>
	{/if}

	<fieldset>
		<legend>Ingredienti</legend>
		<datalist id="products">
			{#each suggestions as p (p.id)}<option value={p.label}></option>{/each}
		</datalist>
		{#each rows as r, i (r.key)}
			<div class="ing">
				<input class="qty" type="number" step="any" min="0" placeholder="Q.tà" bind:value={r.qty} inputmode="decimal" />
				<input class="unit" placeholder="g, ml, cucchiai…" bind:value={r.unit} />
				<input class="name" placeholder="Ingrediente" list="products" bind:value={r.name} oninput={() => suggest(r.name)} />
				<button type="button" class="icon-btn" onclick={() => rows.splice(i, 1)} aria-label="Rimuovi ingrediente">✕</button>
				<input class="note" placeholder="Nota (es. tritato)" bind:value={r.note} />
			</div>
		{/each}
		<button type="button" class="btn small" onclick={() => rows.push(row())}>＋ Ingrediente</button>
	</fieldset>

	<label class="field">
		<span>Procedimento (una riga per passaggio; "1." o "-" per gli elenchi)</span>
		<textarea rows="8" bind:value={steps}></textarea>
	</label>

	<label class="field">
		<span>Note</span>
		<textarea rows="2" bind:value={notes}></textarea>
	</label>

	<button class="btn primary" style="width:100%" disabled={saving}>{saving ? 'Salvataggio…' : 'Salva'}</button>
</form>

<style>
	.side input {
		width: auto;
	}
	.grid2 {
		display: grid;
		grid-template-columns: 1fr 2fr;
		gap: 0.5rem;
	}
	.grid3 {
		display: grid;
		grid-template-columns: 1fr 1fr 2fr;
		gap: 0.5rem;
	}
	fieldset {
		border: 1px solid var(--line);
		border-radius: var(--radius);
		padding: 0.75rem;
	}
	legend {
		padding: 0 0.4rem;
		color: var(--muted);
		font-size: 0.85rem;
	}
	.ing {
		display: grid;
		grid-template-columns: 4.5rem 6rem 1fr 40px;
		gap: 0.35rem;
		margin-bottom: 0.6rem;
		padding-bottom: 0.6rem;
		border-bottom: 1px dashed var(--line);
	}
	.ing .note {
		grid-column: 1 / -1;
		font-size: 0.9rem;
		padding: 0.4rem 0.7rem;
	}
	.ing input {
		padding: 0.5rem 0.55rem;
	}
</style>
