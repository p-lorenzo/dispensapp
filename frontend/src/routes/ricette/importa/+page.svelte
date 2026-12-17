<script lang="ts">
	import { goto } from '$app/navigation';
	import { api, ApiError } from '#lib/api.ts';
	import { live } from '#lib/live.svelte.ts';
	import type { ImportJob, ImportStatus } from '#lib/types.ts';

	const STATUS: Record<ImportStatus, string> = {
		queued: '⏳ In attesa: può volerci qualche ora',
		running: '⚙️ In elaborazione…',
		done: '✓ Da rivedere',
		failed: '⚠️ Non riuscita'
	};

	let url = $state('');
	let text = $state('');
	let sending = $state(false);
	let error = $state('');
	let jobs = $state<ImportJob[]>([]);
	// Text pasted to retry a failed import, by job id.
	let retryText = $state<Record<number, string>>({});

	async function load() {
		jobs = await api.get<ImportJob[]>('/api/imports');
	}

	$effect(() => {
		void live.v.imports;
		void live.v.recipes;
		load().catch(() => {});
	});

	function message(err: unknown): string {
		if (err instanceof ApiError && err.status === 422) return 'Questo non sembra un link valido.';
		if (err instanceof ApiError && err.status === 503) return "L'importazione da link non è configurata sul server.";
		return err instanceof Error ? err.message : 'Errore';
	}

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		sending = true;
		error = '';
		try {
			await api.post<ImportJob>('/api/imports', { url, text: text.trim() || null });
			url = '';
			text = '';
			await load();
		} catch (err) {
			const id = err instanceof ApiError && err.status === 409 ? (err.body as { id?: number })?.id : undefined;
			if (id) await goto(`/ricette/${id}`);
			else error = message(err);
		} finally {
			sending = false;
		}
	}

	async function retry(job: ImportJob) {
		error = '';
		try {
			await api.post(`/api/imports/${job.id}/retry`, { text: retryText[job.id]?.trim() || null });
			delete retryText[job.id];
			await load();
		} catch (err) {
			error = message(err);
		}
	}

	async function remove(job: ImportJob) {
		error = '';
		try {
			await api.del(`/api/imports/${job.id}`);
			await load();
		} catch (err) {
			error = message(err);
		}
	}

	const label = (job: ImportJob) => job.recipe_title ?? job.url.replace(/^https?:\/\/(www\.)?/, '');
</script>

<main class="page">
	<header class="row">
		<a class="icon-btn" href="/ricette" aria-label="Indietro">‹</a>
		<h1>Importa da link</h1>
	</header>

	<form class="stack" onsubmit={submit}>
		<label class="field">
			<span>Link della ricetta</span>
			<input bind:value={url} required inputmode="url" autocomplete="off" autocapitalize="off" placeholder="https://…" />
		</label>
		<p class="muted small">
			Siti di ricette, YouTube e Shorts. Da Cookidoo arrivano gli ingredienti ma non il procedimento. Per TikTok e
			Instagram incolla anche la descrizione.
		</p>
		<details>
			<summary class="small">Incolla anche il testo</summary>
			<textarea rows="5" bind:value={text} aria-label="Testo della ricetta" placeholder="Descrizione del video o testo della ricetta"
			></textarea>
		</details>
		<button class="btn primary" disabled={sending || !url.trim()}>{sending ? 'Invio…' : 'Importa'}</button>
	</form>
	{#if error}<p class="banner error" role="alert">{error}</p>{/if}

	{#if jobs.length}
		<h2>Ultime importazioni</h2>
		<ul aria-live="polite">
			{#each jobs as job (job.id)}
				<li class="card">
					<div class="spread">
						<div class="info">
							{#if job.recipe_id}
								<a href="/ricette/{job.recipe_id}">{label(job)}</a>
							{:else}
								<span>{label(job)}</span>
							{/if}
							<span class="muted small">
								{job.status === 'done' && !job.recipe_id ? 'Ricetta eliminata' : STATUS[job.status]}
							</span>
						</div>
						{#if job.status !== 'running'}
							<button class="icon-btn" onclick={() => remove(job)} aria-label="Togli {label(job)} dall'elenco">✕</button>
						{/if}
					</div>
					{#if job.status === 'failed'}
						<p class="small error">{job.error}</p>
						<textarea
							rows="3"
							bind:value={retryText[job.id]}
							aria-label="Testo della ricetta per {label(job)}"
							placeholder="Incolla qui il testo (facoltativo)"
						></textarea>
						<button class="btn small" onclick={() => retry(job)}>Riprova</button>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</main>

<style>
	form {
		margin-top: 1rem;
	}
	summary {
		cursor: pointer;
		margin-bottom: 0.5rem;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.6rem;
	}
	li {
		padding: 0.7rem 0.9rem;
	}
	.info {
		display: grid;
		gap: 0.15rem;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.error {
		color: var(--danger);
		margin: 0.5rem 0;
	}
	li .btn {
		margin-top: 0.5rem;
	}
</style>
