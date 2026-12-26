import test from 'node:test';
import assert from 'node:assert/strict';
import * as m from './math.js';

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} is not ${b}`);
const bar = (d, o, h, l, c, v = 100) => ({ timestamp: m.toTs(d), open: o, high: h, low: l, close: c, volume: v });
const closes = (xs) => xs.map((c, i) => ({ timestamp: i * 864e5, open: c, high: c + 1, low: c - 1, close: c, volume: 10 }));

test('weekly bars run Saturday to Friday and are dated at the last session', () => {
  const b = [bar('2026-12-17', 1, 5, 1, 2), bar('2026-12-18', 2, 9, 2, 3), bar('2026-12-19', 3, 4, 2, 4),   // Thu, Fri, Sat
    bar('2026-12-21', 4, 6, 3, 5), bar('2026-12-24', 5, 7, 1, 6)];
  const w = m.resample(b, 'W');
  assert.deepEqual(w.map((x) => m.toDate(x.timestamp)), ['2026-12-18', '2026-12-24']);
  assert.deepEqual([w[0].open, w[0].high, w[0].low, w[0].close, w[0].volume], [1, 9, 1, 3, 200]);
  assert.deepEqual([w[1].open, w[1].high, w[1].low, w[1].close, w[1].volume], [3, 7, 1, 6, 300]);
  assert.equal(b[0].high, 5, 'the daily bars stay untouched');
});

test('monthly bars', () => {
  const w = m.resample([bar('2026-11-30', 1, 2, 1, 2), bar('2026-12-01', 2, 3, 2, 3), bar('2026-12-24', 3, 8, 3, 7)], 'M');
  assert.deepEqual(w.map((x) => [m.toDate(x.timestamp), x.close]), [['2026-11-30', 2], ['2026-12-24', 7]]);
});

test('a date falls in the bar that ends on or after it', () => {
  const b = [bar('2026-12-18', 1, 1, 1, 1), bar('2026-12-24', 1, 1, 1, 1)];
  assert.equal(m.barAt(b, '2026-12-18'), 0);
  assert.equal(m.barAt(b, '2026-12-21'), 1);
  assert.equal(m.barAt(b, '2026-12-25'), -1);
});

test('range buttons count bars back from the last session', () => {
  const b = ['2025-12-31', '2026-01-01', '2026-06-24', '2026-11-23', '2026-11-24', '2026-12-24'].map((d) => bar(d, 1, 1, 1, 1));
  assert.equal(m.barsInRange(b, '1M'), 2);
  assert.equal(m.barsInRange(b, '6M'), 4);
  assert.equal(m.barsInRange(b, 'YTD'), 5);
  assert.equal(m.barsInRange(b, '1Y'), 6);
  assert.equal(m.barsInRange(b, 'ALL'), 6);
  const e = ['2026-09-29', '2026-09-30', '2026-12-31'].map((d) => bar(d, 1, 1, 1, 1));
  assert.equal(m.barsInRange(e, '3M'), 2);
});

test('averages wait for enough history', () => {
  assert.deepEqual(m.sma([1, 2, 3, 4], 3), [, , 2, 3]);        // eslint-disable-line no-sparse-arrays
  assert.equal(m.ema([1, 2, 3, 6], 3)[3], 4);
  assert.equal(m.ema([1, 2], 3)[1], undefined);
});

test('RSI matches the published Wilder example', () => {
  const c = [44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433, 46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028];
  const r = m.rsi(closes(c), 14);
  assert.equal(r[13], undefined);
  near(r[14], 70.53, 0.02);
  near(r[15], 66.32, 0.02);
});

test('MACD histogram is the line less its signal', () => {
  const r = m.macd(closes(Array.from({ length: 60 }, (_, i) => 100 + i)), 12, 26, 9);
  assert.equal(r[24].macd, undefined);
  near(r[59].macd, 7); near(r[59].signal, 7); near(r[59].hist, 0);
});

test('Bollinger bands, Supertrend, highs and lows, stochastic, ADX', () => {
  const up = closes(Array.from({ length: 80 }, (_, i) => 100 + i));
  const b = m.bollinger(closes([1, 3, 1, 3]), 4, 2)[3];
  near(b.up, 4); near(b.dn, 0);
  assert.ok(m.supertrend(up, 10, 3)[79].rise < up[79].close);
  const crash = m.supertrend([...up, ...closes([60, 58, 56])], 10, 3);
  assert.ok(crash[82].fall > 56 && crash[82].rise === undefined);
  assert.deepEqual(m.highLow(up, 5)[79], { hi: 180, lo: 174 });
  assert.deepEqual(m.highLow(up, 100)[79], {});
  assert.ok(m.stochastic(up, 14, 3, 3)[79].k > 90);
  const a = m.adx(up, 14)[79];
  near(a.adx, 100); near(a.mdi, 0);
});

test('Heikin Ashi', () => {
  const h = m.heikinAshi([bar('2026-12-23', 10, 12, 8, 11), bar('2026-12-24', 11, 15, 10, 14)]);
  near(h[0].close, 10.25); near(h[0].open, 10.5); near(h[1].open, 10.375); near(h[1].close, 12.5);
});

test('drawings follow a later split, and only a split', () => {
  const saved = { ref: { date: '2026-12-24', close: 100 }, items: [{ name: 'x', points: [{ timestamp: 1, value: 80 }] }] };
  assert.equal(m.rebase(saved, [bar('2026-12-24', 50, 50, 50, 50)])[0].points[0].value, 40);
  assert.equal(m.rebase(saved, [bar('2026-12-24', 1, 1, 1, 100.5)])[0].points[0].value, 80);
  assert.equal(m.rebase(saved, [bar('2026-12-23', 1, 1, 1, 50)])[0].points[0].value, 80);
});

test('Indian units', () => {
  assert.deepEqual([12345678, 340000, 12500, 950].map(m.shortNumber), ['1.23Cr', '3.40L', '12.5K', '950']);
});

test('labels are pushed away from the bars only where they would touch', () => {
  const at = (x, y) => ({ x, y, w: 50 });
  assert.deepEqual(m.place([at(0, 100), at(30, 100), at(200, 100)], 1), [100, 127, 100]);
  assert.deepEqual(m.place([at(0, 100), at(30, 90)], 1), [100, 127]);            // a different height, still touching
  assert.deepEqual(m.place([at(0, 100), at(30, 60)], 1), [100, 60]);
  assert.deepEqual(m.place([at(0, 100), at(0, 100), at(0, 110)], -1), [100, 73, 46]);
});
