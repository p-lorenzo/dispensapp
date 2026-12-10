<script lang="ts">
	let { src, alt = '', size = 64, icon = '🍲' }: { src: string | null; alt?: string; size?: number; icon?: string } =
		$props();
</script>

{#if src}
	<img {src} {alt} loading="lazy" style:width="{size}px" style:height="{size}px" />
{:else}
	<div class="ph" style:width="{size}px" style:height="{size}px" aria-hidden="true">{icon}</div>
{/if}

<style>
	img,
	.ph {
		flex: none;
		border-radius: 10px;
		object-fit: cover;
		background: var(--surface-2);
	}
	.ph {
		display: grid;
		place-items: center;
		font-size: 1.6rem;
	}
</style>
