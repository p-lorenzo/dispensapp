/**
 * Recipe serving scaling for both structured ingredients and free-text steps.
 *
 * Mirrors backend `units.py` base-unit normalization and Italian formatting
 * (`1500 g` -> `1,5 kg`, decimal comma), plus a conservative matcher for
 * culinary quantities in Italian prose that leaves temperatures, cooking times,
 * dimensions, and per-item/per-serving notes untouched.
 */
import type { Ingredient } from './types';

interface MassVolUnit {
	kind: 'mass' | 'vol';
	base: 'g' | 'ml';
	factor: number;
}

interface CountUnit {
	kind: 'count';
	singular: string;
	plural: string;
}

type UnitSpec = MassVolUnit | CountUnit;

const UNIT_SPECS: Record<string, UnitSpec> = {};

function addMassVol(kind: 'mass' | 'vol', base: 'g' | 'ml', factor: number, ...aliases: string[]) {
	for (const alias of aliases) UNIT_SPECS[alias] = { kind, base, factor };
}

function addCount(singular: string, plural: string, ...aliases: string[]) {
	UNIT_SPECS[singular] = { kind: 'count', singular, plural };
	UNIT_SPECS[plural] = { kind: 'count', singular, plural };
	for (const alias of aliases) UNIT_SPECS[alias] = { kind: 'count', singular, plural };
}

addMassVol('mass', 'g', 1, 'g', 'gr', 'grammo', 'grammi');
addMassVol('mass', 'g', 1000, 'kg', 'kilo', 'chilo', 'chili', 'chilogrammo', 'chilogrammi');
addMassVol('vol', 'ml', 1, 'ml', 'millilitro', 'millilitri');
addMassVol('vol', 'ml', 10, 'cl', 'centilitro', 'centilitri');
addMassVol('vol', 'ml', 100, 'dl', 'decilitro', 'decilitri');
addMassVol('vol', 'ml', 1000, 'l', 'lt', 'litro', 'litri');

addCount('cucchiaio', 'cucchiai', 'tbsp');
addCount('cucchiaino', 'cucchiaini', 'tsp');
addCount('spicchio', 'spicchi');
addCount('foglia', 'foglie');
addCount('rametto', 'rametti');
addCount('tazza', 'tazze');
addCount('bicchiere', 'bicchieri');
addCount('mazzetto', 'mazzetti');
addCount('mazzo', 'mazzi');
addCount('barattolo', 'barattoli');
addCount('scatola', 'scatole');
addCount('lattina', 'lattine');
addCount('vasetto', 'vasetti');
addCount('fetta', 'fette');
addCount('pizzico', 'pizzichi');
addCount('presa', 'prese');

const UNICODE_FRACTIONS: Record<string, number> = {
	'¼': 0.25,
	'½': 0.5,
	'¾': 0.75,
	'⅓': 1 / 3,
	'⅔': 2 / 3
};

function roundQty(n: number): number {
	const rounded = Math.round(n * 100) / 100;
	return Object.is(rounded, -0) ? 0 : rounded;
}

/** Format a number using Italian decimal comma, trimming trailing zeroes. */
export function formatNumber(n: number): string {
	const r = roundQty(n);
	return String(r).replace('.', ',');
}

function toBase(qty: number, unit: string | null): { qty: number; unit: string | null; spec?: UnitSpec } {
	if (!unit) return { qty, unit: null };
	const key = unit.trim().toLowerCase().replace(/\.$/, '');
	const spec = UNIT_SPECS[key];
	if (spec && (spec.kind === 'mass' || spec.kind === 'vol')) {
		return { qty: qty * spec.factor, unit: spec.base, spec };
	}
	return { qty, unit: unit.trim(), spec };
}

function chooseUnitLabel(qty: number, unit: string | null, spec?: UnitSpec, inflect = false): string | null {
	if (!unit) return null;
	if (inflect && spec?.kind === 'count') {
		return Math.abs(qty - 1) < 1e-6 ? spec.singular : spec.plural;
	}
	return unit;
}

/** Format a quantity + unit for human display, mirroring backend `units.format_qty`. */
export function formatQty(qty: number | null, unit: string | null, { inflect = false } = {}): string {
	if (qty === null) return unit ?? '';
	const base = toBase(qty, unit);
	let displayQty = base.qty;
	let displayUnit = base.unit;
	if (displayUnit === 'g' && displayQty >= 1000) {
		displayQty = displayQty / 1000;
		displayUnit = 'kg';
	} else if (displayUnit === 'ml' && displayQty >= 1000) {
		displayQty = displayQty / 1000;
		displayUnit = 'l';
	} else {
		displayUnit = chooseUnitLabel(displayQty, displayUnit, base.spec, inflect);
	}
	const num = formatNumber(displayQty);
	return displayUnit ? `${num} ${displayUnit}` : num;
}

/** Scale a single structured recipe ingredient quantity by `factor`. */
export function scaleIngredientQty(
	ing: Pick<Ingredient, 'qty' | 'unit' | 'display_qty'>,
	factor: number
): string {
	if (Math.abs(factor - 1) < 1e-9 || ing.qty === null) {
		return ing.display_qty || 'q.b.';
	}
	return formatQty(ing.qty * factor, ing.unit) || 'q.b.';
}

/** Format a scale multiplier compactly, e.g. `×6`, `×1,5`, `×0,5`. */
export function formatFactor(factor: number): string {
	return `×${formatNumber(factor)}`;
}

// --- Free-text scaling (steps_md & ingredient notes) --------------------------

function escapeRegex(s: string): string {
	return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function parseNumberToken(raw: string): number | null {
	const trimmed = raw.trim();
	if (trimmed in UNICODE_FRACTIONS) return UNICODE_FRACTIONS[trimmed];
	if (trimmed.includes('/')) {
		const [a, b] = trimmed.split('/').map(Number);
		return b ? a / b : null;
	}
	const val = Number(trimmed.replace(',', '.'));
	return Number.isFinite(val) ? val : null;
}

function italianWordVariants(word: string): string[] {
	const out = [word];
	if (word === 'uovo') return ['uovo', 'uova'];
	if (word === 'uova') return ['uova', 'uovo'];
	if (word.length < 4) return out;
	if (word.endsWith('che')) out.push(word.slice(0, -3) + 'ca');
	else if (word.endsWith('ghe')) out.push(word.slice(0, -3) + 'ga');
	else if (word.endsWith('chi')) out.push(word.slice(0, -3) + 'co');
	else if (word.endsWith('ghi')) out.push(word.slice(0, -3) + 'go');
	else if (word.endsWith('ca')) out.push(word.slice(0, -2) + 'che');
	else if (word.endsWith('ga')) out.push(word.slice(0, -2) + 'ghe');
	else if (word.endsWith('co')) out.push(word.slice(0, -2) + 'chi');
	else if (word.endsWith('go')) out.push(word.slice(0, -2) + 'ghi');
	else if (word.endsWith('io')) out.push(word.slice(0, -2) + 'i');
	else if (word.endsWith('a')) out.push(word.slice(0, -1) + 'e');
	else if (word.endsWith('e')) {
		out.push(word.slice(0, -1) + 'a');
		out.push(word.slice(0, -1) + 'i');
	} else if (word.endsWith('o')) out.push(word.slice(0, -1) + 'i');
	else if (word.endsWith('i')) {
		out.push(word.slice(0, -1) + 'o');
		out.push(word.slice(0, -1) + 'e');
	}
	return out;
}

const IGNORED_INGREDIENT_WORDS = new Set(['sale', 'pepe', 'olio', 'acqua', 'aceto']);

function buildIngredientAlternation(ingredientNames: string[]): string[] {
	const terms = new Set<string>();
	for (const raw of ingredientNames) {
		const normalized = raw.trim().toLowerCase().replace(/\s+/g, ' ');
		if (normalized.length < 3 || IGNORED_INGREDIENT_WORDS.has(normalized)) continue;
		const words = normalized.split(' ');
		if (words.length === 1) {
			for (const v of italianWordVariants(words[0])) terms.add(v);
		} else if (words.length === 2) {
			terms.add(normalized);
			// Also include the head noun if specific enough (e.g. "cipolla rossa" -> "cipolla/cipolle").
			if (words[0].length >= 4 && !IGNORED_INGREDIENT_WORDS.has(words[0])) {
				for (const v of italianWordVariants(words[0])) terms.add(v);
			}
		}
	}
	return [...terms].sort((a, b) => b.length - a.length);
}

const UNIT_KEYS = Object.keys(UNIT_SPECS).sort((a, b) => b.length - a.length);
const NUM_PATTERN = String.raw`(?:\d+\/\d+|\d+(?:[.,]\d+)?|[¼½¾⅓⅔])`;
const RANGE_PATTERN = String.raw`(${NUM_PATTERN})(?:\s*([-–—])\s*(${NUM_PATTERN}))?`;

const PRECEDED_BY_FORBIDDEN = /[a-zA-ZÀ-ÿ0-9.,/×x\-–—#°]$/;
const PRECEDED_BY_LABEL = /(?:vel\.?|passo|step|fase|n°|×\d+\s*=)\s*$/i;
const FOLLOWED_BY_PER_SERVING = /^\s*(?:per|ogni)\s+\d+/i;
const FOLLOWED_BY_PER_ITEM_CLAUSE =
	/^[^.\n;)]{0,45}\b(?:ciascun[aoe]|ognun[ao]|l['’]un[ao]|a\s+testa|per\s+ogni|per\s+porzion[ei]|per\s+person[ae])\b/i;

function formatScaledMatch(
	first: number,
	second: number | null,
	dash: string | undefined,
	unitToken: string,
	isKnownUnit: boolean,
	factor: number
): string {
	const sep = dash ?? '–';
	if (!isKnownUnit) {
		// Ingredient count match, e.g. "1-2 cipolle" -> "3-6 cipolle".
		const a = formatNumber(first * factor);
		if (second !== null) {
			return `${a}${sep}${formatNumber(second * factor)} ${unitToken}`;
		}
		return `${a} ${unitToken}`;
	}

	const aBase = toBase(first * factor, unitToken);
	if (second === null) {
		return formatQty(first * factor, unitToken, { inflect: true });
	}
	const bBase = toBase(second * factor, unitToken);
	// If both ends share the same display unit (e.g. both g or both kg), render "120–160 g" or "1,2–1,6 kg".
	if (aBase.unit === 'g' || aBase.unit === 'ml') {
		const big = aBase.unit === 'g' ? 'kg' : 'l';
		if (aBase.qty >= 1000 && bBase.qty >= 1000) {
			return `${formatNumber(aBase.qty / 1000)}${sep}${formatNumber(bBase.qty / 1000)} ${big}`;
		}
		if (aBase.qty < 1000 && bBase.qty < 1000) {
			return `${formatNumber(aBase.qty)}${sep}${formatNumber(bBase.qty)} ${aBase.unit}`;
		}
		return `${formatQty(first * factor, unitToken)}${sep}${formatQty(second * factor, unitToken)}`;
	}
	const label = chooseUnitLabel(bBase.qty, bBase.unit, bBase.spec, true);
	return label ? `${formatNumber(aBase.qty)}${sep}${formatNumber(bBase.qty)} ${label}` : `${formatNumber(aBase.qty)}${sep}${formatNumber(bBase.qty)}`;
}

export interface TextSegment {
	text: string;
	original?: string;
}

/**
 * Split `text` into literal and scaled segments for culinary quantities.
 * Unchanged when `factor` is 1.
 */
export function scaleTextSegments(
	text: string,
	factor: number,
	ingredientNames: string[] = []
): TextSegment[] {
	if (!text || Math.abs(factor - 1) < 1e-9) {
		return [{ text }];
	}

	const ingTerms = buildIngredientAlternation(ingredientNames);
	const unitAlt = UNIT_KEYS.map(escapeRegex).join('|');
	const allTokens = ingTerms.length
		? `${unitAlt}|${ingTerms.map(escapeRegex).join('|')}`
		: unitAlt;
	// Single-letter units (`g`, `l`) require a word boundary and must not precede an apostrophe ("l'una").
	const regex = new RegExp(`${RANGE_PATTERN}\\s*(${allTokens})(?![a-zA-ZÀ-ÿ°'’])`, 'gi');

	const segments: TextSegment[] = [];
	let cursor = 0;

	for (const match of text.matchAll(regex)) {
		const start = match.index!;
		const full = match[0];
		const end = start + full.length;
		const [, rawA, dash, rawB, unitToken] = match;
		const unitKey = unitToken.toLowerCase();
		const isKnownUnit = unitKey in UNIT_SPECS;

		// Require whitespace before multi-letter ingredient names and avoid glues like "200g" matching non-units.
		if (!isKnownUnit && /^\d/.test(full) && !/\s/.test(full.slice(0, full.length - unitToken.length))) {
			continue;
		}
		// Never scale a bare ingredient count if preceded by a preposition like "200 g di cipolle" (handled above) or "1."
		const before = text.slice(Math.max(0, start - 20), start);
		if (PRECEDED_BY_FORBIDDEN.test(before) || PRECEDED_BY_LABEL.test(before)) {
			continue;
		}
		// Avoid scaling step numbers at start of line if somehow followed by an ingredient word (e.g. "1. Cipolle").
		if (start === 0 && /^\d+\s/.test(full) && !isKnownUnit) {
			continue;
		}
		// Context guards: skip explicit per-serving ("40 ml per 2 porzioni") or per-item ("25 g ciascuna") phrases.
		const after = text.slice(end, end + 60);
		if (FOLLOWED_BY_PER_SERVING.test(after) || FOLLOWED_BY_PER_ITEM_CLAUSE.test(after)) {
			continue;
		}
		// Skip already-scaled parenthetical notes like "(×6 = 250 g)".
		const openParen = text.lastIndexOf('(', start);
		const closeParen = text.lastIndexOf(')', start);
		if (openParen > closeParen && /[×x]\s*\d+\s*[:=]/.test(text.slice(openParen, start))) {
			continue;
		}

		const first = parseNumberToken(rawA);
		const second = rawB ? parseNumberToken(rawB) : null;
		if (first === null || (rawB && second === null)) continue;

		const scaled = formatScaledMatch(first, second, dash, unitToken, isKnownUnit, factor);
		if (scaled === full) continue;

		if (start > cursor) segments.push({ text: text.slice(cursor, start) });
		segments.push({ text: scaled, original: full });
		cursor = end;
	}

	if (cursor < text.length) segments.push({ text: text.slice(cursor) });
	return segments.length ? segments : [{ text }];
}

/** Plain-text helper for scaling quantities inside ingredient notes. */
export function scaleText(text: string, factor: number, ingredientNames: string[] = []): string {
	return scaleTextSegments(text, factor, ingredientNames)
		.map((s) => s.text)
		.join('');
}
