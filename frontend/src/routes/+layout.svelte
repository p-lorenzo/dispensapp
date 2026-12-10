<script lang="ts">
	import '#lib/app.css';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { api } from '#lib/api.ts';
	import { live } from '#lib/live.svelte.ts';
	import { session } from '#lib/session.svelte.ts';
	import type { User } from '#lib/types.ts';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	const tabs = [
		{ href: '/', label: 'Settimana', icon: '🗓️' },
		{ href: '/ricette', label: 'Ricette', icon: '📖' },
		{ href: '/pets', label: 'Pets', icon: '🐾' },
		{ href: '/spesa', label: 'Spesa', icon: '🛒' },
		{ href: '/altro', label: 'Altro', icon: '⚙️' }
	];

	const isLogin = $derived(page.url.pathname === '/login');

	function active(href: string) {
		const path = page.url.pathname;
		return href === '/' ? path === '/' : path.startsWith(href);
	}

	onMount(async () => {
		try {
			session.user = await api.get<User>('/api/auth/me');
		} catch {
			session.user = null;
		}
		session.checked = true;
		if (!session.user && !isLogin) await goto('/login');
	});

	$effect(() => {
		if (session.user) live.start();
		else live.stop();
	});
</script>

{#if session.checked || isLogin}
	{#if !live.online && session.user}
		<div class="offline">Sei offline: la spesa resta usabile, le modifiche si sincronizzano dopo.</div>
	{/if}
	{@render children()}
	{#if session.user && !isLogin}
		<nav aria-label="Sezioni">
			{#each tabs as tab (tab.href)}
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
		grid-template-columns: repeat(5, 1fr);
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
