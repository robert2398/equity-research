import React, { useEffect, useState } from 'react';
import { fetchIpoWatch, fetchLedger, fetchMustBuyLab, fmtNum } from '../api.js';
import { figuresOnly, isSkip, skipReasons } from '../chart/known.js';
import { DecideModal, STATUS_PILL, signed } from '../components/LedgerDecide.jsx';
import { ago, mustColumns, setupCell, setupName, sizeColumn } from '../components/MustBuy.jsx';
import { Bars, DataTable, Fold, MarketBar, PageHead, Pill, Section, Seg, Stat, Sym, traded } from '../components/ui.jsx';

const pct = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`);
const SPANS = ['2016-21', '2022', '2023', '2024', '2025', '2026', 'All'];
const REACH = 0.3;         // a base this close to its breakout is worth watching
const NEAR_SIZE = 200;     // ₹ crore: just over the size limit

/** Bases whose breakout would be a must buy at today's size, traded value and market. */
function nextUp(ipo, sme) {
  const a = (ipo?.rows || []).map((r) => ({ ...r, setup: { A: 'SME IPO', H: 'SME IPO, hot listing', R: 'SME IPO, later base' }[r.tier], sub: r.company }));
  const b = (sme?.basing || []).map((r) => ({ ...r, setup: 'SME breakout' }));
  return [...a, ...b].filter((r) => r.must_ready && r.to_pivot <= REACH).sort((x, y) => x.to_pivot - y.to_pivot);
}

function Record({ d }) {
  const spans = SPANS.filter((s) => d.score['Must buy'][s]?.n);
  const bars = spans.filter((s) => d.score['Must buy'][s].n >= 5).flatMap((s) => [
    { key: `${s}m`, name: s === 'All' ? 'All years' : s, value: d.score['Must buy'][s].x5 * 100, note: `${d.score['Must buy'][s].n5} of ${d.score['Must buy'][s].n} must buys` },
    { key: `${s}o`, name: '\u00a0', dim: true, value: d.score['Other signals'][s].x5 * 100, note: `${d.score['Other signals'][s].n5} of ${d.score['Other signals'][s].n} other signals` }]);
  const rows = spans.flatMap((s) => [['Must buy', d.score['Must buy'][s]], ['Other signals', d.score['Other signals'][s]]].map(([k, v]) => ({ s, k, v })));
  return (
    <>
      <div className="panel"><div className="small" style={{ marginBottom: 8 }}>Share that reached 5x within two years. Blue is must buys, grey is every other signal shown.</div>
        <Bars rows={bars} max={35} format={(v) => `${Math.round(v)}%`} /></div>
      <div className="table-panel" style={{ marginTop: 12 }}><div className="table-wrap"><table>
        <thead><tr><th className="left">Period</th><th className="left">Group</th><th>Signals</th><th>Reached 5x</th><th>3x</th><th>Doubled</th>
          <th title="half did better, half did worse">Middle 1-year return</th><th title="50% trailing stop or two years, costs included">Average trade</th><th>Lost over 30%</th></tr></thead>
        <tbody>{rows.map(({ s, k, v }) => (
          <tr key={s + k} className="static"><td className="left">{k === 'Must buy' ? (s === 'All' ? <b>All years</b> : s) : ''}</td>
            <td className={`left ${k === 'Must buy' ? '' : 'mut'}`}>{k}</td><td>{v.n}</td><td><b>{pct(v.x5)}</b></td><td>{pct(v.x3)}</td><td>{pct(v.x2)}</td>
            <td>{signed(v.one_year)}</td><td>{signed(v.trade)}</td><td>{pct(v.lost30)}</td></tr>))}</tbody>
      </table></div></div>
    </>
  );
}

/** From the buy to the highest close ever since: no exit rule, no time limit. */
function ToTop({ t }) {
  const [span, setSpan] = useState('All');
  const m = t.spans[span]['Must buy'], o = t.spans[span]['Other signals'];
  const steps = Object.keys(m.reached).sort((a, b) => a - b);
  const share = (d, k) => <><b>{pct(d.reached[k] / d.n)}</b> <span className="mut">{d.reached[k]}</span></>;
  const years = Object.keys(t.years).sort();
  return (
    <>
      <div style={{ marginBottom: 10 }}><Seg label="Signals from" value={span} onChange={setSpan} options={[['All', 'All signals'], ['2016-24', '2016-24'], ['2025-26', '2025-26']]} /></div>
      <div className="two-up" style={{ rowGap: 10 }}>
        <div className="table-panel"><div className="table-wrap"><table>
          <thead><tr><th className="left">Top reached</th><th>Must buys ({m.n})</th><th>Other signals ({o.n})</th></tr></thead>
          <tbody>
            {steps.map((k) => <tr key={k} className="static"><td className="left">{k}x or more</td><td>{share(m, k)}</td><td>{share(o, k)}</td></tr>)}
            <tr className="static"><td className="left" title="half topped out higher, half lower">Middle signal</td><td><b>{m.median.toFixed(1)}x</b></td><td><b>{o.median.toFixed(1)}x</b></td></tr>
            <tr className="static"><td className="left">Never rose 20%</td><td>{pct(m.under_1_2 / m.n)} <span className="mut">{m.under_1_2}</span></td><td>{pct(o.under_1_2 / o.n)} <span className="mut">{o.under_1_2}</span></td></tr>
          </tbody>
        </table></div></div>
        <div className="table-panel"><div className="table-wrap"><table>
          <thead><tr><th className="left">Must buys from</th><th>Signals</th>{steps.map((k) => <th key={k}>{k}x+</th>)}</tr></thead>
          <tbody>{years.map((y) => <tr key={y} className="static"><td className="left">{y}</td><td>{t.years[y].n}</td>
            {steps.map((k) => <td key={k} className={t.years[y].reached[k] ? '' : 'mut'}>{t.years[y].reached[k]}</td>)}</tr>)}</tbody>
        </table></div></div>
      </div>
      <p className="small">{t.spans.All['Must buy'].years_to_5x_top != null && `Half of the 5-baggers took more than ${t.spans.All['Must buy'].years_to_5x_top} years to reach their top. `}
        Nobody sells at the exact top, so read this as how far the stocks went, not as a return. Recent signals have had less time to run. 2016-24 is the fairer comparison, because the other signals are mostly from 2025-26.</p>
    </>
  );
}

function Limits({ d }) {
  const s = d.same_day_small, f = d.frequency, b = d.books, k = Object.keys(b);
  const sm = d.parts['Small SME'].All, nb = d.parts['Next Bull leader'].All, luck = d.luck;
  const points = (v) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}`;
  const older = (k) => { const v = ['2016-21', '2022', '2023', '2024'].map((x) => d.score[k][x]).filter((x) => x?.n);
    return v.reduce((a, x) => a + x.n5, 0) / v.reduce((a, x) => a + x.n, 0); };
  const gap = (x) => `${Math.round(x.gap * 100)} points`;
  return (
    <ul>
      <li>The rule was chosen on these same signals, after trying about fifty facts about each one. Expect the future to be weaker than this record.</li>
      <li>The yearly mix flatters the headline. For 2016-24 signals alone, {pct(older('Must buy'))} of must buys reached 5x within two years, against {pct(older('Other signals'))} of the others.</li>
      <li>Small SMEs: {sm.n5} of {sm.n} reached 5x. The gap to larger SME signals in the same years was {gap(luck['Small SME against larger SME signals']['5x'])}, which random labels almost never matched.</li>
      <li>Next Bull leaders: {nb.n5} of {nb.n} reached 5x and {pct(nb.x3)} reached 3x. This half is less certain: its 5x gap could be luck (about {pct(luck['Next Bull must buys against other Next Bull']['5x'].p)} of random labels did as well).</li>
      {s['2023'] && s['2025'] && <li>Part of the gain is simply being small. In 2023, {pct(s['2023'].other_x5)} of similar small SMEs without a signal also reached 5x, against {pct(s['2023'].x5)} of must buys. In 2025 it was {pct(s['2025'].other_x5)} against {pct(s['2025'].x5)}.</li>}
      <li>They come in bursts: {fmtNum(f.per_month, 1)} a month on average since 2020, none in {f.none} of {f.months} months, {f.most} in the busiest month.</li>
      <li>A 20-stock book that bought must buys first differed from today&apos;s queue by {points(b[k[1]]['2016-26'].vs_old)} points a year over 2016-26, {points(b[k[1]]['2020-24'].vs_old)} in 2020-24 and {points(b[k[1]]['2025-26'].vs_old)} in 2025-26.</li>
      <li>Most of these companies trade a few lakh rupees a day in fixed lots. A large position may not be possible to buy, or to leave, near these prices.</li>
      <li>Trades from 2025-26 have not had their two years, so their numbers can still move. Company sizes before 2024 use a later share count.</li>
    </ul>
  );
}

const labColumns = (size) => [
  { key: 'd', label: 'Signal', left: true, value: (r) => r.date, render: (r) => r.date },
  { key: 's', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <b>{r.symbol}</b> },
  { key: 'k', label: 'Setup', left: true, value: (r) => r.setup, render: (r) => r.setup },
  size,
  { key: 'b', label: 'Best in 2 years', value: (r) => r.best, render: (r) => <b className={r.best >= 5 ? 'pos' : ''}>{r.best.toFixed(1)}x</b> },
  { key: 'top', label: 'Absolute top', title: 'highest close since the buy, no time limit', value: (r) => r.top, render: (r) => (r.top == null ? '–' : <span title={`on ${r.top_date}`}><b className={r.top >= 5 ? 'pos' : ''}>{r.top.toFixed(1)}x</b></span>) },
  { key: 'y', label: 'After 1 year', value: (r) => r.one_year, render: (r) => signed(r.one_year) },
  { key: 't', label: 'Trade', title: '50% trailing stop or two years, costs included', value: (r) => r.trade, render: (r) => <span className={r.trade >= 0 ? 'pos' : 'neg'}>{signed(r.trade)}</span> }];

const pastColumns = [
  { key: 'best', label: 'Best so far', title: 'highest close since the signal', value: (r) => r.best_since_signal, render: (r) => signed(r.best_since_signal) },
  { key: 'st', label: 'Status', value: (r) => r.shown_status, render: (r) => <Pill tone={STATUS_PILL[r.shown_status]}>{r.shown_status === 'NEW' ? 'undecided' : r.shown_status.toLowerCase()}</Pill> }];

/** Next Bull signals that met every must-buy rule at a share price above ₹200: their own group, never queued. */
function Above({ rows, near, lab, sessions, onOpen, onDecide }) {
  const open = rows.filter((r) => r.above_open); const past = rows.filter((r) => !r.above_open);
  const s = lab?.spans['2016-24']; const names = near.map((r) => r.symbol);
  return (
    <Section title="Above ₹200, kept separate" note={<>These met every must-buy rule on the day they fired, but the share price was above ₹200. They are not in the buying queue
      {s ? <>: {pct(s.above.x5)} of them reached 5x within two years, against {pct(s.cheap.x5)} of the cheaper Next Bull must buys (signals from 2016-24).</> : '.'}</>}>
      <DataTable rows={open} rowKey={(r) => r.id} onRow={onDecide} columns={mustColumns({ onOpen, onDecide, more: [
        { key: 'why', label: 'Why', left: true, wrap: true, render: (r) => r.must_why }] })}
        none={<><b>None fired in the last {sessions} sessions.</b>{names.length > 0 && <> {names.join(', ')} {names.length > 1 ? 'each missed' : 'missed'} one condition; see the next table.</>}</>} />
      {past.length > 0 && <Fold title={`From the last year, good and bad (${past.length})`}>
        <DataTable rows={past} rowKey={(r) => r.id} onRow={onDecide} columns={mustColumns({ onOpen, onDecide, past: true, more: pastColumns })} /></Fold>}
      {s && <Fold title="How they compare with the cheaper ones">
        <div className="table-panel"><div className="table-wrap"><table>
          <thead><tr><th className="left">Signals from 2016-24</th><th>Signals</th><th>Doubled</th><th>Reached 3x</th><th>Reached 5x</th><th title="highest close ever since the buy, no time limit">5x at the top</th><th title="50% trailing stop or two years, costs included">Middle trade</th><th>Lost over 30%</th></tr></thead>
          <tbody>{[['Above ₹200', s.above], ['Next Bull must buys, up to ₹200', s.cheap]].map(([k, v]) => <tr key={k} className="static"><td className="left">{k}</td><td>{v.n}</td>
            <td>{pct(v.x2)}</td><td>{pct(v.x3)}</td><td>{pct(v.x5)}</td><td>{pct(v.top5 / v.n)}</td><td>{signed(v.middle)}</td><td>{pct(v.lost30)}</td></tr>)}</tbody>
        </table></div></div></Fold>}
      {lab?.past.length > 0 && <Fold title={`Every one since 2016 (${lab.past.length})`}>
        <DataTable rows={lab.past} rowKey={(r) => r.symbol + r.date} onRow={(r) => onOpen(r.symbol)} limit={25}
          columns={labColumns({ key: 'p', label: 'Price that day', value: (r) => r.price, render: (r) => `₹${fmtNum(r.price, 0)}` })} /></Fold>}
    </Section>
  );
}

/** One place for the strongest signals of every scan (must_buy.py, must_buy_lab.py). */
export default function MustBuy({ bundle, onOpen, goTab }) {
  const [ledger, setLedger] = useState(null);
  const [ipo, setIpo] = useState(null);
  const [lab, setLab] = useState(null);
  const [edit, setEdit] = useState(null);
  useEffect(() => { fetchLedger().then(setLedger); fetchIpoWatch().then(setIpo); fetchMustBuyLab().then(setLab); }, []);
  if (!ledger) return <div className="loading">Loading must buys…</div>;
  if (ledger.error) return <div><PageHead title="Must Buy" /><div className="panel">{ledger.error}</div></div>;

  const rule = ledger.rules.must;
  const all = ledger.rows.filter((r) => r.must_buy).sort((a, b) => b.first_date.localeCompare(a.first_date));
  const open = all.filter((r) => r.must_open);
  const past = all.filter((r) => !r.must_open);
  const next = nextUp(ipo, bundle?.candidates?.sme_momentum?.buy);
  const seen = (r) => !isSkip(r) || figuresOnly(r);
  const near = (ledger.above_near || []).filter(seen);          // above ₹200, one condition short
  const close = [...ledger.rows.filter((r) => r.must_miss?.length === 1 && ['NEW', 'WAIT', 'RESEARCHING'].includes(r.status) && !r.failed && seen(r)
    && r.first_signal_age_sessions >= 0 && r.first_signal_age_sessions <= rule.open_sessions && (r.board === 'main' || r.size_cr <= NEAR_SIZE)), ...near];
  const good = lab && !lab.error ? lab : null;
  const m = good?.score['Must buy'].All, o = good?.score['Other signals'].All;
  const lad = ledger.ladder;
  const leadersOn = ['PROVE IT', 'CONFIRMED'].includes(lad?.state);

  return (
    <div>
      <PageHead title="Must Buy" sub={`The strongest signals from Next Bull, SME and IPO in one list. Prices to ${ledger.as_of}. Every other signal is still on its own page.`} />

      {m && <div className="grid cards">
        <Stat label="Open now" value={open.length} tone={open.length ? 'pos' : ''} note={`fired in the last ${rule.open_sessions} sessions`} />
        <Stat label="Reached 5x" value={pct(m.x5)} note={`other signals ${pct(o.x5)}, 2016-26`} />
        <Stat label="Doubled" value={pct(m.x2)} note={`other signals ${pct(o.x2)}`} />
        <Stat label="Lost over 30%" value={pct(m.lost30)} note={`other signals ${pct(o.lost30)}`} />
        <Stat label="How often" value={`${fmtNum(good.frequency.per_month, 1)} a month`} note="on average, but in bursts" />
      </div>}

      <Section title="Buy list" note={`Newest first. A must buy stays here for ${rule.open_sessions} sessions: in the tests, buying that late did as well as buying at once.`}>
        <DataTable rows={open} rowKey={(r) => r.id} onRow={setEdit} columns={mustColumns({ onOpen, onDecide: setEdit, more: [sizeColumn,
          { key: 'why', label: 'Why', left: true, wrap: true, render: (r) => r.must_why }] })}
          none={<><b>No must buy is open today.</b> {past[0] && <>The last one was {past[0].symbol} on {past[0].first_date} ({signed(past[0].ret_since_signal)} since{past[0].status === 'BOUGHT' ? ', you hold it' : ''}). </>}
            Months without one are normal. The other signals are on <button type="button" className="btn xs" onClick={() => goTab('today')}>Today</button></>} />
      </Section>

      <Section title="Could be next" note="Not signals yet. If one of these breaks out on enough volume, it becomes a must buy at its current size.">
        <DataTable rows={next} rowKey={(r) => r.symbol + r.setup} onRow={(r) => onOpen(r.symbol)} limit={10} none="No small company is close to a breakout today." columns={[
          { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.sub} onOpen={onOpen} /> },
          { key: 'setup', label: 'Setup', left: true, value: (r) => r.setup, render: (r) => r.setup },
          { key: 'need', label: 'Needs a close above', value: (r) => r.pivot, render: (r) => `₹${fmtNum(r.pivot, 1)}` },
          { key: 'go', label: 'To go', value: (r) => -r.to_pivot, render: (r) => signed(r.to_pivot, 1) },
          { key: 'px', label: 'Close ₹', value: (r) => r.close, render: (r) => fmtNum(r.close, 1) },
          { key: 'co', label: 'Company size', value: (r) => r.size_cr, render: (r) => traded(r.size_cr) },
          { key: 'tv', label: 'Traded a day', value: (r) => r.turnover_cr, render: (r) => <span className={r.turnover_cr < 0.1 ? 'neg' : ''}>{traded(r.turnover_cr)}</span> }]} />
        {!leadersOn && lad && <p className="small">Next Bull stocks cannot become must buys at this point of the market. That starts when {pct(lad.thresholds.prove_it)} of
          stocks are above their 200-day average after a washout. Now it is {pct(lad.breadth200)}.</p>}
      </Section>

      <Above rows={ledger.rows.filter((r) => r.must_above).sort((a, b) => b.first_date.localeCompare(a.first_date))} near={near} lab={good?.above}
        sessions={rule.open_sessions} onOpen={onOpen} onDecide={setEdit} />

      {close.length > 0 && <Section title="Missed by one condition" note="Recent signals that passed everything else. They did not have the must-buy record.">
        <DataTable rows={close} rowKey={(r) => r.id} onRow={(r) => (r.above_200 ? onOpen(r.symbol) : setEdit(r))} limit={8} columns={[
          { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.industry} onOpen={onOpen} /> },
          { key: 'setup', label: 'Setup', left: true, value: setupName, render: setupCell },
          { key: 'fired', label: 'Fired', value: (r) => r.first_date, render: (r) => <>{r.first_date} <span className="mut">{ago(r.first_signal_age_sessions)}</span></> },
          { key: 'ret', label: 'Since signal', value: (r) => r.ret_since_signal, render: (r) => <span className={r.ret_since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.ret_since_signal)}</span> },
          { key: 'miss', label: 'What was missing', left: true, wrap: true, render: (r) => (isSkip(r) ? <><Pill tone="red">skip</Pill> {[...skipReasons(r), ...r.must_miss.filter((m) => !/^(grade|promoters) /.test(m))].join('; ')}</> : r.must_miss[0]) }]} />
      </Section>}

      <Section title="Must buys of the last year" note="Good and bad, newest first. These are past signals, not today's list.">
        <DataTable rows={past} rowKey={(r) => r.id} onRow={setEdit} limit={12} none="None in the last year." columns={mustColumns({ onOpen, onDecide: setEdit, past: true, more: pastColumns })} />
      </Section>

      {good?.to_top && <Section title="From buy to the top" note="How many became baggers: bought at the next open after the signal, measured to the highest close ever since."><ToTop t={good.to_top} /></Section>}

      {good && <Section title="Track record" note={`Every signal since 2016, bought at the next open with a 50% trailing stop. Data to ${good.as_of}.`}><Record d={good} /></Section>}

      <Section title="Background">
        <Fold title="The rule" open><ul><li><b>Small SME:</b> {rule.sme}.</li><li><b>Next Bull leader:</b> {rule.main}.</li>
          {rule.above && <li><b>Above ₹200:</b> {rule.above}. Shown in its own group, never queued.</li>}
          <li>The label is fixed on the day a signal fires and never changes afterwards.</li></ul></Fold>
        {good && <Fold title="How far to trust it" open><Limits d={good} /></Fold>}
        {good && <Fold title={`Every must buy since 2016 (${good.past.length})`}>
          <DataTable rows={good.past} rowKey={(r) => r.symbol + r.date} onRow={(r) => onOpen(r.symbol)} limit={25}
            columns={labColumns({ key: 'c', label: 'Company size', value: (r) => r.size_cr, render: (r) => traded(r.size_cr) })} />
        </Fold>}
        <Fold title="Where the market is"><MarketBar phase={ipo?.clock?.phase} ladder={lad} /></Fold>
      </Section>

      {edit && <DecideModal row={edit} asOf={ledger[`${edit.board}_as_of`] || ledger.as_of} onClose={() => setEdit(null)}
        onSaved={(d) => { setLedger(d); setEdit(null); }} />}
    </div>
  );
}
