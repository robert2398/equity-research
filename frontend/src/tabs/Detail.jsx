import React, { useEffect, useMemo, useRef, useState } from 'react';
import { fetchLedger, fetchStock, fmtPct } from '../api.js';
import StockChart, { typing } from '../chart/StockChart.jsx';
import { SidePanel, SideTab, SymbolSearch } from '../chart/SidePanel.jsx';
import { chartLevels, chartMarks, groupFor, groupRows } from '../chart/known.js';
import { ICON } from '../chart/controls.jsx';
import Fundamentals from '../components/Fundamentals.jsx';
import { Seg } from '../components/ui.jsx';
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from 'recharts';

const RS_LABEL = { n500: 'vs Nifty 500', midcap: 'vs Midcap 150', smallcap: 'vs Smallcap 250' };
const VIEWS = [['technicals', 'Technicals'], ['fundamentals', 'Fundamentals']];

// remembered chart preferences (per browser; the chart works without them)
const pref = (k, dflt) => { try { return localStorage.getItem(`chart:${k}`) || dflt; } catch { return dflt; } };
const savePref = (k, v) => { try { localStorage.setItem(`chart:${k}`, v); } catch { /* private mode */ } };

// stocks already opened, for ten minutes: going back, or on to the next on the list, is instant
const opened = new Map();
function loadStock(symbol, asOf) {
  const k = `${symbol}|${asOf || ''}`; const had = opened.get(k);
  if (had && Date.now() - had.at < 6e5) return had.got;
  const got = fetchStock(symbol, asOf).catch(() => null).then((d) => { if (!d) opened.delete(k); return d; });
  opened.delete(k); opened.set(k, { at: Date.now(), got });
  if (opened.size > 40) opened.delete(opened.keys().next().value);
  return got;
}
const NONE = [];

export default function Detail({ bundle, focus, onOpen, asOf, clearAsOf, back = null }) {
  const symbol = focus || 'TECHM';
  const [data, setData] = useState(null);
  const [rows, setRows] = useState(NONE);             // the ledger: every signal of the last year and your decisions
  const [group, setGroup] = useState(() => pref('list', 'holdings'));
  const [side, setSide] = useState(() => pref('side', window.innerWidth >= 1200 ? '1' : '0') === '1');
  const [view, setView] = useState('technicals');
  const [full, setFull] = useState(false);
  const [rsKeys, setRsKeys] = useState(['n500']);
  const [rsNorm, setRsNorm] = useState(true);
  const shown = data?.symbol || symbol;               // the stock on screen, while the next one loads
  const page = useRef(null);
  const over = useRef(false);
  const pickStock = (s) => { if (s !== symbol) onOpen(s, asOf); };

  useEffect(() => { fetchLedger().then((d) => { if (!d.error) setRows(d.rows); }).catch(() => {}); }, []);
  useEffect(() => {
    let on = true;
    loadStock(symbol, asOf).then((d) => { if (on) setData(d || { error: true, symbol }); });
    return () => { on = false; };
  }, [symbol, asOf]);
  useEffect(() => { if (rows.length) setGroup((g) => groupFor(rows, symbol, g)); }, [rows, symbol]);

  const list = useMemo(() => groupRows(rows, group), [rows, group]);
  const place = list.findIndex((r) => r.symbol === symbol);
  useEffect(() => {                                   // the neighbours on the list, ready before you ask
    if (!data || data.error || data.symbol !== symbol || !side) return;
    [place + 1, place - 1].forEach((i) => { if (list[i]) loadStock(list[i].symbol, asOf); });
  }, [data, place, list, side]);                      // eslint-disable-line react-hooks/exhaustive-deps

  const walk = useRef(null);
  walk.current = (d) => { const r = list[place < 0 ? 0 : (place + d + list.length) % list.length]; if (r) pickStock(r.symbol); };
  useEffect(() => {
    const down = (e) => {
      if (e.key === 'Escape' && !e.defaultPrevented && !typing(e.target) && !document.querySelector('.tv-pop')) { setFull(false); return; }
      if ((e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || !over.current || e.ctrlKey || e.altKey || e.metaKey || typing(e.target)
        || document.querySelector('.modal-backdrop')) return;
      e.preventDefault(); walk.current(e.key === 'ArrowDown' ? 1 : -1);
    };
    const screen = () => setFull(document.fullscreenElement != null);
    document.addEventListener('keydown', down); document.addEventListener('fullscreenchange', screen);
    return () => { document.removeEventListener('keydown', down); document.removeEventListener('fullscreenchange', screen); };
  }, []);

  const index = useMemo(() => {
    const known = new Map(rows.map((r) => [r.symbol, { symbol: r.symbol, sector: r.industry || r.sector || r.source_label }]));
    (bundle.stocks_index || []).forEach((s) => known.set(s.symbol, s));
    return [...known.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
  }, [rows, bundle]);

  // a past-date view shows nothing that came later
  const candInfo = useMemo(() => {
    if (asOf) return null;
    const all = [...(bundle.candidates?.actionable || []), ...(bundle.candidates?.watch || [])];
    return all.find((c) => c.symbol === shown) || null;
  }, [bundle, shown, asOf]);
  const setupInfo = useMemo(() =>
    (!asOf && (bundle.scanner_setups || []).find((s) => s.symbol === shown)) || null, [bundle, shown, asOf]);

  const rsRows = useMemo(() => {
    if (!data || !data.rs) return [];
    const key = rsKeys[0] || 'n500';
    const series = data.rs[key];
    if (!series) return [];
    const cut = Math.max(0, series.dates.length - 126);   // 6 months
    const base = rsNorm ? series.ratio[cut] || 1 : 1;
    return series.dates.slice(cut).map((d, i) => {
      const row = { date: d };
      for (const k of rsKeys) {
        const s = data.rs[k];
        if (!s) continue;
        const idx = cut + i < s.dates.length ? cut + i : s.dates.length - 1;
        const map = new Map(s.dates.map((dd, j) => [dd, s.ratio[j]]));
        const v = map.get(d);
        if (v != null) row[k] = rsNorm ? (v / (s.ratio[cut] || 1)) * 100 : v;
      }
      return row;
    });
  }, [data, rsKeys, rsNorm]);

  const marks = useMemo(() => chartMarks(rows.filter((r) => r.symbol === shown), asOf), [rows, shown, asOf]);
  const levels = useMemo(() => (asOf || !data?.last_close ? NONE
    : chartLevels(rows.filter((r) => r.symbol === shown), candInfo, data.last_close)), [rows, shown, asOf, candInfo, data]);

  const closes = data?.ohlc?.close || NONE; const n = closes.length;
  const move = n > 1 ? closes[n - 1] - closes[n - 2] : null;
  const waiting = !data || data.symbol !== symbol;
  const head = (
    <div className="stock-head">
      {back && !full && <button type="button" className="btn xs" onClick={back.onClick} title="back to the list (or Alt+←)">← Back to {back.label}</button>}
      <h1>{symbol}</h1>
      <div className="stock-facts">
        {asOf && (
          <span className="pill amber" style={{ marginRight: 10 }}>
            historical view · data truncated at {asOf}
            <button onClick={clearAsOf} style={{ marginLeft: 8, background: 'none', border: 'none',
              color: 'inherit', cursor: 'pointer', textDecoration: 'underline' }}>back to live</button>
          </span>
        )}
        {waiting ? 'Loading…' : !data.error && <><b>₹{closes[n - 1].toLocaleString('en-IN', { minimumFractionDigits: 2 })}</b>{' '}
          {move != null && <b className={move >= 0 ? 'pos' : 'neg'}>{move >= 0 ? '+' : '−'}{Math.abs(move).toFixed(2)} ({fmtPct(Math.abs(move) / closes[n - 2], 2)})</b>}
          <span> {data.sector !== 'UNMAPPED' && `${data.sector} · `}close of {data.dates[n - 1]}</span></>}
      </div>
      <SymbolSearch index={index} onPick={pickStock} />
      {!full && <Seg label="What to show" options={VIEWS} value={view} onChange={setView} />}
    </div>
  );
  if (!data) return <div>{head}<div className="loading">Loading {symbol}…</div></div>;
  if (data.error) return <div>{head}<div className="loading">{waiting ? `Loading ${symbol}…` : `No prices on file for ${symbol}. Check the NSE symbol.`}</div></div>;

  const toggleSide = () => { savePref('side', side ? '0' : '1'); setSide(!side); };
  const toggleFull = () => {                          // fills the window at once, then the screen where the browser allows it
    setFull(!full);
    if (!full) page.current?.requestFullscreen?.().catch(() => {});
    else if (document.fullscreenElement) document.exitFullscreen();
  };

  return (
    <div>
      {view === 'fundamentals' && head}
      {view === 'fundamentals' ? <Fundamentals symbol={data.symbol} asOf={asOf} /> : <>
      <div className={`stock-page ${full ? 'full' : ''}`} ref={page}>
        {head}
        <div className="stock-work" onMouseEnter={() => { over.current = true; }} onMouseLeave={() => { over.current = false; }}>
          <StockChart data={data} marks={marks} levels={levels}
            footer={<span className="tv-source" title={`${data.source}. Volume is traded value ÷ close.`}>End-of-day prices, adjusted for splits and bonuses</span>}
            tools={<>
              <button type="button" onClick={toggleFull} title={full ? 'Leave full screen (Esc)' : 'Full screen'} aria-label="Full screen" className={full ? 'on' : ''}>{ICON.full}</button>
              <button type="button" onClick={toggleSide} title={side ? 'Hide the stock list' : 'Show the stock list'}
                aria-label="Stock list" aria-pressed={side} className={side ? 'on' : ''}>{ICON.list}</button></>} />
          {!side && <SideTab onShow={toggleSide} />}
          {side && <SidePanel onHide={toggleSide} rows={rows} group={group} setGroup={(g) => { savePref('list', g); setGroup(g); }} symbol={symbol} onPick={pickStock}
            data={data} candidate={candInfo} setup={setupInfo} asOf={asOf} />}
        </div>
      </div>

      <div className="panel" style={{ marginTop: 12 }}>
        <h2 style={{ marginTop: 0 }}>Relative strength (stock / benchmark)</h2>
        <div className="controls">
          {Object.keys(data.rs).map((k) => (
            <button key={k} className={rsKeys.includes(k) ? 'active' : ''}
              onClick={() => setRsKeys((prev) =>
                prev.includes(k) ? prev.filter((x) => x !== k) || ['n500'] : [...prev, k])}>
              {RS_LABEL[k] || k}
            </button>
          ))}
          <button className={rsNorm ? 'active' : ''} onClick={() => setRsNorm(!rsNorm)}>
            {rsNorm ? 'normalized to 100 @6M' : 'raw ratio'}
          </button>
        </div>
        {Object.keys(data.rs).length === 0 && (
          <div className="small">no benchmark overlap (new listing?)</div>
        )}
        <ResponsiveContainer width="100%" height={280}>
          <LineChart data={rsRows} margin={{ top: 5, right: 10, left: -18, bottom: 0 }}>
            <CartesianGrid stroke="#232c3c" />
            <XAxis dataKey="date" tick={{ fill: '#8b96a8', fontSize: 11 }} minTickGap={70} />
            <YAxis tick={{ fill: '#8b96a8', fontSize: 11 }} />
            <Tooltip contentStyle={{ background: '#161b24', border: '1px solid #263041' }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="monotone" dataKey="n500" name="RS vs Nifty 500" stroke="#4f8cff" dot={false} strokeWidth={2} />
            <Line type="monotone" dataKey="midcap" name="RS vs Midcap 150" stroke="#f2a33c" dot={false} strokeWidth={2} />
            <Line type="monotone" dataKey="smallcap" name="RS vs Smallcap 250" stroke="#c06ad8" dot={false} strokeWidth={2} />
          </LineChart>
        </ResponsiveContainer>
        <div className="small">
          Rising line = stock outperforming that benchmark. Smallcap comparison appears after
          `python bear_reversal/fetch_extras.py` has run once with a live Kite session.
        </div>
      </div>

      {candInfo && (
        <div className="panel" style={{ marginTop: 12 }}>
          <h2 style={{ marginTop: 0 }}>Bear-reversal candidate card</h2>
          <div className="small" style={{ marginBottom: 6 }}>
            setups {(candInfo.setups || []).join('+')} · pivot ₹{candInfo.pivot} · stop ₹{candInfo.stop} ·
            stop distance {fmtPct(candInfo.stop_distance_pct)} · volume {candInfo.volume_ratio ? `${candInfo.volume_ratio.toFixed(1)}x` : '–'}
          </div>
          {(candInfo.reasons || []).map((x, i) => <div key={i}>• {x}</div>)}
        </div>
      )}
      {setupInfo && (
        <div className="panel" style={{ marginTop: 12 }}>
          <h2 style={{ marginTop: 0 }}>Scanner setup evidence</h2>
          <div className="small">{setupInfo.setup_conditions}</div>
        </div>
      )}
      </>}
    </div>
  );
}
