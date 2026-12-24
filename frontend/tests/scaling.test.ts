import assert from 'node:assert/strict';
import test from 'node:test';
import { formatQty, scaleIngredientQty, scaleText } from '../src/lib/scaling.ts';
import { renderSteps } from '../src/lib/format.ts';

test('formatQty converts mass/volume units and formats Italian decimals', () => {
	assert.equal(formatQty(250, 'g'), '250 g');
	assert.equal(formatQty(1500, 'g'), '1,5 kg');
	assert.equal(formatQty(0.5, 'kg'), '500 g');
	assert.equal(formatQty(1200, 'ml'), '1,2 l');
	assert.equal(formatQty(0.25, 'l'), '250 ml');
	assert.equal(formatQty(20, 'cl'), '200 ml');
	assert.equal(formatQty(1, 'cucchiaio', { inflect: true }), '1 cucchiaio');
	assert.equal(formatQty(3, 'cucchiaio', { inflect: true }), '3 cucchiai');
	assert.equal(formatQty(null, null), '');
});

test('scaleIngredientQty scales structured ingredients cleanly', () => {
	assert.equal(scaleIngredientQty({ qty: 100, unit: 'g', display_qty: '100 g' }, 6), '600 g');
	assert.equal(scaleIngredientQty({ qty: 200, unit: 'ml', display_qty: '200 ml' }, 6), '1,2 l');
	assert.equal(scaleIngredientQty({ qty: 0.5, unit: 'spicchio', display_qty: '0,5 spicchio' }, 6), '3 spicchio');
	assert.equal(scaleIngredientQty({ qty: null, unit: null, display_qty: '' }, 6), 'q.b.');
	assert.equal(scaleIngredientQty({ qty: 42, unit: 'g', display_qty: '42 g' }, 1), '42 g');
});

test('scaleText scales culinary units, ranges, fractions, and ingredient counts', () => {
	assert.equal(scaleText('Mescola 60 ml di acqua calda con 1 cucchiaio di olio.', 2), 'Mescola 120 ml di acqua calda con 2 cucchiai di olio.');
	assert.equal(scaleText('Aggiungi 60-80 g di tofu e 3-4 cucchiai di olio.', 2), 'Aggiungi 120-160 g di tofu e 6-8 cucchiai di olio.');
	assert.equal(scaleText('Aggiungi 500-750 g di farina.', 2), '1-1,5 kg di farina.'.replace(/^/, 'Aggiungi '));
	assert.equal(scaleText('Metti 1/2 cucchiaino di sale e ½ tazza di brodo.', 4), 'Metti 2 cucchiaini di sale e 2 tazze di brodo.');
	assert.equal(scaleText("Lessali con 1 spicchio d'aglio e 2 foglie di alloro.", 3), "Lessali con 3 spicchi d'aglio e 6 foglie di alloro.");
	assert.equal(scaleText('Affetta sottili 1-2 cipolle e cuocile.', 3, ['Cipolla']), 'Affetta sottili 3-6 cipolle e cuocile.');
	assert.equal(scaleText('gravy (10 g roux + 10 g freddissimo)', 6), 'gravy (60 g roux + 60 g freddissimo)');
});

test('scaleText preserves temperatures, times, dimensions, per-item and per-serving notes', () => {
	const text = [
		'Cuoci a 180 °C per 30 minuti (o 20 a 30 minuti) a vel. 6-7.',
		'Stendi a 1–1,2 cm lasciando 2–3 cm di bordo.',
		'Versate la farina 0 e la farina integrale.',
		'Forma le polpette, circa 25 g di impasto ciascuna.',
		'Metti 1-2 cucchiai abbondanti di ripieno su ognuna.',
		'Taglia 1 l\'una a metà.',
		'Ammolla in acqua calda (~40 ml per 2 porzioni; ~240 ml per 12).',
		'Taglia la quota (80 g ogni 2 porzioni) a cubetti.',
		'impasto, al naturale tritato finissimo (×6 = 250 g)'
	].join('\n');
	assert.equal(scaleText(text, 6, ['Farina', 'Funghi champignon']), text);
});

test('renderSteps escapes HTML first, supports headings/italic, and marks scaled doses', () => {
	const html = renderSteps('### Fase 1\n1. Aggiungi **60 ml** di acqua e <script>alert(1)</script> *calda*.', {
		scaleFactor: 2,
		ingredientNames: ['Acqua']
	});
	assert.ok(html.includes('<h3>Fase 1</h3>'));
	assert.ok(html.includes('<strong><mark class="scaled" title="Dose base: 60 ml">120 ml</mark></strong>'));
	assert.ok(html.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
	assert.ok(html.includes('<em>calda</em>'));
});
