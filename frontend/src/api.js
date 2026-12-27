export async function fetchBundle() {
  const r = await fetch('/api/bundle');
  if (!r.ok) throw new Error('bundle missing — run `python bear_reversal/run_daily.py`');
  return r.json();
}

/** Broad NSE participation history and recovery-confirmation progress. */
export async function fetchBreadthHistory() {
  const r = await fetch('/api/breadth-history', { cache: 'no-store' });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error('Breadth history is temporarily unavailable.');
  return r.json();
}

/** Candles since 2014 for any NSE stock; tf 'D' (daily) or 'W' (weekly bars). */
export async function fetchStock(symbol, asOf = null, tf = 'D') {
  const q = new URLSearchParams();
  if (asOf) q.set('asof', asOf);
  if (tf === 'W') q.set('tf', 'W');
  const r = await fetch(`/api/stock/${encodeURIComponent(symbol)}${q.toString() ? `?${q}` : ''}`);
  if (!r.ok) return null;
  return r.json();
}

/** The chart's Fundamentals tab: two check lists, results by quarter and owners, from the saved Screener page. */
export async function fetchFundamentals(symbol) {
  const r = await fetch(`/api/fundamentals/${encodeURIComponent(symbol)}`, { cache: 'no-store' }).catch(() => null);
  return r?.ok ? r.json() : { error: 'not on file' };
}

export async function fetchReplayIndex() {
  const r = await fetch('/api/replay');
  if (!r.ok) return null;
  return r.json();
}

export async function fetchReplayWeek(date) {
  const r = await fetch(`/api/replay/${date}`);
  if (!r.ok) return null;
  return r.json();
}

export async function fetchReplayMatrix() {
  const r = await fetch('/api/replay/matrix');
  if (!r.ok) return null;
  return r.json();
}

export async function fetchSector(name) {
  const r = await fetch(`/api/sector/${encodeURIComponent(name)}`);
  if (!r.ok) return null;
  return r.json();
}

/** A sector's stocks with the rotation-table columns (latest scanner snapshot). */
export async function fetchSectorStocks(name) {
  const r = await fetch(`/api/sector-stocks/${encodeURIComponent(name)}`);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

export async function fetchNextBullWatch() {
  const r = await fetch('/api/next-bull-watch');
  if (!r.ok) return null;
  return r.json();
}

/** Spends LLM tokens (one model call) unless a cached note exists — call only on a click. */
export async function requestAiNote(symbol, { refresh = false, deep = false } = {}) {
  const q = new URLSearchParams();
  if (refresh) q.set('refresh', '1');
  if (deep) q.set('deep', '1');
  const r = await fetch(`/api/ai-note/${encodeURIComponent(symbol)}${q.toString() ? `?${q}` : ''}`,
    { method: 'POST' });
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

export async function requestAiBrief(refresh = false) {
  const r = await fetch(`/api/ai-brief${refresh ? '?refresh=1' : ''}`, { method: 'POST' });
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

/** Research dossier (signal facts + checklist + markdown). No LLM, no cost. */
export async function fetchDossier(symbol) {
  const r = await fetch(`/api/dossier/${encodeURIComponent(symbol)}`);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

/** Signal ledger: one row per signal episode + your decisions (signal_ledger.py). */
export async function fetchIpoWatch() {
  const r = await fetch('/api/ipo-watch');
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

export async function fetchLedger() {
  const r = await fetch('/api/ledger');
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

async function postJson(url, body) {
  const r = await fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
}

export const saveLedgerEntry = (id, patch) => postJson(`/api/ledger/${encodeURIComponent(id)}`, patch);
export const saveLedgerSettings = (patch) => postJson('/api/ledger-settings', patch);

export async function fetchMoverStructure() {
  const r = await fetch('/api/mover-structure');
  if (!r.ok) return null;
  return r.json();
}

export async function fetchMoversStudy(lane = 'A') {
  const r = await fetch(`/api/movers-study?lane=${lane}`);
  if (!r.ok) return null;
  return r.json();
}

export const fmtPct = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? '–' : `${(v * 100).toFixed(digits)}%`;
export const fmtPctRaw = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? '–' : `${v.toFixed(digits)}%`;
export const fmtNum = (v, digits = 1) =>
  v === null || v === undefined || Number.isNaN(v) ? '–' : Number(v).toFixed(digits);

const getJson = async (url) => {
  const r = await fetch(url).catch(() => null);
  if (!r) return { error: 'the dashboard server is not running' };
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  return r.ok ? j : { error: j.error || `HTTP ${r.status}` };
};
/** Freshness of each data source (data_health.py). */
export const fetchDataHealth = () => getJson('/api/data-health');
/** The tests behind the rules (leader_lab.py). */
export const fetchLeaderLab = () => getJson('/api/leader-lab');
/** Breadth since 2015 and every past start signal (bull_start.py). */
export const fetchBullStart = () => getJson('/api/bull-start');
/** The same rule on 2000-2014, years it was not chosen on (bull_start_old.py). */
export const fetchBullStartOld = () => getJson('/api/bull-start-old');
export const fetchMustBuyLab = () => getJson('/api/must-buy-lab');
/** Must buys, early leaders and above ₹200 since 27 Dec 2026, scored on days nobody had seen (scorecard.py). */
export const fetchScorecard = () => getJson('/api/scorecard');
/** The SME, IPO and Must Buy rules on companies and years they were not chosen on (unseen_lab.py). */
export const fetchUnseenLab = () => getJson('/api/unseen-lab');
/** SME breakouts from the first IPO base and from later bases, by how far the stock had already risen (base_lab.py). */
export const fetchBaseLab = () => getJson('/api/base-lab');
/** 100x stocks since 2000, and the signal and famous traits on years it was not chosen on (winner_lab.py). */
export const fetchWinnerLab = () => getJson('/api/winner-lab');
