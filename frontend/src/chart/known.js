// What the scans and your ledger know about a stock, in chart terms and plain words. Tested by known.test.js.

const REASONS = {
  'turnover ≥ ₹15cr (crowded)': 'Over ₹15 crore of it trades a day, so the crowd is already in',
  'promoters cut stake > 2pp in a year': 'Promoters cut their stake by more than 2 points in a year',
  'institutions < 2%': 'Big funds own under 2% of it',
  'loss-making last year': 'It lost money last year',
  'operating cash flow negative 3 years': 'The business has used up cash for 3 years, not made it',
};
const CROWDED = 'turnover ≥ ₹15cr (crowded)';
/** Listed, but a check keeps it out of the buying queue: Next Bull grade X, or an SME with promoters under 50%. */
export const isSkip = (r) => r?.grade === 'X' || !!r?.low_promoter;
/** The same, and only because of the company's own figures: not one the crowd is already in. */
export const figuresOnly = (r) => isSkip(r) && !(r.vetoes || []).includes(CROWDED);
/** The scan's name in front of "skip": SME, not "SME buy". */
export const scanName = (r) => r.source_label.replace(/ buy$/, '');
/** Why it is a skip, in plain words. */
export const skipReasons = (r) => [
  ...(r?.vetoes || []).map((v) => REASONS[v] || v.replace(/^leader score (\d+) is under (\d+)$/, 'Leader score $1, under $2')),
  ...(r?.low_promoter ? [`Promoters hold only ${Math.round(r.prom)}% of it, under 50%`] : [])];

export const day = (d) => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' });
const times = (v) => `${v >= 9.95 ? Math.round(v) : Number(v.toFixed(1))}x`;
/** SME signals (sme_base.py): the base it broke out of, and how far the stock had risen by then. Null when not worked out. */
export const baseText = (r) => {
  if (!r?.base_run) return null;
  const run = r.base === 'first' && r.base_run < 2 ? null : `after a ${times(r.base_run)} run`;
  const text = [{ first: 'first base', later: 'later base' }[r.base], run].filter(Boolean).join(', ');
  return text[0].toUpperCase() + text.slice(1);
};
/** A signal inside a move that began earlier is not a new base. */
export const moveText = (r) => (r?.move_since ? `same move since ${day(r.move_since)}` : null);

const COLOR = { signal: '#3a6fd8', skip: '#66718a', must: '#e9ab3f', buy: '#238f5b', sell: '#c93d57' };
const rupees = (v) => `₹${Number(v).toFixed(2)}`;

/** Signals, buys and sells to pin on the bars. With `asOf` nothing later than that day is shown.
    An SME signal says which base it broke out of; the ones that follow in the same move do not repeat it. */
export function chartMarks(rows, asOf = null) {
  const out = [];
  for (const r of rows) {
    const skip = isSkip(r); const must = r.must_buy && !skip;
    out.push({ date: r.first_date, text: must ? `Must buy · ${r.source_label}` : skip ? `${scanName(r)} · skip`
      : baseText(r) && !r.move_since ? `${r.source_label} · ${baseText(r).toLowerCase()}` : r.source_label,
      color: must ? COLOR.must : skip ? COLOR.skip : COLOR.signal, ink: must ? '#0b0e13' : undefined });
    if (r.status !== 'BOUGHT' && r.status !== 'EXITED') continue;
    const parts = r.tranches?.length ? r.tranches : r.buy_date ? [{ date: r.buy_date, price: r.buy_price }] : [];
    parts.forEach((t, i) => out.push({ date: t.date, text: `${i ? 'Added' : 'Bought'} ${rupees(t.price)}`, color: COLOR.buy }));
    if (r.status === 'EXITED' && r.exit_date) out.push({ date: r.exit_date, text: `Sold${r.exit_price ? ` ${rupees(r.exit_price)}` : ''}`, color: COLOR.sell, above: true });
  }
  return out.filter((k) => k.date && (!asOf || k.date <= asOf)).sort((a, b) => a.date.localeCompare(b.date));
}

/** Price lines: your buy and stop (on the chart's split-adjusted prices), and a live bear-reversal plan. */
export function chartLevels(rows, candidate, lastClose) {
  const out = [];
  for (const r of rows) {
    const p = r.position;
    if (r.status !== 'BOUGHT' || !p?.entry_adj) continue;
    out.push({ value: p.entry_adj, text: 'Your buy', color: '#2fb574' });
    if (p.stop_price) out.push({ value: p.stop_price * (p.last_close ? lastClose / p.last_close : 1), text: 'Your stop', color: '#ee5570' });
  }
  if (candidate?.pivot) out.push({ value: candidate.pivot, text: 'Bear-reversal pivot', color: '#4f8cff' });
  if (candidate?.stop) out.push({ value: candidate.stop, text: 'Bear-reversal stop', color: '#e9ab3f' });
  return out;
}

export const GROUPS = [
  ['holdings', 'Holdings', (r) => r.status === 'BOUGHT'],
  ['queue', 'Queue', (r) => r.in_queue],
  ['must', 'Must buy', (r) => r.must_buy && !isSkip(r) && r.live],
  ['above', 'Above ₹200', (r) => r.must_above && !isSkip(r) && r.live],
  ['main', 'Next Bull today', (r) => r.on_list_today && r.board === 'main' && !r.above_200],
  ['ipo', 'IPO today', (r) => r.on_list_today && r.board === 'ipo'],
  ['sme', 'SME today', (r) => r.on_list_today && r.board === 'sme'],
  ['bear', 'Bear reversal today', (r) => r.on_list_today && r.board === 'bear'],
];

/** One line per stock of a group, in the ledger's order. */
export function groupRows(rows, id) {
  const seen = new Set();
  return rows.filter(GROUPS.find(([g]) => g === id)[2]).filter((r) => !seen.has(r.symbol) && seen.add(r.symbol));
}

/** The group to show for a stock: the one you were using if it is in there, else the first that has it. */
export function groupFor(rows, symbol, current) {
  const has = (id) => groupRows(rows, id).some((r) => r.symbol === symbol);
  if (has(current)) return current;
  return GROUPS.map(([id]) => id).find(has) || current;
}

/** The ledger entry that matters most for a stock: what you hold, then what is on a list today, then the newest. */
export function mainRow(rows) {
  const rank = (r) => (r.status === 'BOUGHT' ? 0 : r.on_list_today ? 1 : r.live ? 2 : 3);
  return [...rows].sort((a, b) => rank(a) - rank(b) || b.first_date.localeCompare(a.first_date))[0] || null;
}
