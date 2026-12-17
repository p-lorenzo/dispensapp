const dayFmt = new Intl.DateTimeFormat('it-IT', { day: 'numeric', month: 'short' });
const weekdayFmt = new Intl.DateTimeFormat('it-IT', { weekday: 'long', day: 'numeric', month: 'short' });

export function weekLabel(weekStart: string, closedAt?: string | null): string {
	const start = new Date(`${weekStart}T00:00:00`);
	if (!closedAt) return `Dal ${dayFmt.format(start)}`;
	const endDate = closedAt.slice(0, 10);
	const end = new Date(`${endDate}T00:00:00`);
	return `${dayFmt.format(start)} – ${dayFmt.format(end)}`;
}

export function dayLabel(isoDate: string): string {
	const text = weekdayFmt.format(new Date(`${isoDate}T00:00:00`));
	return text.charAt(0).toUpperCase() + text.slice(1);
}

export function addDays(isoDate: string, days: number): string {
	const d = new Date(`${isoDate}T00:00:00`);
	d.setDate(d.getDate() + days);
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function weeksAgo(isoDate: string | null): string {
	if (!isoDate) return 'mai fatta';
	const diff = Date.now() - new Date(`${isoDate}T00:00:00`).getTime();
	const weeks = Math.floor(diff / (7 * 86400000));
	if (weeks <= 0) return 'questa settimana';
	if (weeks === 1) return '1 settimana fa';
	return `${weeks} settimane fa`;
}

export const SOURCE_LABEL: Record<string, string> = {
	tiktok: 'TikTok',
	youtube: 'YouTube',
	instagram: 'Instagram',
	web: 'Web',
	manual: 'Manuale'
};

function escapeHtml(s: string): string {
	return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);
}

/** Minimal, escape-first renderer for recipe steps: paragraphs, ordered and bullet lists, **bold**. */
export function renderSteps(md: string): string {
	const out: string[] = [];
	let list: 'ol' | 'ul' | null = null;
	const close = () => {
		if (list) out.push(`</${list}>`);
		list = null;
	};
	for (const raw of md.split('\n')) {
		const line = raw.trim();
		const inline = (s: string) => escapeHtml(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
		const ol = line.match(/^\d+[.)]\s+(.*)$/);
		const ul = line.match(/^[-*•]\s+(.*)$/);
		if (ol || ul) {
			const kind = ol ? 'ol' : 'ul';
			if (list !== kind) {
				close();
				out.push(`<${kind}>`);
				list = kind;
			}
			out.push(`<li>${inline((ol ?? ul)![1])}</li>`);
		} else if (!line) {
			close();
		} else {
			close();
			out.push(`<p>${inline(line)}</p>`);
		}
	}
	close();
	return out.join('');
}
