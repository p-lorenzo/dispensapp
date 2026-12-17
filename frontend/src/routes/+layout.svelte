<script lang="ts">
	import '#lib/app.css';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { live } from '#lib/live.svelte.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { Module } from '#lib/types.ts';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	const tabs: { href: string; label: string; icon: string; module?: Module }[] = [
		{ href: '/', label: 'Settimana', icon: '🗓️' },
		{ href: '/ricette', label: 'Ricette', icon: '📖' },
		{ href: '/pets', label: 'Pets', icon: '🐾', module: 'pets' },
		{ href: '/spesa', label: 'Spesa', icon: '🛒' },
		{ href: '/altro', label: 'Altro', icon: '⚙️' }
	];
	const visibleTabs = $derived(tabs.filter((t) => !t.module || session.has(t.module)));

	// Sections that exist only for some households or people.
	const GUARDS: [prefix: string, allowed: () => boolean][] = [
		['/pets', () => session.has('pets')],
		['/dinder', () => session.has('dinder')],
		['/ricette/importa', () => session.has('imports')],
		['/admin', () => session.user?.is_admin ?? false]
	];

	const path = $derived(page.url.pathname);
	const isPublic = $derived(path === '/login' || path === '/benvenuto');
	const allowed = $derived(
		isPublic || (!!session.user && GUARDS.every(([prefix, ok]) => !path.startsWith(prefix) || ok()))
	);

	function active(href: string) {
		return href === '/' ? path === '/' : path.startsWith(href);
	}

	// Runs at startup, when the app is reopened and when the admin changes the household.
	$effect(() => {
		void live.v.household;
		if (!untrack(() => isPublic)) session.load();
	});

	$effect(() => {
		if (!session.checked || allowed) return;
		goto(session.user ? '/' : '/login');
	});

	$effect(() => {
		if (!session.identity) return;
		live.start();
		return () => live.stop();
	});
</script>

{#if isPublic || (session.checked && allowed)}
	{#if !live.online && session.user}
		<div class="offline">Sei offline: la spesa resta usabile, le modifiche si sincronizzano dopo.</div>
	{/if}
	<!-- Start over when the person or the household changes. -->
	{#key isPublic ? '' : session.identity}
		{@render children()}
	{/key}
	{#if session.user && !isPublic}
		<nav aria-label="Sezioni" style:--tabs={visibleTabs.length}>
			{#each visibleTabs as tab (tab.href)}
				<a href={tab.href} class:active={active(tab.href)} aria-current={active(tab.href) ? 'page' : undefined}>
					<span aria-hidden="true">{tab.icon}</span>
					<span>{tab.label}</span>
				</a>
			{/each}
		</nav>
	{/if}
{/if}

<style>
	nav {
		position: fixed;
		inset: auto 0 0 0;
		height: calc(var(--nav-h) + env(safe-area-inset-bottom));
		padding-bottom: env(safe-area-inset-bottom);
		display: grid;
		grid-template-columns: repeat(var(--tabs), 1fr);
		background: var(--surface);
		border-top: 1px solid var(--line);
		z-index: 10;
	}
	nav a {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 2px;
		text-decoration: none;
		font-size: 0.75rem;
		color: var(--muted);
	}
	nav a span:first-child {
		font-size: 1.3rem;
		filter: grayscale(1);
		opacity: 0.7;
	}
	nav a.active {
		color: var(--primary);
		font-weight: 600;
	}
	nav a.active span:first-child {
		filter: none;
		opacity: 1;
	}
	.offline {
		position: sticky;
		top: 0;
		z-index: 20;
		padding: calc(env(safe-area-inset-top) + 0.4rem) 1rem 0.4rem;
		background: var(--accent);
		color: #2b2620;
		font-size: 0.85rem;
		text-align: center;
	}
</style>
