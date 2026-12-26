import React, { useEffect, useMemo, useRef, useState } from 'react';
import { fmtNum, fmtPct } from '../api.js';
import { sizeLabel, signed } from '../components/LedgerDecide.jsx';
import { Chevrons } from '../components/ui.jsx';
import { GROUPS, groupRows, isSkip, mainRow, scanName, skipReasons } from './known.js';
import { typing } from './StockChart.jsx';

const tone = (v) => (v == null ? 'mut' : v >= 0 ? 'pos' : 'neg');
const day = (d) => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' });

/** Your lists beside the chart, and what is known about the stock on screen. */
export function SidePanel({ rows, group, setGroup, symbol, onPick, data, candidate, setup, asOf, onHide }) {
  const list = useMemo(() => groupRows(rows, group), [rows, group]);
  const counts = useMemo(() => Object.fromEntries(GROUPS.map(([id]) => [id, groupRows(rows, id).length])), [rows]);
  const here = useRef(null);
  useEffect(() => { here.current?.scrollIntoView({ block: 'nearest' }); }, [symbol, group]);
  return (
    <aside className="tv-side" aria-label="Stock lists">
      <div className="tv-side-head">
        <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label="List">
          {GROUPS.map(([id, name]) => <option key={id} value={id}>{name} ({counts[id]})</option>)}</select>
        <button type="button" className="side-toggle" onClick={onHide} title="Hide the stock list" aria-label="Hide the stock list"><Chevrons right /></button>
      </div>
      <div className="tv-list">
        <div className="tv-list-head"><span>Stock</span><span>Price ₹</span><span>{group === 'holdings' ? 'Return' : 'Since signal'}</span></div>
        {list.length === 0 && <div className="small tv-none">Nothing on this list today.</div>}
        {list.map((r) => {
          const v = group === 'holdings' ? r.position?.ret : r.ret_since_signal; const on = r.symbol === symbol;
          return <button key={r.id} type="button" ref={on ? here : null} className={on ? 'on' : ''} aria-current={on || undefined} onClick={() => onPick(r.symbol)}>
            <span>{r.symbol}{isSkip(r) && <i title={`${scanName(r)} says skip: ${skipReasons(r).join('; ')}`}>skip</i>}</span>
            <span>{fmtNum(r.last_price, 1)}</span><span className={tone(v)}>{signed(v, 1)}</span></button>;
        })}
      </div>
      <div className="tv-hint">↑ ↓ next stock · type a name to search</div>
      <About data={data} rows={asOf ? [] : rows.filter((r) => r.symbol === data.symbol)} candidate={candidate} setup={setup} asOf={asOf} />
    </aside>
  );
}

/** What is left of the panel when it is hidden: one button to bring it back. */
export function SideTab({ onShow }) {
  return <button type="button" className="tv-side-tab" onClick={onShow} title="Show the stock list" aria-label="Show the stock list"><Chevrons /><span>Stock list</span></button>;
}

function About({ data, rows, candidate, setup, asOf }) {
  const r = mainRow(rows); const p = r?.position; const ret = data.returns || {};
  return (
    <div className="tv-about">
      <h2>{data.symbol}</h2>
      <div className="tv-rets">{[['1W', '1w'], ['1M', '1m'], ['3M', '3m'], ['1Y', '1y']].map(([label, k]) => (
        <span key={k}>{label}<b className={tone(ret[k])}>{fmtPct(ret[k])}</b></span>))}</div>
      {r?.status === 'BOUGHT' && p && <p><b>You hold {r.size_held != null && r.size_held < 1 ? `a ${sizeLabel(r.size_held)} position` : 'a full position'}</b> bought {day(r.buy_date)} at ₹{fmtNum(r.buy_price, 2)}.{' '}
        <b className={tone(p.ret)}>{signed(p.ret, 1)}</b>.{' '}
        {p.stop_price != null && (p.stop_hit ? <b className="neg">Stop hit: it closed at or under ₹{fmtNum(p.stop_price, 2)}.</b> : <>Stop ₹{fmtNum(p.stop_price, 2)}.</>)}</p>}
      {r && <p>{r.must_buy && !isSkip(r) ? 'Must buy from ' : 'Signal from '}<b>{r.source_label}</b> on {day(r.first_date)} at ₹{fmtNum(r.first_price, 2)}, {signed(r.ret_since_signal, 0)} since.{' '}
        {r.on_list_today ? 'Still on its list.' : `Off its list since ${day(r.last_on)}.`}</p>}
      {isSkip(r) && <div className="tv-skip"><b>{scanName(r)} says skip</b><ul>{skipReasons(r).map((x) => <li key={x}>{x}</li>)}</ul></div>}
      {candidate && <p>Bear reversal {(candidate.setups || []).join('+')}: score <b>{candidate.score}{candidate.provisional ? '*' : ''}</b>, {String(candidate.state).toLowerCase()}.</p>}
      {setup && <p>Scanner set-up: <b>{setup.setup_type.replaceAll('_', ' ').toLowerCase()}</b> on {day(setup.trigger_date)}, {String(setup.freshness || '').toLowerCase()}.</p>}
      {!r && !candidate && !setup && <p className="mut">{asOf ? 'A past date: later signals and your position are left out.' : 'No scan has listed it in the last year.'}</p>}
      <p className="mut">₹{(data.avg_turnover_20d / 1e7).toFixed(1)} crore traded a day · prices since {day(data.first_date)}</p>
    </div>
  );
}

/** Find any stock. Typing anywhere on the page starts a search, as on other charts. */
export function SymbolSearch({ index, onPick }) {
  const [q, setQ] = useState('');
  const [at, setAt] = useState(0);
  const input = useRef(null);
  const hits = useMemo(() => {
    const s = q.trim().toUpperCase();
    if (!s) return [];
    const starts = index.filter((x) => x.symbol.startsWith(s));
    return [...starts, ...index.filter((x) => x.symbol.includes(s) && !x.symbol.startsWith(s))].slice(0, 9);
  }, [q, index]);
  const go = (sym) => { const s = (sym || q).trim().toUpperCase(); if (s) { onPick(s); setQ(''); input.current?.blur(); } };
  useEffect(() => {
    const down = (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || !/^[a-z0-9]$/i.test(e.key) || typing(e.target) || document.querySelector('.modal-backdrop')) return;
      e.preventDefault(); setQ(e.key.toUpperCase()); setAt(0); input.current?.focus();
    };
    document.addEventListener('keydown', down);
    return () => document.removeEventListener('keydown', down);
  }, []);
  const key = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (hits.length) setAt((at + (e.key === 'ArrowDown' ? 1 : hits.length - 1)) % hits.length); }
    if (e.key === 'Enter') go(hits.some((h) => h.symbol === q.trim().toUpperCase()) && at === 0 ? q : hits[at]?.symbol);
    if (e.key === 'Escape') { setQ(''); input.current?.blur(); }
  };
  return (
    <div className="stock-switch" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setQ(''); }}>
      <input ref={input} className="search" value={q} onChange={(e) => { setQ(e.target.value.toUpperCase()); setAt(0); }} onKeyDown={key} placeholder="Search a stock"
        role="combobox" aria-label="Search a stock" aria-expanded={hits.length > 0} aria-controls="stock-hits" spellCheck={false} autoComplete="off" />
      {q && <div className="stock-suggest" id="stock-hits" role="listbox">
        {hits.map((s, i) => <button key={s.symbol} type="button" role="option" aria-selected={i === at} className={i === at ? 'on' : ''}
          onMouseEnter={() => setAt(i)} onClick={() => go(s.symbol)}><b>{s.symbol}</b><span>{s.sector}</span></button>)}
        {!hits.length && <div className="small tv-none">Press Enter to open {q}</div>}</div>}
    </div>
  );
}
