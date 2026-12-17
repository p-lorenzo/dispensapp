<script lang="ts">
	import { goto } from '$app/navigation';
	import { api, ApiError, isNetworkError } from '#lib/api.ts';
	import { weekLabel } from '#lib/format.ts';
	import { live } from '#lib/live.svelte.ts';
	import { flushQueue } from '#lib/offline.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { Household, Product, Recurring, RecurringMode, User, WeekBrief } from '#lib/types.ts';

	let recurring = $state<Recurring[]>([]);
	let products = $state<Product[]>([]);
	let allProducts = $state<Product[]>([]);
	let aisles = $state<string[]>([]);
	let weeks = $state<WeekBrief[]>([]);
	let productQuery = $state('');
	let merging = $state<Product | null>(null);
	let mergeQuery = $state('');
	let mergingBusy = $state(false);
	let newName = $state('');
	let newQty = $state<number | null>(null);
	let newUnit = $state('');
	let newMode = $state<RecurringMode>('auto');
	let token = $state('');
	let error = $state('');
	let displayName = $state(session.user?.display_name ?? '');
	let currentPassword = $state('');
	let newPassword = $state('');
	let accountMessage = $state('');
	let accountError = $state('');

	$effect(() => {
		void live.v.recurring;
		api.get<Recurring[]>('/api/recurring').then((r) => (recurring = r));
	});
	$effect(() => {
		void live.v.products;
		const q = productQuery;
		api.get<Product[]>(`/api/products?limit=200&q=${encodeURIComponent(q)}`).then((p) => (products = p));
		api.get<Product[]>('/api/products?limit=500').then((p) => (allProducts = p));
		api.get<string[]>('/api/aisles').then((a) => (aisles = a));
	});
	$effect(() => {
		void live.v.week;
		api.get<WeekBrief[]>('/api/weeks').then((w) => (weeks = w));
	});

	async function addRecurring(e: SubmitEvent) {
		e.preventDefault();
		error = '';
		try {
			await api.post('/api/recurring', { name: newName, qty: newQty, unit: newUnit || null, mode: newMode });
			newName = '';
			newQty = null;
			newUnit = '';
			recurring = await api.get<Recurring[]>('/api/recurring');
		} catch (err) {
			error = err instanceof Error ? err.message : 'Errore';
		}
	}

	async function setMode(r: Recurring, mode: RecurringMode) {
		await api.patch(`/api/recurring/${r.id}`, { mode });
		recurring = await api.get<Recurring[]>('/api/recurring');
	}

	async function delRecurring(r: Recurring) {
		await api.del(`/api/recurring/${r.id}`);
		recurring = recurring.filter((x) => x.id !== r.id);
	}

	async function updateProduct(p: Product, change: Partial<Product>) {
		const updated = await api.patch<Product>(`/api/products/${p.id}`, change);
		products = products.map((x) => (x.id === p.id ? updated : x));
	}

	const mergeTargets = $derived.by(() => {
		if (!merging) return [];
		const q = mergeQuery.trim().toLowerCase();
		return allProducts
			.filter((x) => x.id !== merging!.id && (!q || x.label.toLowerCase().includes(q)))
			.slice(0, 30);
	});

	function openMerge(p: Product) {
		merging = p;
		mergeQuery = p.label.slice(0, Math.min(4, p.label.length));
	}

	async function doMerge(target: Product) {
		if (!merging || mergingBusy) return;
		if (!confirm(`Unire "${merging.label}" in "${target.label}"? Tutte le ricette e la spesa useranno "${target.label}".`)) {
			return;
		}
		mergingBusy = true;
		error = '';
		try {
			await api.post<Product>(`/api/products/${merging.id}/merge`, { target_id: target.id });
			merging = null;
			mergeQuery = '';
		} catch (err) {
			error = err instanceof Error ? err.message : 'Impossibile unire i prodotti.';
		} finally {
			mergingBusy = false;
		}
	}

	async function newToken() {
		if (session.user?.has_api_token && !confirm('Il token attuale smetterà di funzionare. Continuare?')) return;
		token = (await api.post<{ token: string }>('/api/auth/token')).token;
		await session.load();
	}

	async function saveAccount(action: () => Promise<unknown>, done: string) {
		accountMessage = accountError = '';
		try {
			await action();
			accountMessage = done;
		} catch (err) {
			if (isNetworkError(err)) accountError = 'Serve la connessione.';
			else if (err instanceof ApiError && err.status === 403) accountError = 'La password attuale non è corretta.';
			else accountError = 'Salvataggio non riuscito.';
		}
	}

	const setServings = (servings: number) =>
		saveAccount(async () => {
			const household = await api.patch<Household>('/api/household', { servings });
			if (session.user) session.user = { ...session.user, household };
		}, '');

	const saveName = (e: SubmitEvent) => {
		e.preventDefault();
		return saveAccount(
			async () => session.set(await api.patch<User>('/api/auth/me', { display_name: displayName })),
			'Nome aggiornato.'
		);
	};

	const changePassword = (e: SubmitEvent) => {
		e.preventDefault();
		return saveAccount(async () => {
			await api.post('/api/auth/password', { current: currentPassword, new: newPassword });
			currentPassword = newPassword = '';
		}, 'Password cambiata. Gli altri dispositivi dovranno accedere di nuovo.');
	};

	async function logout() {
		accountError = '';
		try {
			// Needs the connection, so ticks made offline are sent before this device forgets them.
			if (await flushQueue()) throw new TypeError('offline');
			await session.logout();
			await goto('/login');
		} catch (err) {
			accountError = isNetworkError(err)
				? 'Sei offline: potrai uscire quando torna la connessione, così non perdi le spunte della spesa.'
				: 'Uscita non riuscita.';
		}
	}
</script>

<main class="page">
	<header class="spread">
		<h1>Altro</h1>
		<span class="muted small">{session.user?.display_name} {live.connected ? '🟢' : '⚪'}</span>
	</header>

	{#if session.user}
		{@const household = session.user.household}
		<section class="card household">
			<div class="spread">
				<strong>🏠 {household.name}</strong>
				{#if session.user.is_admin}<a class="btn small" href="/admin">Gestisci famiglie</a>{/if}
			</div>
			<div class="spread">
				<span>Persone a tavola<br /><span class="muted small">Cambia anche le quantità della settimana in corso.</span></span>
				<div class="stepper">
					<button disabled={household.servings <= 1} onclick={() => setServings(household.servings - 1)} aria-label="Una persona in meno">−</button>
					<span>{household.servings}</span>
					<button disabled={household.servings >= 20} onclick={() => setServings(household.servings + 1)} aria-label="Una persona in più">+</button>
				</div>
			</div>
		</section>
	{/if}

	<h2>Prodotti ricorrenti</h2>
	<p class="muted small">
		<strong>Sempre</strong>: entrano da soli nella lista di ogni nuova settimana. <strong>Suggerito</strong>: compaiono come
		proposta da aggiungere con un tocco.
	</p>
	<ul class="list card">
		{#each recurring as r (r.id)}
			<li>
				<span class="grow">{r.label} <span class="muted small">{r.display_qty}</span></span>
				<select value={r.mode} onchange={(e) => setMode(r, e.currentTarget.value as RecurringMode)} aria-label="Modalità">
					<option value="auto">Sempre</option>
					<option value="suggest">Suggerito</option>
				</select>
				<button class="icon-btn" onclick={() => delRecurring(r)} aria-label="Rimuovi {r.label}">✕</button>
			</li>
		{:else}
			<li class="muted small">Nessuno. Es.: latte, caffè, yogurt, frutta per colazione.</li>
		{/each}
	</ul>
	<form class="new" onsubmit={addRecurring}>
		<input placeholder="Prodotto" bind:value={newName} required />
		<input type="number" step="any" min="0" placeholder="Q.tà" bind:value={newQty} inputmode="decimal" />
		<input placeholder="Unità" bind:value={newUnit} />
		<select bind:value={newMode} aria-label="Modalità">
			<option value="auto">Sempre</option>
			<option value="suggest">Suggerito</option>
		</select>
		<button class="btn primary">＋</button>
	</form>
	{#if error}<p class="banner error">{error}</p>{/if}

	<h2>Prodotti e reparti</h2>
	<p class="muted small">
		Il reparto ordina la lista come il percorso nel supermercato. "Dispensa" = c'è sempre in casa (sale, olio): non entra in
		lista, compare in "Controlla in dispensa".
	</p>
	<input type="search" placeholder="Cerca prodotto…" bind:value={productQuery} />
	<ul class="list card products">
		{#each products as p (p.id)}
			<li>
				<span class="grow">{p.label}</span>
				<select value={p.aisle ?? ''} onchange={(e) => updateProduct(p, { aisle: e.currentTarget.value || null })} aria-label="Reparto di {p.label}">
					<option value="">—</option>
					{#each aisles as a (a)}<option value={a}>{a}</option>{/each}
				</select>
				<label class="pantry">
					<input type="checkbox" checked={p.is_pantry_staple} onchange={(e) => updateProduct(p, { is_pantry_staple: e.currentTarget.checked })} />
					Dispensa
				</label>
				<button class="icon-btn merge-btn" onclick={() => openMerge(p)} aria-label="Unisci {p.label} in un altro prodotto" title="Unisci in un altro prodotto">
					⇄
				</button>
			</li>
		{:else}
			<li class="muted small">Nessun prodotto.</li>
		{/each}
	</ul>

	<h2>Settimane passate</h2>
	<ul class="list card">
		{#each weeks as w (w.id)}
			<li>
				<span class="grow">
					{weekLabel(w.week_start, w.closed_at)}
					{#if !w.closed_at}<span class="muted small"> · attiva</span>{/if}
				</span>
				<span class="muted small">{w.recipes} ricette</span>
			</li>
		{/each}
	</ul>

	<h2>Account</h2>
	{#if accountMessage}<p class="banner" role="status">{accountMessage}</p>{/if}
	{#if accountError}<p class="banner error" role="alert">{accountError}</p>{/if}
	<form class="row" onsubmit={saveName}>
		<input bind:value={displayName} required maxlength="60" aria-label="Il tuo nome" autocomplete="name" />
		<button class="btn" disabled={displayName.trim() === session.user?.display_name}>Salva</button>
	</form>
	<details>
		<summary>Cambia password</summary>
		<form class="stack" onsubmit={changePassword}>
			<input type="text" value={session.user?.username} autocomplete="username" hidden readonly />
			<label class="field">
				<span>Password attuale</span>
				<input type="password" bind:value={currentPassword} autocomplete="current-password" required />
			</label>
			<label class="field">
				<span>Nuova password (almeno 8 caratteri)</span>
				<input type="password" bind:value={newPassword} autocomplete="new-password" minlength="8" required />
			</label>
			<button class="btn">Cambia password</button>
		</form>
	</details>
	<details>
	<summary>Accesso da Scorciatoie e agenti</summary>
	<p class="muted small">
		Token personale per la Scorciatoia iOS e per gli agenti che importano ricette (header
		<code>Authorization: Bearer …</code>).
	</p>
	{#if token}
		<p class="banner">Copialo ora, non verrà più mostrato:<br /><code class="token">{token}</code></p>
	{/if}
	<button class="btn" onclick={newToken}>{session.user?.has_api_token ? 'Rigenera token' : 'Crea token'}</button>
	</details>
	<button class="btn danger" onclick={logout}>Esci</button>
</main>

{#if merging}
	<div class="modal-backdrop" role="presentation" onclick={() => !mergingBusy && (merging = null)}>
		<div
			class="modal card stack"
			role="dialog"
			aria-modal="true"
			aria-labelledby="merge-title"
			tabindex="-1"
			onclick={(e) => e.stopPropagation()}
			onkeydown={(e) => e.key === 'Escape' && !mergingBusy && (merging = null)}
		>
			<div class="spread">
				<h2 id="merge-title" style="margin:0">Unisci "{merging.label}"</h2>
				<button class="icon-btn" disabled={mergingBusy} onclick={() => (merging = null)} aria-label="Chiudi">✕</button>
			</div>
			<p class="muted small" style="margin:0">
				Scegli il prodotto da mantenere: tutte le ricette, i prodotti ricorrenti e la lista della spesa punteranno a quello scelto.
			</p>
			<input type="search" placeholder="Cerca prodotto destinazione…" bind:value={mergeQuery} />
			<ul class="list merge-list">
				{#each mergeTargets as target (target.id)}
					<li>
						<button class="merge-pick" disabled={mergingBusy} onclick={() => doMerge(target)}>
							<span>{target.label}</span>
							{#if target.aisle}<span class="muted small">{target.aisle}</span>{/if}
						</button>
					</li>
				{:else}
					<li class="muted small">Nessun prodotto corrispondente.</li>
				{/each}
			</ul>
		</div>
	</div>
{/if}

<style>
	.list {
		list-style: none;
		margin: 0.5rem 0;
		padding: 0.25rem 0.75rem;
	}
	.list li {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.45rem 0;
		border-bottom: 1px solid var(--line);
	}
	.list li:last-child {
		border-bottom: none;
	}
	.list select {
		width: auto;
		max-width: 46%;
		padding: 0.3rem 0.4rem;
		font-size: 0.9rem;
	}
	.household {
		margin-top: 1rem;
		padding: 0.75rem 0.9rem;
		display: grid;
		gap: 0.75rem;
	}
	details {
		margin: 0.75rem 0;
	}
	summary {
		cursor: pointer;
		margin-bottom: 0.5rem;
	}
	.grow {
		flex: 1;
		min-width: 0;
	}
	.products {
		max-height: 50vh;
		overflow-y: auto;
	}
	.pantry {
		display: flex;
		align-items: center;
		gap: 0.25rem;
		font-size: 0.8rem;
	}
	.pantry input {
		width: auto;
	}
	.new {
		display: grid;
		grid-template-columns: 4.5rem 4.5rem 1fr 48px;
		gap: 0.35rem;
	}
	.new input:first-child {
		grid-column: 1 / -1;
	}
	.new input,
	.new select {
		padding: 0.5rem;
	}
	.token {
		word-break: break-all;
		user-select: all;
	}
	.merge-btn {
		width: 32px;
		height: 32px;
		font-size: 1rem;
		color: var(--muted);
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
		padding: 1.15rem;
	}
	.merge-list {
		max-height: 45vh;
		overflow-y: auto;
		margin: 0;
		padding: 0;
	}
	.merge-pick {
		width: 100%;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
		padding: 0.45rem 0.25rem;
		border: none;
		background: none;
		text-align: left;
		cursor: pointer;
	}
</style>
