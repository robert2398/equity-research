import React, { useMemo, useState } from 'react';
import { sizeLabel } from './LedgerDecide.jsx';

export const cx = (...a) => a.filter(Boolean).join(' ');

export function PageHead({ title, sub, children }) {
  return (
    <header className="page-head">
      <div><h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>
      {children && <div className="page-head-side">{children}</div>}
    </header>
  );
}

export function Section({ title, note, side, children, id }) {
  return (
    <section className="section" id={id}>
      <div className="section-head">
        <div><h2>{title}</h2>{note && <div className="small">{note}</div>}</div>
        {side && <div className="section-side">{side}</div>}
      </div>
      {children}
    </section>
  );
}

/** Which way a side panel will slide. */
export function Chevrons({ right }) {
  return <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={right ? 'M5 5l5 5-5 5M11 5l5 5-5 5' : 'M15 5l-5 5 5 5M9 5l-5 5 5 5'} /></svg>;
}

export function Pill({ tone = 'grey', title, children }) {
  return <span className={`pill ${tone}`} title={title}>{children}</span>;
}

/** One headline number. With onClick it is a real button. */
export function Stat({ label, value, note, tone, onClick }) {
  const body = <><span className="label">{label}</span>
    <span className={cx('value', tone)}>{value}</span>{note && <span className="note">{note}</span>}</>;
  return onClick ? <button type="button" className="card stat" onClick={onClick}>{body}</button>
    : <div className="card stat">{body}</div>;
}

/** 0-100 score: the number, a thin bar, and a tick at the pass mark (cut = null: there is none). */
export function Score({ value, cut = 50, title }) {
  if (value == null) return <span className="mut" title={title}>–</span>;
  return (
    <span className={cx('score', (cut == null || value >= cut) && 'pass')} title={title}>
      <b>{cut != null && value < cut ? Math.floor(value) : Math.round(value)}</b>
      <span className="score-track"><span style={{ width: `${Math.max(2, Math.min(100, value))}%` }} />
        {cut != null && <i style={{ left: `${cut}%` }} />}</span>
    </span>
  );
}

export function Seg({ options, value, onChange, label }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map(([id, text, n]) => (
        <button key={id} type="button" aria-pressed={value === id} className={value === id ? 'on' : ''}
          onClick={() => onChange(id)}>{text}{n != null && <span className="seg-n">{n}</span>}</button>
      ))}
    </div>
  );
}

/** Explanations and evidence, folded away so the page leads with the stocks. */
export function Fold({ title, children, open = false }) {
  return <details className="fold" open={open}><summary>{title}</summary><div className="fold-body">{children}</div></details>;
}

/** The stock's name as a keyboard-reachable link to its chart, with a second line. */
export function Sym({ symbol, sub, title, onOpen, children }) {
  return (
    <span className="sym-cell">
      <span className="sym-line">
        <button type="button" className="sym-btn" onClick={(e) => { e.stopPropagation(); onOpen(symbol); }}
          title={`open the ${symbol} chart`}>{symbol}</button>{children}</span>
      {sub && <span className="sym-sub" title={title || sub}>{sub}</span>}
    </span>
  );
}

/** A daily traded value or company size given in ₹ crore. */
export const traded = (v) => (v == null ? '–' : v < 1 ? `₹${Math.round(v * 100)} lakh`
  : `₹${v.toLocaleString('en-IN', { maximumFractionDigits: v < 10 ? 1 : 0 })} cr`);

const empty = (v) => v == null || v === '' || Number.isNaN(v);

/** Sortable table. columns: {key, label, title, value(row) = sort value, render(row), left, wrap}.
 *  Until a header is clicked the rows keep the order the scan gave them. */
export function DataTable({ columns, rows, rowKey, onRow, none = 'Nothing here today.', limit }) {
  const [sort, setSort] = useState(null);
  const [all, setAll] = useState(false);
  const sorted = useMemo(() => {
    const col = sort && columns.find((c) => c.key === sort.key);
    if (!col?.value) return rows;
    return rows.map((r, i) => [col.value(r), i, r]).sort((a, b) => {
      if (empty(a[0]) || empty(b[0])) return empty(a[0]) - empty(b[0]) || a[1] - b[1];
      const d = typeof a[0] === 'string' ? a[0].localeCompare(b[0]) : a[0] - b[0];
      return d * sort.dir || a[1] - b[1];
    }).map((x) => x[2]);
  }, [rows, sort]);                                   // eslint-disable-line
  if (!rows.length) return <div className="panel empty-row">{none}</div>;
  const click = (c) => setSort((s) => (s?.key !== c.key ? { key: c.key, dir: c.left ? 1 : -1 }
    : s.dir === (c.left ? 1 : -1) ? { key: c.key, dir: -s.dir } : null));
  const shown = limit && !all ? sorted.slice(0, limit) : sorted;
  return (
    <div className="table-panel">
      <div className="table-wrap">
        <table>
          <thead><tr>
            {columns.map((c) => (
              <th key={c.key} title={c.title} className={cx(c.left && 'left')}
                aria-sort={sort?.key === c.key ? (sort.dir > 0 ? 'ascending' : 'descending') : undefined}>
                {c.value ? <button type="button" className="th-btn" onClick={() => click(c)}>{c.label}
                  <span className="th-arrow">{sort?.key === c.key ? (sort.dir > 0 ? '▲' : '▼') : ''}</span></button> : c.label}
              </th>))}
          </tr></thead>
          <tbody>
            {shown.map((r, i) => (
              <tr key={rowKey(r, i)} onClick={onRow ? () => onRow(r) : undefined} className={onRow ? '' : 'static'}>
                {columns.map((c) => <td key={c.key} className={cx(c.left && 'left', c.wrap && 'wrap')}>{c.render(r, i)}</td>)}
              </tr>))}
          </tbody>
        </table>
      </div>
      {limit && rows.length > limit && (
        <button type="button" className="table-more" onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show all ${rows.length}`}</button>)}
    </div>
  );
}

/** Horizontal bars, one hue: rows = [{name, value, note, title}]. */
export function Bars({ rows, max = 100, format = (v) => Math.round(v), mark }) {
  return (
    <div className="bars">
      {rows.map((r, i) => (
        <div className="bar-line" key={r.key ?? r.name + i} title={r.title}>
          <span className="bar-name">{r.name}</span>
          <span className="bar-track"><span className={cx('bar-fill', r.dim && 'dim')} style={{ width: r.value > 0 ? `${Math.max(1, (100 * r.value) / max)}%` : 0 }} />
            {mark != null && <i style={{ left: `${(100 * mark) / max}%` }} />}</span>
          <span className="bar-value">{format(r.value)}</span>
          {r.note != null && <span className="bar-note">{r.note}</span>}
        </div>))}
    </div>
  );
}

const RUNGS = ['WASHOUT', 'ATTEMPT', 'PROVE IT', 'CONFIRMED', 'MATURE BULL'];
const nice = (s) => s.charAt(0) + s.slice(1).toLowerCase();
const SIGNAL = { 'NOT YET': ['grey', 'No start signal'], 'GET READY': ['amber', 'Get ready'], 'START CONFIRMED': ['green', 'Start confirmed'] };
export const niceDate = (d) => (d ? new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '–');
const p1 = (v) => `${(100 * v).toFixed(1)}%`;

/** The one market status, the same on every page: breadth with its date, stock count and direction,
 *  the level it gives a new position, and the start signal. `phase` is the scans' own buy filter. */
export function MarketBar({ phase, ladder, link = true, children }) {
  if (!ladder) return <div className="panel">No market reading yet. Run <code>python daily.py</code>.</div>;
  const { start: st, change20_pp: ch, stocks } = ladder;
  const [tone, label] = SIGNAL[st?.signal] || [];
  return (
    <div className="panel market-bar">
      <div className="market-main">
        <div className="market-head"><b>{ladder.headline || nice(ladder.state)}</b>
          {label && <Pill tone={tone}>{label}</Pill>}
          {link && <a className="btn xs" href="#start">Track the start</a>}</div>
        {ladder.breadth200 != null && <p className="market-now"><b>{p1(ladder.breadth200)}</b> of {stocks ? `${stocks.toLocaleString('en-IN')} ` : ''}NSE main-board
          stocks closed above their 200-day average on {niceDate(ladder.as_of)}
          {ch != null && <>, <span className={ch >= 0 ? 'pos' : 'neg'}>{Math.abs(ch).toFixed(1)} points {ch >= 0 ? 'higher' : 'lower'}</span> than 20 sessions earlier</>}.
          {ladder.low != null && ` Low ${p1(ladder.low)} on ${niceDate(ladder.low_date)}`}{ladder.peak != null && `, best since then ${p1(ladder.peak)} on ${niceDate(ladder.peak_date)}`}.</p>}
        <ol className="ladder" aria-label="Market level and the size of a new position there">
          {RUNGS.map((k) => (
            <li key={k} className={ladder.state === k ? 'on' : ''} aria-current={ladder.state === k ? 'step' : undefined}>
              <span className="rung">{nice(k)}</span>
              <span className="rung-size">{ladder.sizes[k] > 0 ? `${sizeLabel(ladder.sizes[k])} size` : 'no new buys'}</span>
            </li>))}
        </ol>
        <div className="small">{st?.text}
          {phase && !['WASHOUT', 'EARLY BULL'].includes(phase) && ' Most scans hold back new buys now: there was no washout in the last six months.'}</div>
      </div>
      {children}
    </div>
  );
}

/** Shown for a few sessions after breadth crosses a start line (market_ladder.start_status). */
export function StartAlert({ ladder, onOpen }) {
  const a = ladder?.start?.alert;
  if (!a) return null;
  return <div className={cx('alert', a.tone === 'good' && 'good')} role="status"><b>{a.text}</b>
    {onOpen && <button type="button" className="btn xs" onClick={onOpen}>Open the tracker</button>}</div>;
}
