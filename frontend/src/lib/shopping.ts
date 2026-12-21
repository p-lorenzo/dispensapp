import type { Shopping, ShoppingItem, ShoppingSection } from './types';

export interface ToggleOverride {
	checked: boolean;
	updated_at: string;
}

function compareLabel(a: ShoppingItem, b: ShoppingItem): number {
	const byName = a.label.localeCompare(b.label, 'it', { sensitivity: 'base' });
	if (byName !== 0) return byName;
	return Number(a.for_pets) - Number(b.for_pets);
}

function parseUtcMs(iso: string): number {
	const normalized = /(?:Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`;
	const ms = Date.parse(normalized);
	return Number.isNaN(ms) ? 0 : ms;
}

/**
 * Split shopping sections into unchecked items kept inside their aisle sections
 * and all checked items gathered at the bottom of the list (most recently checked first).
 */
export function partitionShopping(sections: ShoppingSection[]): {
	openSections: ShoppingSection[];
	checkedItems: ShoppingItem[];
} {
	const openSections: ShoppingSection[] = [];
	const checkedItems: ShoppingItem[] = [];

	for (const section of sections) {
		const open: ShoppingItem[] = [];
		for (const item of section.items) {
			if (item.checked) checkedItems.push(item);
			else open.push(item);
		}
		if (open.length) {
			open.sort(compareLabel);
			openSections.push({ aisle: section.aisle, items: open });
		}
	}

	checkedItems.sort((a, b) => parseUtcMs(b.updated_at) - parseUtcMs(a.updated_at) || compareLabel(a, b));
	return { openSections, checkedItems };
}

/** Format unchecked items as one plain-text line per item (ready to paste into a Google Keep checklist). */
export function formatOpenItemsText(openSections: ShoppingSection[]): string {
	const lines: string[] = [];
	for (const section of openSections) {
		for (const item of section.items) {
			const suffix = [item.for_pets ? '[Pets]' : '', item.display_qty ? `(${item.display_qty})` : '']
				.filter(Boolean)
				.join(' ');
			lines.push(suffix ? `${item.label} ${suffix}` : item.label);
		}
	}
	return lines.join('\n');
}

/** Overlay in-flight optimistic toggles on top of a freshly fetched list so SSE reloads never clobber them. */
export function applyToggleOverrides(data: Shopping, overrides: ReadonlyMap<number, ToggleOverride>): Shopping {
	if (!overrides.size) return data;
	return {
		...data,
		sections: data.sections.map((section) => ({
			...section,
			items: section.items.map((item) => {
				const override = overrides.get(item.id);
				return override ? { ...item, checked: override.checked, updated_at: override.updated_at } : item;
			})
		}))
	};
}

/** Copy plain text to the clipboard, falling back to execCommand on plain-HTTP LAN origins. */
export async function copyPlainText(text: string): Promise<boolean> {
	if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
		try {
			await navigator.clipboard.writeText(text);
			return true;
		} catch {
			/* fall through to textarea fallback */
		}
	}
	if (typeof document === 'undefined') return false;
	const textarea = document.createElement('textarea');
	textarea.value = text;
	textarea.setAttribute('readonly', '');
	textarea.style.position = 'fixed';
	textarea.style.opacity = '0';
	textarea.style.pointerEvents = 'none';
	document.body.appendChild(textarea);
	textarea.select();
	textarea.setSelectionRange(0, text.length);
	try {
		return document.execCommand('copy');
	} catch {
		return false;
	} finally {
		document.body.removeChild(textarea);
	}
}
