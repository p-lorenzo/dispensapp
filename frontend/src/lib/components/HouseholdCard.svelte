<script lang="ts">
	import { api, ApiError, isNetworkError, qs } from '#lib/api.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { Account, AccountLink, AdminHousehold, Module } from '#lib/types.ts';

	interface Props {
		household: AdminHousehold;
		households: AdminHousehold[];
		onchange: () => Promise<void>;
	}
	let { household, households, onchange }: Props = $props();

	const MODULES: { id: Module; label: string }[] = [
		{ id: 'pets', label: '🐾 Pets' },
		{ id: 'dinder', label: '🔥 Dinder' },
		{ id: 'imports', label: '🔗 Ricette da link' }
	];

	let busy = $state(false);
	let error = $state('');
	let message = $state('');
	let username = $state('');
	let displayName = $state('');
	/** Link just created: the server never shows it again. */
	let link = $state<{ name: string; url: string; expires: string } | null>(null);

	let sourceId = $state<number | null>(null);
	let recipes = $state<{ id: number; title: string }[]>([]);
	let chosen = $state<number[]>([]);

	const base = $derived(`/api/admin/households/${household.id}`);
	const others = $derived(households.filter((h) => h.id !== household.id));
	const hasAdmin = $derived(household.members.some((m) => m.is_admin));
	const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

	async function run(action: () => Promise<unknown>, conflict = 'Operazione non consentita.') {
		busy = true;
		error = message = '';
		try {
			await action();
			await onchange();
		} catch (err) {
			if (isNetworkError(err)) error = 'Serve la connessione.';
			else if (err instanceof ApiError && err.status === 409) error = conflict;
			else if (err instanceof ApiError && err.status === 422) error = 'Controlla i dati inseriti.';
			else error = 'Operazione non riuscita.';
		} finally {
			busy = false;
		}
	}

	function rename() {
		const name = prompt('Nuovo nome della famiglia', household.name)?.trim();
		if (name && name !== household.name) {
			run(() => api.patch(base, { name }), 'Esiste già una famiglia con questo nome.');
		}
	}

	function toggleModule(id: Module, on: boolean) {
		const modules = MODULES.map((m) => m.id).filter((m) => (m === id ? on : household.modules.includes(m)));
		run(() => api.patch(base, { modules }));
	}

	function setDisabled(disabled: boolean) {
		const question = `Disattivare "${household.name}"? Nessuno potrà più entrare finché non la riattivi. I dati restano.`;
		if (disabled && !confirm(question)) return;
		link = null;
		run(() => api.patch(base, { disabled }));
	}

	function destroy() {
		const typed = prompt(
			`Elimini per sempre ricette, settimane, spesa, foto e account di "${household.name}".\n\nPer confermare scrivi il nome della famiglia:`
		);
		if (typed === null) return;
		if (typed.trim() !== household.name) error = 'Il nome non corrisponde: non ho eliminato nulla.';
		else run(() => api.del(`${base}${qs({ confirm: typed.trim() })}`));
	}

	// --- accounts

	function showLink(name: string, created: AccountLink) {
		link = {
			name,
			url: `${location.origin}/benvenuto#${created.token}`,
			expires: new Date(created.expires_at).toLocaleString('it-IT', { dateStyle: 'long', timeStyle: 'short' })
		};
	}

	function invite(e: SubmitEvent) {
		e.preventDefault();
		run(async () => {
			const body = { username, display_name: displayName };
			const created = await api.post<{ link: AccountLink }>(`${base}/accounts`, body);
			showLink(displayName, created.link);
			username = displayName = '';
		}, 'Questo nome utente è già in uso.');
	}

	const newLink = (m: Account) =>
		run(async () => showLink(m.display_name, await api.post<AccountLink>(`/api/admin/accounts/${m.id}/link`)));

	const revokeLink = (m: Account) =>
		run(async () => {
			await api.del(`/api/admin/accounts/${m.id}/link`);
			link = null;
		});

	function withdraw(m: Account) {
		if (!confirm(`Annullare l'invito di ${m.display_name}?`)) return;
		run(async () => {
			await api.del(`/api/admin/accounts/${m.id}`);
			link = null;
		});
	}

	function disableAccount(m: Account) {
		if (!confirm(`Disattivare l'account di ${m.display_name}? Verrà disconnesso da tutti i dispositivi.`)) return;
		run(() => api.patch(`/api/admin/accounts/${m.id}`, { disabled: true }));
	}

	const enableAccount = (m: Account) => run(() => api.patch(`/api/admin/accounts/${m.id}`, { disabled: false }));

	function move(m: Account, select: HTMLSelectElement) {
		const target = others.find((h) => h.id === Number(select.value));
		select.value = '';
		if (!target) return;
		const question = `Spostare ${m.display_name} in "${target.name}"? Vedrà i dati di quella famiglia e non più quelli di "${household.name}".`;
		if (confirm(question)) run(() => api.patch(`/api/admin/accounts/${m.id}`, { household_id: target.id }));
	}

	async function share() {
		if (!link) return;
		const text = `Ciao ${link.name}! Apri questo link per entrare in Dispensapp e scegliere la tua password:`;
		if (navigator.share) {
			await navigator.share({ text, url: link.url }).catch(() => {});
		} else {
			await navigator.clipboard.writeText(link.url);
			message = 'Link copiato.';
		}
	}

	// --- copying recipes

	async function pickSource(id: number | null) {
		sourceId = id;
		recipes = [];
		chosen = [];
		if (id === null) return;
		await run(async () => {
			recipes = await api.get(`/api/admin/households/${id}/recipes`);
			chosen = recipes.map((r) => r.id);
		});
	}

	const copy = () =>
		run(async () => {
			const result = await api.post<{ copied: number; skipped: number }>(`${base}/copy-recipes`, {
				source_id: sourceId,
				recipe_ids: chosen
			});
			const skipped = result.skipped ? `, ${result.skipped} già presenti` : '';
			sourceId = null;
			recipes = [];
			message = `${count(result.copied, 'ricetta copiata', 'ricette copiate')}${skipped}.`;
		});

	const status = (m: Account) => {
		if (m.disabled) return 'disattivato';
		if (m.pending) return m.link_expires_at ? 'invito inviato' : 'invito scaduto';
		return m.link_expires_at ? 'reset password in corso' : '';
	};
</script>

<section class="card" class:off={household.disabled} aria-label={household.name}>
	<header class="spread">
		<div>
			<h2>{household.name}{#if household.disabled}<span class="muted small">{' '}· disattivata</span>{/if}</h2>
			<p class="muted small">
				{count(household.recipes, 'ricetta', 'ricette')} · {count(household.products, 'prodotto', 'prodotti')} ·
				{count(household.weeks, 'settimana', 'settimane')} · {household.servings} a tavola
			</p>
		</div>
		<button class="btn small" disabled={busy} onclick={rename}>Rinomina</button>
	</header>

	<div class="chips" role="group" aria-label="Moduli attivi">
		{#each MODULES as m (m.id)}
			{@const on = household.modules.includes(m.id)}
			<button class="chip" class:on aria-pressed={on} disabled={busy} onclick={() => toggleModule(m.id, !on)}>
				{m.label}{on ? ' ✓' : ''}
			</button>
		{/each}
	</div>

	{#if error}<p class="banner error" role="alert">{error}</p>{/if}
	{#if message}<p class="banner" role="status">{message}</p>{/if}
	{#if link}
		<div class="banner stack">
			<p>Link per <strong>{link.name}</strong>, valido una volta sola fino al {link.expires}. Non verrà più mostrato.</p>
			<code>{link.url}</code>
			<div class="row">
				<button class="btn primary small" onclick={share}>Condividi</button>
				<button class="btn small" onclick={() => (link = null)}>Chiudi</button>
			</div>
		</div>
	{/if}

	<h3>Account</h3>
	<ul>
		{#each household.members as m (m.id)}
			<li>
				<div class="who">
					<span>{m.display_name}{m.is_admin ? ' · admin' : ''}</span>
					<span class="muted small">{m.username}{status(m) ? ` · ${status(m)}` : ''}</span>
				</div>
				<div class="actions">
					{#if m.disabled}
						<button class="btn small" disabled={busy} onclick={() => enableAccount(m)}>Riattiva</button>
					{:else}
						<button class="btn small" disabled={busy} onclick={() => newLink(m)}>
							{m.pending ? 'Nuovo invito' : 'Reset password'}
						</button>
						{#if m.pending}
							<button class="btn small danger" disabled={busy} onclick={() => withdraw(m)}>Annulla invito</button>
						{:else}
							{#if m.link_expires_at}
								<button class="btn small" disabled={busy} onclick={() => revokeLink(m)}>Annulla reset</button>
							{/if}
							{#if m.id !== session.user?.id}
								<button class="btn small danger" disabled={busy} onclick={() => disableAccount(m)}>Disattiva</button>
							{/if}
						{/if}
					{/if}
					{#if others.length && m.id !== session.user?.id}
						<select disabled={busy} onchange={(e) => move(m, e.currentTarget)} aria-label="Sposta {m.display_name}">
							<option value="">Sposta in…</option>
							{#each others as h (h.id)}<option value={h.id}>{h.name}</option>{/each}
						</select>
					{/if}
				</div>
			</li>
		{:else}
			<li class="muted small">Nessun account: invita la prima persona qui sotto.</li>
		{/each}
	</ul>

	<details open={household.members.length === 0}>
		<summary>Invita una persona</summary>
		<form class="stack" onsubmit={invite}>
			<label class="field">
				<span>Nome</span>
				<input bind:value={displayName} required maxlength="60" autocomplete="off" />
			</label>
			<label class="field">
				<span>Nome utente (minuscole, numeri, punto o trattino)</span>
				<input
					bind:value={username}
					required
					pattern="\s*[A-Za-z0-9._\-]{'{2,30}'}\s*"
					autocomplete="off"
					autocapitalize="none"
				/>
			</label>
			<button class="btn primary" disabled={busy}>Crea link d'invito</button>
		</form>
	</details>

	{#if others.length}
		<details>
			<summary>Copia ricette da un'altra famiglia</summary>
			<div class="stack">
				<select
					value={sourceId ?? ''}
					disabled={busy}
					onchange={(e) => pickSource(Number(e.currentTarget.value) || null)}
					aria-label="Famiglia da cui copiare"
				>
					<option value="">Scegli la famiglia…</option>
					{#each others as h (h.id)}<option value={h.id}>{h.name}</option>{/each}
				</select>
				{#if sourceId && recipes.length}
					<div class="row">
						<button class="btn small" onclick={() => (chosen = recipes.map((r) => r.id))}>Tutte</button>
						<button class="btn small" onclick={() => (chosen = [])}>Nessuna</button>
					</div>
					<ul class="recipes">
						{#each recipes as r (r.id)}
							<li><label class="row"><input type="checkbox" value={r.id} bind:group={chosen} /> {r.title}</label></li>
						{/each}
					</ul>
					<button class="btn primary" disabled={busy || !chosen.length} onclick={copy}>
						Copia {count(chosen.length, 'ricetta', 'ricette')}
					</button>
					<p class="muted small">Le copie sono indipendenti. Quelle già presenti vengono saltate.</p>
				{:else if sourceId && !busy}
					<p class="muted small">Questa famiglia non ha ricette da copiare.</p>
				{/if}
			</div>
		</details>
	{/if}

	<footer>
		<a class="btn small" href="{base}/export" download>Esporta dati</a>
		{#if household.disabled}
			<button class="btn small" disabled={busy} onclick={() => setDisabled(false)}>Riattiva</button>
			<button class="btn small danger" disabled={busy} onclick={destroy}>Elimina per sempre</button>
		{:else if !hasAdmin}
			<button class="btn small danger" disabled={busy} onclick={() => setDisabled(true)}>Disattiva famiglia</button>
		{/if}
	</footer>
</section>

<style>
	section {
		padding: 1rem;
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 0.75rem;
	}
	.off header,
	.off .chips {
		opacity: 0.6;
	}
	h2,
	h3,
	p {
		margin: 0;
	}
	h3 {
		font-size: 0.95rem;
	}
	.chips,
	.actions,
	footer {
		display: flex;
		flex-wrap: wrap;
		gap: 0.4rem;
	}
	.chip {
		min-height: 36px;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
		padding: 0.5rem 0;
		border-bottom: 1px solid var(--line);
	}
	li:last-child {
		border-bottom: none;
	}
	.who {
		display: grid;
	}
	.actions select {
		width: auto;
		padding: 0.2rem 0.5rem;
		font-size: 0.9rem;
	}
	summary {
		cursor: pointer;
		padding: 0.25rem 0;
	}
	details[open] summary {
		margin-bottom: 0.5rem;
	}
	.recipes {
		max-height: 40vh;
		overflow-y: auto;
	}
	input[type='checkbox'] {
		width: auto;
	}
	code {
		display: block;
		overflow-wrap: anywhere;
		user-select: all;
	}
	footer {
		border-top: 1px solid var(--line);
		padding-top: 0.75rem;
	}
</style>
