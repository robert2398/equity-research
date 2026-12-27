import React from 'react';
import { fmtNum } from '../api.js';
import { isSkip } from '../chart/known.js';
import { signed } from './LedgerDecide.jsx';
import { setupCell, setupName } from './MustBuy.jsx';
import { DataTable, Fold, Pill, Section, Sym, niceDate } from './ui.jsx';

const GROUPS = [['must', 'Must buys', 'green'], ['small', 'Small SMEs', 'hi'], ['early', 'Early leaders', 'amber'], ['above', 'Above ₹200', 'grey']];
const NAME = Object.fromEntries(GROUPS.map(([k, n]) => [k, n]));
const TONE = Object.fromEntries(GROUPS.map(([k, , t]) => [k, t]));
const pct = (v) => `${Math.round(100 * v)}%`;
const tone = (v) => (v == null ? 'mut' : v >= 0 ? 'pos' : 'neg');

/** Where a group stands on its way to being judged; the test itself was fixed before the first result (scorecard.py). */
function Verdict({ d }) {
  const done = GROUPS.filter(([k]) => d.groups[k]?.year_old >= d.judge_at);
  if (!done.length) {
    const most = Math.max(...Object.values(d.groups).map((g) => g.year_old));
    return <p className="small"><b>Too early to judge.</b> A group is judged once {d.judge_at} of its signals are a year old. {most ? `The furthest has ${most}.` : 'None is yet.'}</p>;
  }
  return done.map(([k, n]) => { const g = d.groups[k]; return (
    <p key={k} className="small"><b>{n}, after a year:</b> the middle one of {g.year_old} returned {signed(g.year)}, the middle stock over the same days {signed(g.year_market)}.</p>); });
}

/** How the page's four groups do on days nobody had seen when the rules were chosen (scorecard.py). */
export default function Scorecard({ d, past, ledger, onOpen }) {
  const now = Object.fromEntries([...ledger.rows, ...(ledger.above_near || [])].map((r) => [r.id, r]));
  const share = (k, x) => { const g = d.groups[k]; const before = past?.[k]?.[x]; return (
    <>{g.bought ? <b>{g[x]} of {g.bought}</b> : <span className="mut">–</span>}{before != null && <span className="sub-line">{pct(before)} in tests</span>}</>); };
  const total = d.rows.length, waiting = d.rows.filter((r) => !r.buy_date).length;
  return (
    <Section title="Live scorecard" note={`Every signal of these groups that was new enough to buy on ${niceDate(d.started)} or came later, good or bad. Each counts as bought at the first open after the daily run finds it, and is then left alone. Prices to ${niceDate(d.as_of)}, before costs.`}>
      <DataTable rows={GROUPS.filter(([k]) => d.groups[k])} rowKey={([k]) => k} columns={[
        { key: 'g', label: 'Group', left: true, render: ([k, n]) => <b>{n}</b> },
        { key: 'n', label: 'Signals', render: ([k]) => d.groups[k].n },
        { key: 'm', label: 'Middle result', title: 'half did better, half did worse', render: ([k]) => <span className={tone(d.groups[k].middle)}>{signed(d.groups[k].middle)}</span> },
        { key: 'o', label: 'Middle stock', title: 'the middle stock of the same board over the same days', render: ([k]) => <span className="mut">{signed(d.groups[k].market)}</span> },
        { key: '2', label: 'Doubled', render: ([k]) => share(k, 'x2') },
        { key: '3', label: 'Reached 3x', render: ([k]) => share(k, 'x3') },
        { key: '5', label: 'Reached 5x', render: ([k]) => share(k, 'x5') },
        { key: 'f', label: 'Fell 30%', title: 'closed 30% or more under the buy within a year', render: ([k]) => share(k, 'fell30') }]} />
      <Verdict d={d} />
      {past && <p className="small">Grey is what the past tests gave (signals from 2016-24) after two full years, so a young live number should be far below it.</p>}
      {total > 0 && <Fold title={`Every tracked signal (${total}${waiting ? `, ${waiting} waiting for the first open` : ''})`} open={total <= 12}>
        <DataTable rows={d.rows} rowKey={(r) => r.id} onRow={(r) => onOpen(r.symbol)} limit={12} columns={[
          { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.industry} onOpen={onOpen} /> },
          { key: 'g', label: 'Group', left: true, value: (r) => r.group, render: (r) => <><Pill tone={TONE[r.group]}>{NAME[r.group].replace(/s$/, '').toLowerCase()}</Pill>{isSkip(now[r.id]) && <> <Pill tone="red">skip</Pill></>}</> },
          { key: 's', label: 'Setup', left: true, value: setupName, render: setupCell },
          { key: 'b', label: 'Bought', value: (r) => r.buy_date || r.first_date, render: (r) => <>{r.buy_date ? <>{r.buy_date} <span className="mut">₹{fmtNum(r.buy_price, 1)}</span></> : 'at the next open'}<span className="sub-line">signal of {r.first_date}</span></> },
          { key: 'r', label: 'Now', value: (r) => r.ret, render: (r) => <span className={tone(r.ret)}>{signed(r.ret)}{r.last_date && r.last_date < d.as_of && <span className="sub-line">on {niceDate(r.last_date)}</span>}</span> },
          { key: 't', label: 'Highest', title: 'highest close since the buy', value: (r) => r.best, render: (r) => (r.best == null ? '–' : signed(r.best - 1)) },
          { key: 'o', label: 'Middle stock', title: 'the middle stock of the same board over the same days', value: (r) => r.market, render: (r) => <span className="mut">{signed(r.market)}</span> }]} /></Fold>}
    </Section>
  );
}
