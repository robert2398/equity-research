// Chart arithmetic without any drawing: bars, timeframes and indicators. Tested by math.test.js.

export const toTs = (d) => Date.parse(`${d}T00:00:00Z`);
export const toDate = (ts) => new Date(ts).toISOString().slice(0, 10);
const DAY = 864e5;

/** Daily bars from /api/stock: rs = price against the Nifty 500, where the two overlap. */
export function toBars(data) {
  const rs = data.rs?.n500;
  const ratio = new Map(rs ? rs.dates.map((d, i) => [d, rs.ratio[i]]) : []);
  const { open, high, low, close } = data.ohlc;
  return data.dates.map((d, i) => ({ timestamp: toTs(d), open: open[i], high: high[i], low: low[i],
    close: close[i], volume: data.volume[i], rs: ratio.get(d) }));
}

/** Weekly (Saturday to Friday, as on the server) or monthly bars, each dated at its last session. */
export function resample(bars, tf) {
  if (tf !== 'W' && tf !== 'M') return bars;
  const key = tf === 'W' ? (t) => Math.floor((t / DAY + 5) / 7)      // day 0 was a Thursday, so this turns over on Saturdays
    : (t) => { const d = new Date(t); return d.getUTCFullYear() * 12 + d.getUTCMonth(); };
  const out = [];
  let last = null;
  for (const b of bars) {
    const k = key(b.timestamp);
    if (k !== last) { out.push({ ...b }); last = k; continue; }
    const o = out[out.length - 1];
    o.high = Math.max(o.high, b.high); o.low = Math.min(o.low, b.low);
    o.close = b.close; o.volume += b.volume; o.timestamp = b.timestamp;
    if (b.rs != null) o.rs = b.rs;
  }
  return out;
}

export function heikinAshi(bars) {
  let po; let pc;
  return bars.map((b) => {
    const close = (b.open + b.high + b.low + b.close) / 4;
    const open = po == null ? (b.open + b.close) / 2 : (po + pc) / 2;
    po = open; pc = close;
    return { ...b, open, close, high: Math.max(b.high, open, close), low: Math.min(b.low, open, close) };
  });
}

/** The bar that holds a date: the first one ending on or after it. -1 when it is later than the chart. */
export function barAt(bars, date) {
  const t = toTs(date);
  let lo = 0; let hi = bars.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (bars[m].timestamp < t) lo = m + 1; else hi = m; }
  return lo < bars.length ? lo : -1;
}

const MONTHS = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12, '3Y': 36, '5Y': 60 };
/** How many bars a range button shows. */
export function barsInRange(bars, range) {
  if (!bars.length || range === 'ALL') return bars.length;
  const end = new Date(bars[bars.length - 1].timestamp);
  let from;
  if (range === 'YTD') from = Date.UTC(end.getUTCFullYear(), 0, 1);
  else {
    const months = end.getUTCFullYear() * 12 + end.getUTCMonth() - (MONTHS[range] || 12);
    const y = Math.floor(months / 12); const m = months % 12;
    const lastDay = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();        // 31 Dec less 3 months is 30 Sep
    from = Date.UTC(y, m, Math.min(end.getUTCDate(), lastDay));
  }
  return bars.length - barAt(bars, toDate(from));
}

// ---------- indicators: arrays in, arrays out, undefined until there is enough history ----------
export function sma(v, n) {
  const out = new Array(v.length); let sum = 0; let have = 0;
  v.forEach((x, i) => {
    if (x == null) { sum = 0; have = 0; return; }
    sum += x; have += 1;
    if (have > n) { sum -= v[i - n]; have = n; }
    if (have === n) out[i] = sum / n;
  });
  return out;
}

/** Exponential average seeded with the simple average of its first n values; k = 1/n gives Wilder's. */
export function ema(v, n, k = 2 / (n + 1)) {
  const out = new Array(v.length); let seed = 0; let have = 0; let prev;
  v.forEach((x, i) => {
    if (x == null) return;
    if (prev == null) {
      seed += x; have += 1;
      if (have === n) { prev = seed / n; out[i] = prev; }
    } else { prev += k * (x - prev); out[i] = prev; }
  });
  return out;
}
const wilder = (v, n) => ema(v, n, 1 / n);
const each = (bars, f) => bars.map((b, i) => f(b, bars[i - 1], i));
const close = (bars) => bars.map((b) => b.close);

export function rsi(bars, n) {
  const up = wilder(each(bars, (b, p) => (p ? Math.max(0, b.close - p.close) : undefined)), n);
  const dn = wilder(each(bars, (b, p) => (p ? Math.max(0, p.close - b.close) : undefined)), n);
  return up.map((u, i) => (u == null ? undefined : u + dn[i] === 0 ? 50 : (100 * u) / (u + dn[i])));
}

export function macd(bars, fast, slow, signal) {
  const c = close(bars); const f = ema(c, fast); const s = ema(c, slow);
  const line = c.map((_, i) => (f[i] == null || s[i] == null ? undefined : f[i] - s[i]));
  const sig = ema(line, signal);
  return line.map((m, i) => ({ macd: m, signal: sig[i], hist: sig[i] == null ? undefined : m - sig[i] }));
}

export function bollinger(bars, n, k) {
  const c = close(bars); const mid = sma(c, n);
  return mid.map((m, i) => {
    if (m == null) return {};
    let s = 0;
    for (let j = i - n + 1; j <= i; j += 1) s += (c[j] - m) ** 2;
    const d = k * Math.sqrt(s / n);
    return { mid: m, up: m + d, dn: m - d };
  });
}

const trueRange = (bars) => each(bars, (b, p) => (p
  ? Math.max(b.high - b.low, Math.abs(b.high - p.close), Math.abs(b.low - p.close)) : b.high - b.low));
export const atr = (bars, n) => wilder(trueRange(bars), n);

export function supertrend(bars, n, k) {
  const a = atr(bars, n); let up; let dn; let long = true;
  return each(bars, (b, p, i) => {
    if (a[i] == null) return {};
    const mid = (b.high + b.low) / 2; const u = mid + k * a[i]; const d = mid - k * a[i];
    const upWas = up; const dnWas = dn;
    up = upWas == null || u < upWas || p.close > upWas ? u : upWas;
    dn = dnWas == null || d > dnWas || p.close < dnWas ? d : dnWas;
    if (upWas != null) long = long ? b.close >= dn : b.close > up;
    return long ? { rise: dn } : { fall: up };
  });
}

export function stochastic(bars, n, smooth, signal) {
  const raw = bars.map((b, i) => {
    if (i < n - 1) return undefined;
    let hi = -Infinity; let lo = Infinity;
    for (let j = i - n + 1; j <= i; j += 1) { hi = Math.max(hi, bars[j].high); lo = Math.min(lo, bars[j].low); }
    return hi === lo ? 50 : (100 * (b.close - lo)) / (hi - lo);
  });
  const k = sma(raw, smooth); const d = sma(k, signal);
  return k.map((x, i) => ({ k: x, d: d[i] }));
}

export function adx(bars, n) {
  const plus = wilder(each(bars, (b, p) => { if (!p) return undefined; const u = b.high - p.high; const d = p.low - b.low; return u > d && u > 0 ? u : 0; }), n);
  const minus = wilder(each(bars, (b, p) => { if (!p) return undefined; const u = b.high - p.high; const d = p.low - b.low; return d > u && d > 0 ? d : 0; }), n);
  const tr = wilder(trueRange(bars).map((x, i) => (i ? x : undefined)), n);
  const di = (m, i) => (m[i] == null ? undefined : tr[i] ? (100 * m[i]) / tr[i] : 0);
  const pdi = bars.map((_, i) => di(plus, i)); const mdi = bars.map((_, i) => di(minus, i));
  const dx = pdi.map((p, i) => (p == null ? undefined : p + mdi[i] ? (100 * Math.abs(p - mdi[i])) / (p + mdi[i]) : 0));
  const a = wilder(dx, n);
  return bars.map((_, i) => ({ adx: a[i], pdi: pdi[i], mdi: mdi[i] }));
}

export function obv(bars) {
  let s = 0;
  return each(bars, (b, p) => { if (p) s += Math.sign(b.close - p.close) * b.volume; return s; });
}

/** Highest high and lowest low of the last n bars. A shorter history gives none. */
export function highLow(bars, n) {
  return bars.map((_, i) => {
    if (i < n - 1) return {};
    let hi = -Infinity; let lo = Infinity;
    for (let j = i - n + 1; j <= i; j += 1) { hi = Math.max(hi, bars[j].high); lo = Math.min(lo, bars[j].low); }
    return { hi, lo };
  });
}

/** Indian units: 1.25Cr, 3.40L, 12.5K. */
export function shortNumber(v) {
  const x = Number(v); const a = Math.abs(x);
  if (!Number.isFinite(x)) return String(v);
  if (a >= 1e7) return `${(x / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${(x / 1e5).toFixed(2)}L`;
  return a >= 1e3 ? `${(x / 1e3).toFixed(1)}K` : String(Math.round(x * 100) / 100);
}

/** Saved drawings move with a later split or bonus: `ref` is a bar and its close when they were saved. */
export function rebase(saved, bars) {
  const i = saved?.ref ? barAt(bars, saved.ref.date) : -1;
  const f = i >= 0 && saved.ref.close > 0 && bars[i].timestamp === toTs(saved.ref.date) ? bars[i].close / saved.ref.close : 1;
  const items = saved?.items || [];
  if (Math.abs(f - 1) < 0.02) return items;
  return items.map((o) => ({ ...o, points: o.points.map((p) => (p.value == null ? p : { ...p, value: p.value * f })) }));
}

/** Where labels go so none covers another. `marks` [{x, y, w}] in pixels, in order; each starts at its own y and is
 *  pushed further from the bars (dir 1 down, -1 up) while it would touch an earlier one. */
export function place(marks, dir, height = 27, gap = 4) {
  const out = [];
  marks.forEach(({ x, y, w }, i) => {
    let at = y;
    for (;;) {
      const hit = out.find((o, j) => Math.abs(x - marks[j].x) < (w + marks[j].w) / 2 + gap && Math.abs(at - o) < height);
      if (hit === undefined) break;
      at = hit + dir * height;
    }
    out[i] = at;
  });
  return out;
}
