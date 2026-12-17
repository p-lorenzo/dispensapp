// Mirrors backend/src/dispensapp/api/schemas.py.

export type SourceType = 'tiktok' | 'instagram' | 'youtube' | 'web' | 'manual';
export type RecipeKind = 'human' | 'pet';
export type RecipeStatus = 'draft' | 'ready';
export type ItemSource = 'recipe' | 'recurring' | 'manual';
export type RecurringMode = 'auto' | 'suggest';
export type MealSlot = 'lunch' | 'dinner';

export type Module = 'pets' | 'dinder' | 'imports';

export interface Household {
	id: number;
	name: string;
	/** Servings of one meal at home. */
	servings: number;
	modules: Module[];
}

export interface User {
	id: number;
	username: string;
	display_name: string;
	has_api_token: boolean;
	is_admin: boolean;
	household: Household;
}

export interface Account {
	id: number;
	username: string;
	display_name: string;
	is_admin: boolean;
	/** Invited, no password chosen yet. */
	pending: boolean;
	disabled: boolean;
	link_expires_at: string | null;
}

export interface AccountLink {
	token: string;
	expires_at: string;
}

export interface AdminHousehold extends Household {
	disabled: boolean;
	created_at: string;
	recipes: number;
	products: number;
	weeks: number;
	members: Account[];
}

export interface LinkPreview {
	username: string;
	display_name: string;
	household: string;
	is_invite: boolean;
}

export interface Product {
	id: number;
	name: string;
	label: string;
	aisle: string | null;
	is_pantry_staple: boolean;
}

export interface RecipeSummary {
	id: number;
	kind: RecipeKind;
	title: string;
	source_type: SourceType;
	source_url: string | null;
	image_url: string | null;
	prep_minutes: number | null;
	servings: number | null;
	tags: string[];
	status: RecipeStatus;
	/** Side dish (contorno): planned in its own section, not counted as a meal. */
	is_side: boolean;
	last_planned: string | null;
}

export interface Ingredient {
	product_id: number;
	name: string;
	aisle: string | null;
	is_pantry_staple: boolean;
	qty: number | null;
	unit: string | null;
	note: string | null;
	raw_text: string | null;
	display_qty: string;
}

export interface Recipe extends RecipeSummary {
	steps_md: string;
	notes: string;
	ingredients: Ingredient[];
	created_at: string;
	updated_at: string;
}

export interface IngredientInput {
	name: string;
	qty: number | null;
	unit: string | null;
	note: string | null;
}

export interface RecipeInput {
	title: string;
	kind?: RecipeKind;
	source_type: SourceType;
	source_url: string | null;
	servings: number | null;
	prep_minutes: number | null;
	steps_md: string;
	notes: string;
	tags: string[];
	status: RecipeStatus;
	is_side: boolean;
	ingredients: IngredientInput[];
	image_url?: string | null;
}

export type ImportStatus = 'queued' | 'running' | 'done' | 'failed';

export interface ImportJob {
	id: number;
	url: string;
	status: ImportStatus;
	error: string | null;
	recipe_id: number | null;
	recipe_title: string | null;
	created_at: string;
}

export interface PlanEntry {
	recipe: RecipeSummary;
	servings: number;
	/** Plan units: days for pet recipes, household meals for human ones. */
	units: number;
	/** Units already prepared; `cooked` is true once all of them are. */
	cooked_units: number;
	cooked: boolean;
	added_by: string | null;
}

export interface Week {
	id: number;
	week_start: string;
	closed_at: string | null;
	is_active: boolean;
	entries: PlanEntry[];
	open_items: number;
	/** Plan servings step: every entry is a multiple of this. */
	household_servings: number;
}

export interface WeekBrief {
	id: number;
	week_start: string;
	closed_at: string | null;
	recipes: number;
}

export interface RecipeRef {
	id: number;
	title: string;
	kind: RecipeKind;
}

export interface ShoppingItem {
	id: number;
	product_id: number;
	label: string;
	aisle: string | null;
	qty: number | null;
	unit: string | null;
	display_qty: string;
	source: ItemSource;
	for_pets: boolean;
	recipes: RecipeRef[];
	checked: boolean;
	checked_by: string | null;
	updated_at: string;
}

export interface ShoppingSection {
	aisle: string;
	items: ShoppingItem[];
}

export interface Shopping {
	week_id: number;
	week_start: string;
	closed_at: string | null;
	sections: ShoppingSection[];
	suggestions: { recurring_id: number; product_id: number; label: string; display_qty: string }[];
	pantry_check: { product_id: number; label: string; recipes: RecipeRef[] }[];
}

export interface Recurring {
	id: number;
	product_id: number;
	label: string;
	aisle: string | null;
	qty: number | null;
	unit: string | null;
	display_qty: string;
	mode: RecurringMode;
}

export interface DinderCard {
	recipe: RecipeSummary;
	servings: number;
	units: number;
	cooked_units: number;
	cooked: boolean;
	ingredients: string[];
}

export interface DinderSlot {
	meal_slot: MealSlot;
	total_mains: number;
	total_sides: number;
	voted_count: number;
	total_count: number;
	can_undo: boolean;
	my_completed: boolean;
	results_ready: boolean;
	household_ready: boolean;
	waiting_for: string[];
	current_round: 'mains' | 'sides' | null;
	remaining_mains: DinderCard[];
	remaining_sides: DinderCard[];
	matched_mains: DinderCard[] | null;
	matched_sides: DinderCard[] | null;
}

export interface DinderToday {
	week_id: number;
	day: string;
	household_ready: boolean;
	members: string[];
	lunch: DinderSlot;
	dinner: DinderSlot;
}
