/**
 * The active week, shared by the week page and the catalog (which shows
 * an "in this week" toggle on every recipe).
 */
import { api } from './api';
import type { Week } from './types';

class ActiveWeek {
	week = $state<Week | null>(null);
	ids = $derived(new Set(this.week?.entries.map((e) => e.recipe.id) ?? []));

	async load() {
		this.week = await api.get<Week>('/api/weeks/active');
		return this.week;
	}

	async toggle(recipeId: number) {
		const week = this.week ?? (await this.load());
		this.week = this.ids.has(recipeId)
			? await api.del<Week>(`/api/weeks/${week.id}/recipes/${recipeId}`)
			: await api.post<Week>(`/api/weeks/${week.id}/recipes`, { recipe_id: recipeId });
	}
}

export const activeWeek = new ActiveWeek();
