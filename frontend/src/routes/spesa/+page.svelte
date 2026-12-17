<script lang="ts">
	import { api, isNetworkError } from '#lib/api.ts';
	import { weekLabel } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { applyPending, cachedShopping, cacheShopping, flushQueue, queueToggle } from '#lib/offline.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import type { Product, Shopping, ShoppingItem } from '#lib/types.ts';

	const UNASSIGNED = 'Da classificare';

	let data = $state<Shopping | null>(null);
	let fromCache = $state(false);
	let hideChecked = $state(false);
	let text = $state('');
	let suggestions = $state<Product[]>([]);
	let aisles = $state<string[]>([]);
	let error = $state('');

	const allItems = $derived(data?.sections.flatMap((s) => s.items) ?? []);
	const done = $derived(allItems.filter((i) => i.checked).length);

	async function load() {
		const LAST_WEEK = 'dispensapp:last-week';
		const stored = localStorage.getItem(LAST_WEEK);
		let weekId: number | null = activeWeek.week?.id ?? (stored ? Number(stored) : null);
		try {
			await flushQueue();
			weekId = (await activeWeek.load()).id;
			localStorage.setItem(LAST_WEEK, String(weekId));
			const fresh = await api.get<Shopping>(`/api/weeks/${weekId}/shopping`);
			cacheShopping(fresh);
			data = applyPending(fresh);
			fromCache = false;
			error = '';
		} catch (err) {
			const cached = weekId ? cachedShopping(weekId) : null;
			if (cached) {
				data = applyPending(cached);
				fromCache = true;
			} else {
				error = isNetworkError(err) ? 'Offline e nessuna lista salvata su questo telefono.' : 'Errore nel caricamento.';
			}
		}
	}

	$effect(() => {
		void live.v.week;
		void live.v.products;
		void live.v.recurring;
		void live.online;
		load();
	});

	$effect(() => {
		void live.v.products;
		api.get<string[]>('/api/aisles').then((a) => (aisles = a)).catch(() => {});
	});

	function patchLocal(id: number, change: Partial<ShoppingItem>) {
		if (!data) return;
		data = {
			...data,
			sections: data.sections.map((s) => ({
				...s,
				items: s.items.map((i) => (i.id === id ? { ...i, ...change } : i))
			}))
		};
		cacheShopping(data);
	}

	async function toggle(item: ShoppingItem) {
		const checked = !item.checked;
		const at = new Date().toISOString();
		patchLocal(item.id, { checked });
		try {
			await api.patch(`/api/shopping/items/${item.id}`, { checked, at });
		} catch (err) {
			if (isNetworkError(err)) queueToggle({ itemId: item.id, checked, at });
			else load();
		}
	}

	async function add(e?: SubmitEvent) {
		e?.preventDefault();
		const value = text.trim();
		if (!value || !data) return;
		text = '';
		suggestions = [];
		try {
			await api.post(`/api/weeks/${data.week_id}/shopping/items`, { text: value });
			await load();
		} catch {
			text = value;
			error = 'Aggiunta non riuscita: serve la connessione.';
		}
	}

	async function autocomplete() {
		const q = text.replace(/^\s*[\d.,/]+\s*\S*\s+/, '').trim();
		if (q.length < 2) return void (suggestions = []);
		suggestions = await api.get<Product[]>(`/api/products?q=${encodeURIComponent(q)}&limit=6`).catch(() => []);
	}

	function pick(p: Product) {
		const prefix = text.match(/^\s*([\d.,/]+\s*(?:\S+\s+)?)/)?.[1] ?? '';
		text = /^\d/.test(prefix) ? `${prefix}${p.label}` : p.label;
		suggestions = [];
		add();
	}

	async function removeItem(item: ShoppingItem) {
		await api.del(`/api/shopping/items/${item.id}`);
		await load();
	}

	async function setAisle(item: ShoppingItem, aisle: string) {
		await api.patch(`/api/products/${item.product_id}`, { aisle });
		await load();
	}

	async function acceptSuggestion(recurringId: number) {
		if (!data) return;
		await api.post(`/api/weeks/${data.week_id}/shopping/suggestions/${recurringId}`);
		await load();
	}

	function recipesHint(item: ShoppingItem) {
		if (item.source === 'recurring') return 'ricorrente';
		if (!item.recipes.length) return '';
		return item.recipes.map((r) => r.title).join(', ');
	}
</script>

<main class="page">
	<header class="spread">
		<div>
			<h1>Spesa</h1>
			{#if data}<p class="muted small" style="margin:0.1rem 0 0">{weekLabel(data.week_start, data.closed_at)}</p>{/if}
		</div>
		{#if allItems.length}
			<button class="chip" class:on={hideChecked} onclick={() => (hideChecked = !hideChecked)}>
				{done}/{allItems.length} presi
			</button>
		{/if}
	</header>

	<form class="add" onsubmit={add}>
		<input
			placeholder="Aggiungi… es. 2 latte, 500 g farina"
			bind:value={text}
			oninput={autocomplete}
			enterkeyhint="done"
			autocomplete="off"
			disabled={!data || fromCache}
		/>
		<button class="btn primary" disabled={!text.trim() || fromCache} aria-label="Aggiungi">＋</button>
	</form>
	{#if suggestions.length}
		<div class="autocomplete card">
			{#each suggestions as p (p.id)}
				<button type="button" onclick={() => pick(p)}>{p.label}</button>
			{/each}
		</div>
	{/if}

	{#if fromCache}<p class="banner">Lista salvata sul telefono: le spunte si sincronizzano appena torna la rete.</p>{/if}
	{#if error}<p class="banner error">{error}</p>{/if}

	{#if data?.suggestions.length}
		<div class="chips">
			<span class="muted small">Ti serve?</span>
			{#each data.suggestions as s (s.recurring_id)}
				<button class="chip" onclick={() => acceptSuggestion(s.recurring_id)}>＋ {s.label}{s.display_qty ? ` ${s.display_qty}` : ''}</button>
			{/each}
		</div>
	{/if}

	{#if data && allItems.length === 0}
		<div class="empty">
			<p>Lista vuota.</p>
			<p class="small">Scegli le ricette della settimana o aggiungi qualcosa qui sopra.</p>
		</div>
	{/if}

	{#each data?.sections ?? [] as section (section.aisle)}
		{@const visible = hideChecked ? section.items.filter((i) => !i.checked) : section.items}
		{#if visible.length}
			<section>
				<h2>{section.aisle}</h2>
				<ul class="card">
					{#each visible as item (item.id)}
						<li class:checked={item.checked}>
							<button class="tick" onclick={() => toggle(item)} aria-pressed={item.checked} aria-label="{item.checked ? 'Togli spunta' : 'Spunta'} {item.label}">
								<span class="box" aria-hidden="true">{item.checked ? '✓' : ''}</span>
								<span class="text">
									<span class="label">
										{item.label}
										{#if item.for_pets}<span class="pet-badge">🐾 Pets</span>{/if}
									</span>
									{#if recipesHint(item)}<span class="hint">{recipesHint(item)}</span>{/if}
								</span>
								<span class="qty">{item.display_qty}</span>
							</button>
							{#if section.aisle === UNASSIGNED && !fromCache}
								<select class="aisle" aria-label="Reparto di {item.label}" onchange={(e) => setAisle(item, e.currentTarget.value)}>
									<option value="">Reparto…</option>
									{#each aisles as a (a)}<option value={a}>{a}</option>{/each}
								</select>
							{/if}
							{#if item.source !== 'recipe' && !fromCache}
								<button class="icon-btn del" onclick={() => removeItem(item)} aria-label="Elimina {item.label}">✕</button>
							{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/each}

	{#if data?.pantry_check.length}
		<details class="pantry card">
			<summary>Controlla in dispensa ({data.pantry_check.length})</summary>
			<ul>
				{#each data.pantry_check as p (p.product_id)}
					<li>
						{p.label}
						<span class="muted small">— {p.recipes.map((r) => (r.kind === 'pet' ? '🐾 ' : '') + r.title).join(', ')}</span>
					</li>
				{/each}
			</ul>
		</details>
	{/if}
</main>

<style>
	.add {
		display: flex;
		gap: 0.5rem;
		margin: 0.5rem -1rem;
		padding: 0.5rem 1rem;
		position: sticky;
		top: env(safe-area-inset-top);
		z-index: 5;
		background: var(--bg);
	}
	.add .btn {
		width: 48px;
		padding: 0;
		font-size: 1.3rem;
	}
	.autocomplete {
		display: flex;
		flex-direction: column;
		margin-bottom: 0.5rem;
		overflow: hidden;
	}
	.autocomplete button {
		text-align: left;
		padding: 0.65rem 0.9rem;
		border: none;
		border-bottom: 1px solid var(--line);
		background: none;
		cursor: pointer;
	}
	.chips {
		display: flex;
		align-items: center;
		gap: 0.4rem;
		overflow-x: auto;
		padding: 0.25rem 0;
	}
	section h2 {
		font-size: 0.8rem;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--muted);
		margin: 1.25rem 0 0.4rem 0.25rem;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		border-bottom: 1px solid var(--line);
	}
	li:last-child {
		border-bottom: none;
	}
	.tick {
		flex: 1;
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.75rem 0.9rem;
		min-height: 52px;
		border: none;
		background: none;
		text-align: left;
		cursor: pointer;
		min-width: 0;
	}
	.box {
		flex: none;
		width: 24px;
		height: 24px;
		border-radius: 7px;
		border: 2px solid var(--line);
		display: grid;
		place-items: center;
		font-size: 0.9rem;
		color: var(--primary-ink);
	}
	li.checked .box {
		background: var(--primary);
		border-color: var(--primary);
	}
	.text {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
	}
	.label {
		font-weight: 500;
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
		flex-wrap: wrap;
	}
	.pet-badge {
		font-size: 0.72rem;
		font-weight: 600;
		padding: 0.08rem 0.45rem;
		border-radius: 999px;
		background: var(--surface-2);
		color: var(--muted);
	}
	.hint {
		font-size: 0.78rem;
		color: var(--muted);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.qty {
		color: var(--muted);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	li.checked .label,
	li.checked .qty {
		text-decoration: line-through;
		color: var(--muted);
	}
	.aisle {
		flex-basis: calc(100% - 1.8rem);
		margin: 0 0.9rem 0.6rem;
		padding: 0.35rem 0.5rem;
		font-size: 0.9rem;
	}
	.del {
		color: var(--muted);
	}
	.pantry {
		margin-top: 1.5rem;
		padding: 0.75rem 1rem;
	}
	.pantry summary {
		cursor: pointer;
		font-weight: 500;
	}
	.pantry li {
		border: none;
		padding: 0.3rem 0;
		display: block;
	}
</style>
