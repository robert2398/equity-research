import React, { useEffect, useState } from 'react';
import { fetchWinnerLab, fmtNum } from '../api.js';
import { Bars, DataTable, Fold, PageHead, Pill, Section, Stat, Sym, niceDate } from '../components/ui.jsx';

const pct = (v) => (v == null ? '–' : `${Math.round(100 * v)}%`);
const points = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(100 * v).toFixed(0)}`;
const ERAS = ['2001-13', '2014-24'];
const VERDICT = { 1: ['green', 'helps'], '-1': ['red', 'hurts'], 0: ['grey', 'no clear effect'] };
const FAST = 10;          // years: the runs a buyer today could hope to see

function Traits({ rows, pool }) {
  const sorted = [...rows].sort((a, b) => b[pool].passed - a[pool].passed || Math.min(...ERAS.map((e) => b[pool][e].h3.gap)) - Math.min(...ERAS.map((e) => a[pool][e].h3.gap)));
  return (
    <DataTable rows={sorted} rowKey={(r) => r.key} columns={[
      { key: 'n', label: 'Trait', left: true, wrap: true, render: (r) => <><b>{r.name}</b><span className="sub-line">{r.who}</span></> },
      { key: 'v', label: 'Verdict', left: true, render: (r) => <Pill tone={VERDICT[r[pool].passed][0]}>{VERDICT[r[pool].passed][1]}</Pill> },
      ...ERAS.map((e) => ({ key: e, label: e, title: 'points more or fewer that tripled within two years than other stocks on the same day', render: (r) => points(r[pool][e].h3.gap) })),
      { key: 'f', label: 'Fell 30%', title: 'points more or fewer that fell 30% within a year, in the two periods', render: (r) => <span className="mut">{ERAS.map((e) => points(r[pool][e].fell.gap)).join(' / ')}</span> }]} />
  );
}

/** What the 100x stocks of 2000-2026 had in common, and what could be told in advance (winner_lab.py). */
export default function Giants({ onOpen }) {
  const [d, setD] = useState(null);
  useEffect(() => { fetchWinnerLab().then(setD); }, []);
  if (!d) return <div className="loading">Loading the study…</div>;
  if (d.error) return <div><PageHead title="100x stocks" /><div className="panel">{d.error}</div></div>;
  const g = d.giants, h = d.holding, start = Object.entries(g.started);
  const fast = g.list.filter((r) => r.years < FAST);
  const bars = ERAS.flatMap((e) => [
    { key: `${e}s`, name: e, value: 100 * d.eras[e].signal.x3, note: `Next Bull signals (${fmtNum(d.eras[e].signal.n, 0)})` },
    { key: `${e}a`, name: '\u00a0', dim: true, value: 100 * d.eras[e].any.x3, note: 'any well-traded stock' }]);
  const listed = [
    { key: 's', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} onOpen={onOpen} /> },
    { key: 'x', label: 'Rose', value: (r) => r.x, render: (r) => <b>{fmtNum(r.x, 0)}x</b> },
    { key: 'y', label: 'Years', value: (r) => r.years, render: (r) => r.years },
    { key: 'a', label: 'From', left: true, value: (r) => r.start, render: (r) => niceDate(r.start) },
    { key: 'p', label: 'Price then', title: 'the price quoted that day', value: (r) => r.price, render: (r) => `₹${fmtNum(r.price, r.price < 10 ? 1 : 0)}` },
    { key: 'w', label: 'Worst fall on the way', value: (r) => -r.worst, render: (r) => pct(-r.worst) },
    { key: 't', label: 'Top on', value: (r) => r.peak, render: (r) => niceDate(r.peak) },
    { key: 'n', label: 'Since the top', value: (r) => r.since, render: (r) => <span className={r.since <= -.5 ? 'neg' : 'mut'}>{r.since > -.005 ? 'at the top' : `−${pct(-r.since)}`}</span> }];
  return (
    <div>
      <PageHead title="100x stocks" sub={`Every NSE main-board stock that rose 100 times between ${niceDate(d.from)} and ${niceDate(d.as_of)}, and what could be told in advance.`} />
      <div className="panel">
        <b>In short.</b> No number we tested picks out a future 100x stock at the start; being small only raises the odds a little. What they shared was a start near
        a market low, many years, and an owner who sat through a fall of about {pct(-g.worst[1])}. The Next Bull scan found {h.signalled} of these {h.giants}, usually about {h.wait_years} years after the low,
        with a further {h.left}x still to come in the middle case.
      </div>
      <div className="grid cards" style={{ marginTop: 12 }}>
        <Stat label="Rose 100x or more" value={g.n} note={`${g.still} are still there; ${g.lost80} later lost 80% or more`} />
        <Stat label="Time it took" value={`${Math.round(g.years[1])} years`} note={`the middle one; ${g.under10y} did it in under ${FAST}`} />
        <Stat label="Worst fall on the way" value={pct(-g.worst[1])} note="the middle one" />
        <Stat label="Price at the start" value={`₹${g.price[1]}`} note={`${pct(g.cheap)} started at ₹200 or less`} />
      </div>

      <Section title="What to take from it">
        <div className="panel"><ul style={{ margin: 0, paddingLeft: 18 }}>
          <li><b>The start of a bull run matters most.</b> {g.started['2009']} began in 2009 alone, just after a crash, against {g.started['2010-19']} in the ten years that followed. Another {g.started['2000-03']} began in the sold-out market of 2000-03, though those have also had the most time. That is what the Bull Start page is for.</li>
          <li><b>You do not need the low.</b> The scan fired after these stocks were already up {h.already_up}x, and {h.still_100x} of them still rose 100x from there.</li>
          <li><b>A tight stop loses them.</b> Selling after a 25% fall from the high kept {h.stop25.toFixed(1)}x in the middle case. Selling after a 50% fall kept {h.stop50.toFixed(1)}x, and {h.stop50_10x} of the {h.signalled} still made 10x or more. {pct(h.halved)} of them halved at least once on the way.</li>
          <li><b>Most stocks are not these.</b> The list is made with hindsight, so it shows what holding a winner feels like, not what to expect from a new buy.</li></ul></div>
      </Section>

      <Section title="Does the Next Bull scan work on years it never saw?" note="Share of signals that tripled within two years. The scan was built on 2014 onwards, so 2001-13 is the honest test.">
        <div className="panel"><Bars rows={bars} max={35} format={(v) => `${Math.round(v)}%`} />
          <p className="small" style={{ margin: '12px 0 0' }}>It helped in both, but less in the years it had not seen. Signals in a tired market, long after the last crash, did poorly in both:
            {' '}{ERAS.map((e) => `${pct(d.eras[e].market.late.signal.x3)} tripled in ${e}`).join(', ')}. The market level already blocks those.</p></div>
      </Section>

      <Section title="The famous traits, tested here" note="Ideas from 100-bagger books and quant funds. A trait counts only if it worked in both periods. The numbers are points more or fewer that tripled than other stocks on the same day. Fell 30% is the same count for a 30% fall within a year, first period / second period.">
        <Traits rows={d.traits} pool="all" />
        <Fold title="The same, only among stocks already in the top 10% over six months"><Traits rows={d.traits} pool="leaders" /></Fold>
      </Section>

      <Section title={`The fast ones: 100x in under ${FAST} years (${fast.length})`} note="Bought near the low, sold at the top. Click a name for its chart.">
        <DataTable rows={fast} rowKey={(r) => r.symbol} onRow={(r) => onOpen(r.symbol)} limit={12} columns={listed} />
      </Section>

      <Section title="Background">
        <Fold title={`All ${g.n} of them`}><DataTable rows={g.list} rowKey={(r) => r.symbol} onRow={(r) => onOpen(r.symbol)} limit={25} columns={listed} />
          <p className="small">When they began: {start.map(([k, v]) => `${k}: ${v}`).join(', ')}.</p></Fold>
        <Fold title="Quant-fund styles on NSE stocks">
          <div className="table-panel"><div className="table-wrap"><table>
            <thead><tr><th className="left" rowSpan={2}>20 stocks, changed monthly</th>{['2001-13', '2014-26'].map((e) => <th key={e} colSpan={2} style={{ textAlign: 'center' }}>{e}</th>)}</tr>
              <tr>{['2001-13', '2014-26'].map((e) => <React.Fragment key={e}><th>Always invested</th><th title="in cash while under 45% of stocks are above their 200-day average">Out in a weak market</th></React.Fragment>)}</tr></thead>
            <tbody>{d.funds.map((f) => <tr key={f.style} className="static"><td className="left">{f.style}</td>{['2001-13', '2014-26'].flatMap((e) => ['in', 'rule'].map((k) => (
              <td key={e + k}>{pct(f[e][k].year)} <span className="mut">/ −{pct(-f[e][k].fall)}</span></td>)))}</tr>)}</tbody>
          </table></div></div>
          <p className="small">Return a year, then the worst fall, after costs. Strong stocks won in both periods, and stepping aside in a weak market made the worst falls much smaller. Next Bull already uses both ideas.</p></Fold>
        <Fold title="Limits"><ul>
          <li>Prices before 2014 come from NSE&apos;s old daily files, corrected for splits and bonuses with a rule. A few runs may still be wrong; stocks with clearly faulty prices were left out.</li>
          <li>Dividends are not counted. Companies that vanished are included up to their last trade.</li>
          <li>Company accounts are not on file before 2015, so the trait table is about price and trading only. Accounts were tested apart; see any stock&apos;s Fundamentals tab.</li>
          <li>{d.traits.length} traits were tried. The two-period rule was fixed before the results were seen, but one or two could still pass by luck.</li></ul>
          <p>Full tables: <code>bear_reversal/reports/WINNER_LAB.md</code>. Method and sources: <code>docs/WINNERS_2026-12-27.md</code>. Re-run: <code>python bear_reversal/winner_lab.py</code>.</p></Fold>
      </Section>
    </div>
  );
}
