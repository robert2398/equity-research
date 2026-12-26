import React, { useMemo, useState } from 'react';
import { sizeLabel, ladderLine } from './LedgerDecide.jsx';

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
          <span className="bar-track"><span className={cx('bar-fill', r.dim && 'dim')} style={{ width: `${Math.max(1, (100 * r.value) / max)}%` }} />
            {mark != null && <i style={{ left: `${(100 * mark) / max}%` }} />}</span>
          <span className="bar-value">{format(r.value)}</span>
          {r.note != null && <span className="bar-note">{r.note}</span>}
        </div>))}
    </div>
  );
}

const RUNGS = ['WASHOUT', 'ATTEMPT', 'PROVE IT', 'CONFIRMED', 'MATURE BULL'];
const PHASE_TEXT = {
  WASHOUT: 'Most stocks are beaten down and the recovery has not started. Past big winners often began here.',
  'EARLY BULL': 'The market is recovering from a washout. This is where the scans worked best.',
  'BROAD BULL': 'Most stocks are already up. New signals had worse odds here.',
  NEUTRAL: 'No recent washout. New signals had worse odds here.',
};
export const PHASE_TONE = { WASHOUT: 'amber', 'EARLY BULL': 'green', 'BROAD BULL': 'hi', NEUTRAL: 'grey' };
const nice = (s) => s.charAt(0) + s.slice(1).toLowerCase();

/** Where the market is, and how large a new position the ladder allows there. */
export function MarketBar({ phase, ladder, children }) {
  return (
    <div className="panel market-bar">
      <div className="market-main">
        <div className="market-phase"><span className="label">Bull clock</span>
          <Pill tone={PHASE_TONE[phase]}>{nice(phase || 'unknown')}</Pill>
          <span className="small">{PHASE_TEXT[phase]}</span></div>
        {ladder && <>
          <ol className="ladder" aria-label="Market ladder">
            {RUNGS.map((k) => (
              <li key={k} className={ladder.state === k ? 'on' : ''} aria-current={ladder.state === k ? 'step' : undefined}>
                <span className="rung">{nice(k)}</span>
                <span className="rung-size">{ladder.sizes[k] > 0 ? `${sizeLabel(ladder.sizes[k])} size` : 'no new buys'}</span>
              </li>))}
          </ol>
          <div className="small">{ladderLine(ladder)}{ladder.state === 'NEUTRAL' ? ' · off the ladder: no new positions' : ''}</div>
        </>}
      </div>
      {children}
    </div>
  );
}
