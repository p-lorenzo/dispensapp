<script lang="ts">
	import { untrack } from 'svelte';
	import { api, ApiError, isNetworkError } from '#lib/api.ts';
	import { weekLabel } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import {
		applyPending,
		cachedShopping,
		cacheShopping,
		clearQueuedToggle,
		flushQueue,
		queueToggle
	} from '#lib/offline.ts';
	import {
		applyToggleOverrides,
		copyPlainText,
		formatOpenItemsText,
		partitionShopping,
		type ToggleOverride
	} from '#lib/shopping.ts';
	import { activeWeek } from '#lib/week.svelte.ts';
	import type { Product, Shopping, ShoppingItem } from '#lib/types.ts';

	const UNASSIGNED = 'Da classificare';

	interface InflightToggle extends ToggleOverride {
		seq: number;
	}

	let data = $state<Shopping | null>(null);
	let fromCache = $state(false);
	let hideChecked = $state(false);
	let copied = $state(false);
	let text = $state('');
	let suggestions = $state<Product[]>([]);
	let aisles = $state<string[]>([]);
	let error = $state('');

	const inflight = new Map<number, InflightToggle>();
	let toggleSeq = 0;
	let lastToggleMs = 0;
	let loadSeq = 0;
	let copiedTimer: ReturnType<typeof setTimeout> | null = null;

	const partitioned = $derived(partitionShopping(data?.sections ?? []));
	const openSections = $derived(partitioned.openSections);
	const checkedItems = $derived(partitioned.checkedItems);
	const openCount = $derived(openSections.reduce((sum, s) => sum + s.items.length, 0));
	const done = $derived(checkedItems.length);
	const total = $derived(openCount + done);

	function applyLocalState(source: Shopping): Shopping {
		return applyToggleOverrides(applyPending(source), inflight);
	}

	async function load() {
		const req = ++loadSeq;
		const LAST_WEEK = 'dispensapp:last-week';
		const stored = localStorage.getItem(LAST_WEEK);
		let weekId: number | null = activeWeek.week?.id ?? (stored ? Number(stored) : null);
		try {
			await flushQueue();
			weekId = (await activeWeek.load()).id;
			localStorage.setItem(LAST_WEEK, String(weekId));
			const fresh = await api.get<Shopping>(`/api/weeks/${weekId}/shopping`);
			if (req !== loadSeq) return;
			const merged = applyLocalState(fresh);
			cacheShopping(merged);
			data = merged;
			fromCache = false;
			error = '';
		} catch (err) {
			if (req !== loadSeq) return;
			const cached = weekId ? cachedShopping(weekId) : null;
			if (cached) {
				data = applyLocalState(cached);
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
		untrack(() => {
			void load();
		});
	});

	$effect(() => {
		void live.v.products;
		api.get<string[]>('/api/aisles').then((a) => (aisles = a)).catch(() => {});
	});

	$effect(() => () => {
		if (copiedTimer) clearTimeout(copiedTimer);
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
		const prevChecked = item.checked;
		const prevUpdatedAt = item.updated_at;
		const checked = !prevChecked;
		lastToggleMs = Math.max(Date.now(), lastToggleMs + 1);
		const at = new Date(lastToggleMs).toISOString();
		const seq = ++toggleSeq;
		const hadInflight = inflight.has(item.id);

		error = '';
		inflight.set(item.id, { checked, updated_at: at, seq });
		patchLocal(item.id, { checked, updated_at: at });

		try {
			const updated = await api.patch<ShoppingItem>(`/api/shopping/items/${item.id}`, { checked, at });
			clearQueuedToggle(item.id);
			if (inflight.get(item.id)?.seq === seq) {
				inflight.delete(item.id);
				patchLocal(item.id, {
					checked: updated.checked,
					checked_by: updated.checked_by,
					updated_at: updated.updated_at
				});
			}
		} catch (err) {
			if (isNetworkError(err)) {
				if (inflight.get(item.id)?.seq === seq) {
					queueToggle({ itemId: item.id, checked, at });
					inflight.delete(item.id);
				}
				return;
			}
			if (inflight.get(item.id)?.seq === seq) {
				inflight.delete(item.id);
				patchLocal(item.id, { checked: prevChecked, updated_at: prevUpdatedAt });
				error = `Aggiornamento di "${item.label}" non riuscito.`;
				if (hadInflight || (err instanceof ApiError && err.status === 404)) {
					void load();
				}
			}
		}
	}

	async function copyOpenItems() {
		const exportText = formatOpenItemsText(openSections);
		if (!exportText) return;
		error = '';
		const ok = await copyPlainText(exportText);
		if (!ok) {
			error = 'Impossibile copiare negli appunti.';
			return;
		}
		copied = true;
		if (copiedTimer) clearTimeout(copiedTimer);
		copiedTimer = setTimeout(() => {
			copied = false;
			copiedTimer = null;
		}, 2000);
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

{#snippet itemRow(item: ShoppingItem, showAislePicker: boolean)}
	<li class:checked={item.checked}>
		<button
			class="tick"
			onclick={() => toggle(item)}
			aria-pressed={item.checked}
			aria-label="{item.checked ? 'Togli spunta' : 'Spunta'} {item.label}"
		>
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
		{#if showAislePicker && !fromCache}
			<select class="aisle" aria-label="Reparto di {item.label}" onchange={(e) => setAisle(item, e.currentTarget.value)}>
				<option value="">Reparto…</option>
				{#each aisles as a (a)}<option value={a}>{a}</option>{/each}
			</select>
		{/if}
		{#if item.source !== 'recipe' && !fromCache}
			<button class="icon-btn del" onclick={() => removeItem(item)} aria-label="Elimina {item.label}">✕</button>
		{/if}
	</li>
{/snippet}

<main class="page">
	<header class="spread">
		<div>
			<h1>Spesa</h1>
			{#if data}<p class="muted small" style="margin:0.1rem 0 0">{weekLabel(data.week_start, data.closed_at)}</p>{/if}
		</div>
		{#if total}
			<div class="header-actions">
				{#if openCount}
					<button
						class="chip"
						class:on={copied}
						onclick={copyOpenItems}
						aria-label="Copia articoli da acquistare"
					>
						{copied ? 'Copiati ✓' : 'Copia lista'}
					</button>
				{/if}
				<button class="chip" class:on={hideChecked} onclick={() => (hideChecked = !hideChecked)}>
					{done}/{total} presi
				</button>
			</div>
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

	{#if data && total === 0}
		<div class="empty">
			<p>Lista vuota.</p>
			<p class="small">Scegli le ricette della settimana o aggiungi qualcosa qui sopra.</p>
		</div>
	{/if}

	{#each openSections as section (section.aisle)}
		<section>
			<h2>{section.aisle}</h2>
			<ul class="card">
				{#each section.items as item (item.id)}
					{@render itemRow(item, section.aisle === UNASSIGNED)}
				{/each}
			</ul>
		</section>
	{/each}

	{#if data && total > 0 && openCount === 0}
		<div class="empty done-all">
			<p>Tutto acquistato!</p>
			{#if hideChecked}
				<p class="small">Tocca "{done}/{total} presi" in alto per mostrare gli articoli acquistati.</p>
			{/if}
		</div>
	{/if}

	{#if !hideChecked && checkedItems.length}
		<section class="checked-section">
			<h2>Acquistati ({checkedItems.length})</h2>
			<ul class="card">
				{#each checkedItems as item (item.id)}
					{@render itemRow(item, false)}
				{/each}
			</ul>
		</section>
	{/if}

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
	.header-actions {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	.done-all {
		padding: 1.25rem 1rem;
	}
	.done-all p {
		margin: 0.2rem 0;
	}
	.checked-section {
		margin-top: 1.5rem;
	}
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
