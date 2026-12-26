import React, { useEffect, useState } from 'react';
import { fetchLeaderLab, fmtNum } from '../api.js';
import { Bars, Fold, PageHead, Section } from '../components/ui.jsx';

const PERIODS = ['2016-19', '2020-21', '2022-24', '2025-26'];
const pct = (v, d = 0) => (v == null ? '–' : `${(v * 100).toFixed(d)}%`);
const points = (v) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}`;

function Cell({ s }) {
  if (!s?.n) return <span className="mut">–</span>;
  return <span title={`median 1-year return ${pct(s.one_year)}`}><b>{s.n5} of {s.n}</b> <span className="mut">· {pct(s.x2)} doubled</span></span>;
}

function Books({ data }) {
  const spans = Object.keys(Object.values(data)[0]);
  return (
    <div className="table-panel"><div className="table-wrap"><table>
      <thead>
        <tr><th rowSpan={2}>Rules</th>{spans.map((s) => <th key={s} colSpan={3} style={{ textAlign: 'center' }}>{s}</th>)}</tr>
        <tr>{spans.map((s) => <React.Fragment key={s}><th>A year</th><th title="median run-by-run difference to the old rules, in points a year, and the share of runs that did better">Against old</th><th title="average number of 5x winners the book held">5x held</th></React.Fragment>)}</tr>
      </thead>
      <tbody>{Object.entries(data).map(([name, d], k) => (
        <tr key={name} className="static"><td>{name}</td>{spans.map((s) => <React.Fragment key={s}>
          <td title={`10th to 90th percentile: ${pct(d[s].low)} to ${pct(d[s].high)}; worst fall ${pct(d[s].drawdown)}`}>{pct(d[s].cagr)}</td>
          <td className={k === 0 ? 'mut' : ''}>{k === 0 ? '–' : <>{points(d[s].vs_old)} <span className="mut">({pct(d[s].better)})</span></>}</td>
          <td>{fmtNum(d[s].held_5x, 1)}</td></React.Fragment>)}</tr>))}</tbody>
    </table></div></div>
  );
}

const POOL = [[' (the BUY pool)', ''], ['Same signal above ₹200, grade A+ / A', 'A+ / A above ₹200'], ['Fresh pool: RS rank 80-90, ₹200 or less', 'Rank 80-90, up to ₹200']];
const short = (n) => POOL.reduce((x, [a, b]) => x.replace(a, b), n);

/** What the tests behind the rules found, including what did not work (leader_lab.py). */
export default function Evidence() {
  const [d, setD] = useState(null);
  useEffect(() => { fetchLeaderLab().then(setD); }, []);
  if (!d) return <div className="loading">Loading the test results…</div>;
  if (d.error) return <div><PageHead title="Evidence" /><div className="panel">{d.error}</div></div>;
  const bars = Object.entries(d.score).filter(([, v]) => v.test?.n_high).flatMap(([name, v]) => [
    { name: short(name), value: v.test.high * 100, note: `score ${d.leader_min}+, ${v.test.n_high} signals`, title: name },
    { name: '', dim: true, value: v.test.low * 100, note: `under ${d.leader_min}, ${v.test.n_low} signals`, title: name }]);
  return (
    <div>
      <PageHead title="Evidence" sub={`What the rules did on past data to ${d.as_of}. Bought at the next open, sold 50% below the highest close or after two years, costs included.`} />
      <div className="panel">
        <b>In short.</b> The leader score is good at keeping the stocks that go on to make 5x. It has not been shown to make a 20-stock book
        earn more: it did better in 2020-24, but slightly worse over the full ten years and in 2025-26, the only period it was not built on. The must-buy label has its own record on the Must Buy page.
      </div>

      <Section title="Share of signals that reached 5x, 2016-24" note="Blue passes the leader score, grey does not.">
        <div className="panel"><Bars rows={bars.map((b, i) => ({ ...b, name: b.name || '\u00a0', key: i }))} max={15} format={(v) => `${v.toFixed(1)}%`} />
          <p className="small" style={{ margin: '12px 0 0' }}>Chance of a gap this large by luck: {Object.entries(d.score).filter(([, v]) => v.test?.p)
            .map(([n, v]) => `${short(n)}: ${v.test.p < 0.01 ? `1 in ${Math.round(1 / v.test.p).toLocaleString('en-IN')}` : pct(v.test.p)}`).join(' · ')}</p></div>
      </Section>

      <Section title="Which gate keeps the 5x winners?" note="Next Bull signals graded A+ or A.">
        <div className="table-panel"><div className="table-wrap"><table>
          <thead><tr><th>Gate</th><th>Signals kept, 2016-24</th><th>5x winners kept</th><th>Signals kept, 2025-26</th><th>5x winners kept</th></tr></thead>
          <tbody>{Object.entries(d.gates).map(([n, g]) => (
            <tr key={n} className="static"><td>{n}</td>{['2016-24', '2025-26'].map((p) => <React.Fragment key={p}>
              <td>{g[p].kept} of {g[p].all_signals}</td><td><b>{g[p].winners} of {g[p].all_winners}</b></td></React.Fragment>)}</tr>))}</tbody>
        </table></div></div>
      </Section>

      <Section title="Each setup by period" note="Signals that reached 5x, out of all signals. Trades from 2025-26 have not had their two years yet.">
        <div className="table-panel"><div className="table-wrap"><table>
          <thead><tr><th>Setup</th>{PERIODS.map((p) => <th key={p}>{p}</th>)}<th title="median daily traded value of the ones that reached 5x">Winners traded a day</th></tr></thead>
          <tbody>{Object.entries(d.lanes).map(([n, v]) => (
            <tr key={n} className="static"><td>{n}</td>{PERIODS.map((p) => <td key={p}><Cell s={v[p]} /></td>)}
              <td>{d.liquidity[n] == null ? '–' : d.liquidity[n] < 1 ? `₹${Math.round(d.liquidity[n] * 100)} lakh` : `₹${d.liquidity[n].toFixed(1)} cr`}</td></tr>))}</tbody>
        </table></div></div>
      </Section>

      <Section title="A 20-stock book" note="Median of 24 runs, each on a random 75% of the signals. Hover a return for its range and worst fall.">
        <Books data={d.books} />
        <div style={{ height: 12 }} />
        <Books data={d.books_next_bull} />
      </Section>

      <Section title="Background"><Fold title="Limits of these tests" open>
        <ul>
          <li>The score was chosen on 2016-24 data, so those years flatter it.</li>
          <li>Industry names are today&apos;s. A company that changed business carries its new label into the past.</li>
          <li>Company accounts are thin before 2018. A missing number scores half its points.</li>
          <li>One or two huge winners can carry a book, which is why each one is run 24 times on different signals.</li>
          <li>Small stocks may not be buyable in size at the open. The tests do not model that.</li>
        </ul>
        <p>Full tables: <code>bear_reversal/reports/LEADER_LAB.md</code>. Re-run: <code>python bear_reversal/leader_lab.py</code>.</p>
      </Fold></Section>
    </div>
  );
}
