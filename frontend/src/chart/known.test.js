import test from 'node:test';
import assert from 'node:assert/strict';
import { baseText, chartLevels, chartMarks, figuresOnly, groupFor, groupRows, isSkip, mainRow, moveText, skipReasons } from './known.js';

const row = (o) => ({ symbol: 'AAA', board: 'main', source_label: 'Next Bull', first_date: '2026-10-07', grade: 'B', status: 'NEW', ...o });

test('a grade X stock is marked skip, never must buy', () => {
  assert.equal(chartMarks([row({ grade: 'X', must_buy: true })])[0].text, 'Next Bull · skip');
  assert.equal(chartMarks([row({ must_buy: true })])[0].text, 'Must buy · Next Bull');
  assert.equal(chartMarks([row({})])[0].text, 'Next Bull');
  assert.deepEqual(groupRows([row({ grade: 'X', must_buy: true, live: true })], 'must'), []);
  const dear = row({ above_200: true, must_above: true, live: true, on_list_today: true });      // above ₹200: its own list
  assert.deepEqual(['above', 'main', 'must'].map((g) => groupRows([dear], g).length), [1, 0, 0]);
});

test('buys in parts and the sale are each marked; nothing after the as-of day', () => {
  const r = row({ status: 'EXITED', exit_date: '2026-12-01', exit_price: 90, buy_date: '2026-10-30', buy_price: 66.15,
    tranches: [{ date: '2026-10-30', price: 66.15 }, { date: '2026-11-10', price: 70 }] });
  assert.deepEqual(chartMarks([r]).map((k) => k.text), ['Next Bull', 'Bought ₹66.15', 'Added ₹70.00', 'Sold ₹90.00']);
  assert.deepEqual(chartMarks([r], '2026-11-01').map((k) => k.text), ['Next Bull', 'Bought ₹66.15']);
  assert.deepEqual(chartMarks([row({ status: 'SKIPPED', buy_date: '2026-10-30', buy_price: 5 })]).map((k) => k.text), ['Next Bull']);
});

test('buy and stop lines follow a split; only open positions have them', () => {
  const p = { entry_adj: 50, stop_price: 80, last_close: 200 };
  const lines = chartLevels([row({ status: 'BOUGHT', position: p }), row({ status: 'EXITED', position: p })], null, 100);   // 1:2 split since
  assert.deepEqual(lines.map((l) => [l.text, l.value]), [['Your buy', 50], ['Your stop', 40]]);
  assert.deepEqual(chartLevels([], { pivot: 10, stop: 8 }, 9).map((l) => l.value), [10, 8]);
});

test('lists hold each stock once and stay on the list you are using', () => {
  const rows = [row({ status: 'BOUGHT', on_list_today: true }), row({ status: 'BOUGHT', first_date: '2026-06-01' }), row({ symbol: 'BBB', board: 'sme', on_list_today: true })];
  assert.equal(groupRows(rows, 'holdings').length, 1);
  assert.equal(groupFor(rows, 'AAA', 'main'), 'main');
  assert.equal(groupFor(rows, 'BBB', 'holdings'), 'sme');
  assert.equal(groupFor(rows, 'ZZZ', 'holdings'), 'holdings');
});

test('the holding outranks a newer signal', () => {
  assert.equal(mainRow([row({ first_date: '2026-12-01', on_list_today: true }), row({ status: 'BOUGHT' })]).status, 'BOUGHT');
  assert.equal(mainRow([]), null);
});

test('an SME signal names its base and the run so far; the rest of the same move does not repeat it', () => {
  const sme = (o) => row({ board: 'sme', source_label: 'SME buy', grade: undefined, ...o });
  assert.deepEqual([{ base: 'later', base_run: 4.4 }, { base: 'later', base_run: 22.86 }, { base: 'first', base_run: 1.5 }, { base: 'first', base_run: 3.17 }, { base: null, base_run: 9.97 }].map(baseText),
    ['Later base, after a 4.4x run', 'Later base, after a 23x run', 'First base', 'First base, after a 3.2x run', 'After a 10x run']);
  assert.ok(baseText({}) === null && baseText(null) === null && moveText({ move_since: null }) === null);
  assert.equal(moveText({ move_since: '2026-06-22' }), 'same move since 22 Jun 2026');
  const marks = chartMarks([sme({ base: 'later', base_run: 4.4 }), sme({ base: 'later', base_run: 4.7, move_since: '2026-10-07', first_date: '2026-10-08' }),
    sme({ base: 'later', base_run: 5, low_promoter: true, first_date: '2026-10-09' })]);
  assert.deepEqual(marks.map((m) => m.text), ['SME buy · later base, after a 4.4x run', 'SME buy', 'SME · skip']);
});

test('skip reasons are in plain words, unknown ones pass through', () => {
  assert.deepEqual(skipReasons({ vetoes: ['loss-making last year', 'something new'] }), ['It lost money last year', 'something new']);
  assert.deepEqual(skipReasons(null), []);
  assert.deepEqual(skipReasons({ vetoes: ['leader score 46 is under 50'] }), ['Leader score 46, under 50']);
});

test('an SME with promoters under 50% is a skip with its reason, and stays on the SME list', () => {
  const r = row({ board: 'sme', source_label: 'SME buy', grade: undefined, low_promoter: true, prom: 47.8, on_list_today: true });
  assert.ok(isSkip(r) && figuresOnly(r));
  assert.deepEqual(skipReasons(r), ['Promoters hold only 48% of it, under 50%']);
  assert.equal(chartMarks([r])[0].text, 'SME · skip');
  assert.equal(groupRows([r], 'sme').length, 1);
  assert.ok(!figuresOnly(row({ grade: 'X', vetoes: ['turnover ≥ ₹15cr (crowded)', 'institutions < 2%'] })) && !isSkip(row({})) && !isSkip(null));
});
