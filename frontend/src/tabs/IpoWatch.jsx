import React, { useEffect, useState } from 'react';
import { fetchIpoWatch, fetchLedger, fmtNum, fmtPct } from '../api.js';
import { DecideModal, LedgerButton, MustTag, ledgerEpisode } from '../components/LedgerDecide.jsx';
import { DataTable, Fold, MarketBar, PageHead, Pill, Score, Section, Seg, Stat, Sym, traded } from '../components/ui.jsx';

const STATUS = {
  BUY: ['green', 'buy'], SECOND: ['hi', 'second list'], BREAKOUT: ['amber', 'breakout'], BASING: ['grey', 'basing'],
  REBASING: ['grey', 'later base'], 'TOO NEW': ['grey', 'too new'], TRIGGERED: ['grey', 'broke out earlier'], 'PAST WINDOW': ['grey', 'past year one'],
};
const CLOCK_PILL = { WASHOUT: 'amber', 'EARLY BULL': 'green', 'BROAD BULL': 'hi', NEUTRAL: 'grey' };
const building = (r) => r.status === 'BASING' || r.status === 'REBASING';
const VIEWS = [
  ['signals', 'Signals', (r) => ['BUY', 'SECOND', 'BREAKOUT'].includes(r.status)],
  ['near', 'Within 15% of a breakout', (r) => building(r) && r.to_pivot <= 0.15],
  ['basing', 'All bases', (r) => building(r) || r.status === 'TOO NEW'],
  ['triggered', 'Broke out earlier', (r) => r.status === 'TRIGGERED'],
  ['all', 'All', () => true],
];
const BOARDS = [['all', 'Both boards'], ['SME', 'SME'], ['MAIN', 'Main board']];
const RULE = { A: 'SME, calm listing', B: 'Main board', H: 'SME, hot listing', R: 'SME, later base' };
const signed = (v, d = 0) => (v == null ? '–' : `${v >= 0 ? '+' : ''}${fmtPct(v, d)}`);

/** What happened, or what still has to happen, in words. */
function Trigger({ r }) {
  if (r.signal_date && !building(r)) {
    return <>Broke out {r.signal_age === 0 ? 'today' : `${r.signal_age}d ago`} at ₹{fmtNum(r.signal_price, 1)}{' '}
      <span className={r.since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.since_signal)}</span></>;
  }
  if (r.pivot == null) return '–';
  return <>Needs a close above ₹{fmtNum(r.pivot, 1)} ({signed(r.to_pivot)}){r.needs_turnover_cr != null && ` with ${traded(r.needs_turnover_cr)} traded`}</>;
}

function columns({ onOpen, ledger, onLedger }) {
  return [
    { key: 'st', label: 'Status', left: true, render: (r) => { const [tone, text] = STATUS[r.status] || ['grey', r.status.toLowerCase()];
      return <Pill tone={tone} title={(r.why_not || []).join(' · ') || undefined}>{text}</Pill>; } },
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => (
      <Sym symbol={r.symbol} sub={r.company} onOpen={onOpen}
        title={r.mcap_now_cr != null ? `${r.company}: market cap ₹${Math.round(r.mcap_now_cr).toLocaleString('en-IN')} cr` : undefined}>
        {r.signal_date && !building(r) && <MustTag r={ledgerEpisode(ledger, r.symbol, 'ipo')} />}
        {r.must_ready && r.to_pivot <= 0.3 && <Pill tone="hi" title="a breakout here would be a must buy">if it breaks out: must buy</Pill>}
        {r.t2t && <Pill tone="amber" title="trade-to-trade segment: delivery only">T2T</Pill>}
        {!!r.warnings?.length && <Pill tone="amber" title={r.warnings.join(' · ')}>!</Pill>}</Sym>) },
    { key: 'rule', label: 'Rule', title: 'the letter is the buying rule it fits; no letter means none', left: true, value: (r) => r.tier || 'Z', render: (r) => (r.tier ? <span><b>{r.tier}</b> <span className="mut">{RULE[r.tier]}</span></span>
      : <span className="mut">{r.board === 'SME' ? 'SME' : 'Main board'}</span>) },
    { key: 'score', label: 'Score', title: 'small listing size, maturity, tight base, not crowded, sound balance sheet', value: (r) => r.rank,
      render: (r) => <Score value={r.rank} cut={null} /> },
    { key: 'trig', label: 'Breakout', left: true, wrap: true, value: (r) => (r.to_pivot != null ? r.to_pivot : r.signal_age), render: (r) => <Trigger r={r} /> },
    { key: 'listed', label: 'Listed', value: (r) => r.listing_date, render: (r) => <span className="sym-cell" title={`${r.sessions} sessions ago`}><span>{r.listing_date}</span><span className="sym-sub">{signed(r.listing_gain)} on day one</span></span> },
    { key: 'close', label: 'Close ₹', title: 'sorts by the return since the issue price', value: (r) => r.from_issue, render: (r) => (
      <span className="sym-cell"><span>{fmtNum(r.close, 1)}</span><span className={`sym-sub ${r.from_issue >= 0 ? 'pos' : 'neg'}`}>{signed(r.from_issue)} on issue</span></span>) },
    { key: 'size', label: 'Company size', title: 'shares outstanding times the close; SME must buys are ₹150 crore or less', value: (r) => r.size_cr ?? r.mcap_now_cr,
      render: (r) => traded(r.size_cr ?? r.mcap_now_cr) },
    { key: 'tv', label: 'Traded a day', title: 'median of 20 sessions: how much you can realistically buy', value: (r) => r.turnover_cr,
      render: (r) => <span className={r.turnover_cr < 0.1 ? 'neg' : ''}>{traded(r.turnover_cr)}</span> },
    { key: 'why', label: 'Why it is not a buy', left: true, wrap: true, render: (r) => (r.why_not || []).join(' · ')
      || (r.status === 'SECOND' ? 'passes a second-list rule: for free slots only' : '') },
    { key: 'act', label: '', render: (r) => ledger && <span onClick={(e) => e.stopPropagation()}>
      <LedgerButton entry={ledgerEpisode(ledger, r.symbol, 'ipo')} onClick={() => onLedger(ledgerEpisode(ledger, r.symbol, 'ipo'))} /></span> },
  ];
}

function Evidence({ lab }) {
  if (!lab?.by_phase) return null;
  const order = ['pre', 'early', 'mid', 'late', 'after'];
  const phases = [...lab.by_phase].sort((a, b) => a.run.localeCompare(b.run) || order.indexOf(a.phase) - order.indexOf(b.phase));
  const clock = (lab.by_clock || []).filter((r) => r.rule === 'BREAKOUT + listing gain < 30%' && r.group !== 'Main board ≥ ₹5,000cr');
  const h = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`);
  return (
    <>
      <div className="small" style={{ marginBottom: 6 }}>
        {Object.entries(lab.runs || {}).map(([k, v]) => `${k}: low ${v.low} → peak ${v.peak} (Nifty 500 ${signed(v.gain)})`).join(' · ')}
        {' '}· {lab.coverage?.matched} NSE IPOs since 2016 · bought at the listing-day close · 2y figures need 2 years of history
      </div>
      <div className="panel" style={{ overflowX: 'auto' }}>
        <table>
          <thead><tr><th>Listed</th><th>n</th><th>Listing gain</th><th>1y</th><th>1y &gt; 0</th><th>2x in 2y</th><th>5x in 2y</th><th>Trail median</th></tr></thead>
          <tbody>
            {phases.map((r) => (
              <tr key={r.run + r.phase}>
                <td>{r.run} · {lab.phase_name?.[r.phase] || r.phase}</td><td>{r.n}</td><td>{signed(r.listing_gain)}</td>
                <td className={r.r252 >= 0 ? 'pos' : 'neg'}>{signed(r.r252)}</td><td>{h(r.pos252)}</td>
                <td>{h(r.hit2x_2y)}</td><td>{h(r.hit5x_2y)}</td>
                <td className={r.trail_med >= 0 ? 'pos' : 'neg'}>{signed(r.trail_med)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="small" style={{ marginTop: 6 }}>Listing early in a run (6 months before the low to 6 months after) beat
          listing late; the year after a peak and the years outside both runs were weak.</div>
      </div>
      <div className="panel" style={{ overflowX: 'auto', marginTop: 8 }}>
        <div className="small" style={{ marginBottom: 6 }}><b>The buy rule by bull clock on the signal day</b> (breakout + listing gain &lt; 30%, every IPO since 2016)</div>
        <table>
          <thead><tr><th>Group</th><th>Clock</th><th>n</th><th>with 2y</th><th>1y</th><th>2x in 2y</th><th>Trail median</th><th>Trail wins</th></tr></thead>
          <tbody>
            {clock.filter((r) => r.n).map((r) => (
              <tr key={r.group + r.clock}>
                <td>{r.group}</td><td><span className={`pill ${CLOCK_PILL[r.clock]}`}>{r.clock.toLowerCase()}</span></td>
                <td>{r.n}</td><td>{r.n_full}</td><td className={r.r252 >= 0 ? 'pos' : 'neg'}>{signed(r.r252)}</td>
                <td>{h(r.hit2x_2y)}</td><td className={r.trail_med >= 0 ? 'pos' : 'neg'}>{signed(r.trail_med)}</td><td>{h(r.trail_win)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export default function IpoWatch({ onOpen }) {
  const [data, setData] = useState(null);
  const [view, setView] = useState('signals');
  const [board, setBoard] = useState('all');
  const [ledger, setLedger] = useState(null);         // signal_ledger view (IPO episodes)
  const [decide, setDecide] = useState(null);
  useEffect(() => { fetchIpoWatch().then(setData); }, []);
  useEffect(() => { fetchLedger().then((v) => setLedger(v && !v.error ? v : null)); }, []);

  if (!data) return <div className="loading">Loading IPOs…</div>;
  if (data.error) return <div className="panel">{data.error}</div>;

  const byBoard = data.rows.filter((r) => board === 'all' || r.board === board);
  const rows = byBoard.filter(VIEWS.find(([id]) => id === view)[2]);   // the scan's order until a header is clicked
  const c = data.counts;
  const upcoming = data.upcoming || [];

  return (
    <div>
      <PageHead title="IPO" sub={`Every NSE listing in its first year, main board and SME, and the breakout it needs. Prices to ${data.as_of}. BSE-only listings are not covered.`} />
      <MarketBar phase={data.clock?.phase} ladder={data.ladder} />
      <div className="grid cards" style={{ marginTop: 12 }}>
        <Stat label="Buy" value={c.BUY || 0} tone={c.BUY ? 'pos' : ''} note="rule A or B, last 10 sessions" onClick={() => setView('signals')} />
        <Stat label="Second list" value={c.SECOND || 0} note="rule H or R, for free slots" onClick={() => setView('signals')} />
        <Stat label="Broke out, not a buy" value={c.BREAKOUT || 0} note="the reason is in the table" onClick={() => setView('signals')} />
        <Stat label="Near a breakout" value={data.rows.filter(VIEWS[1][2]).length} note="within 15%" onClick={() => setView('near')} />
        <Stat label="Upcoming" value={upcoming.length} note="open or waiting to list" />
      </div>

      <Section title="Listings" side={<>
        <Seg label="Which listings" value={view} onChange={setView} options={VIEWS.map(([id, label, f]) => [id, label, byBoard.filter(f).length])} />
        <Seg label="Board" value={board} onChange={setBoard} options={BOARDS} /></>}>
        <DataTable key={view} columns={columns({ onOpen, ledger, onLedger: setDecide })} rows={rows} rowKey={(r) => r.symbol + r.listing_date}
          onRow={(r) => onOpen(r.symbol)} limit={25} none="Nothing here today." />
      </Section>

      {upcoming.length > 0 && (
        <Section title="Upcoming" note="This scan only times entries after listing. Whether to apply is your call.">
          <DataTable rows={upcoming} rowKey={(u) => u.symbol + u.open} columns={[
            { key: 's', label: 'Stock', left: true, value: (u) => u.symbol, render: (u) => <span className="sym-cell"><b>{u.symbol}</b><span className="sym-sub">{u.company}</span></span> },
            { key: 'b', label: 'Board', left: true, value: (u) => u.board, render: (u) => (u.board === 'SME' ? 'SME' : 'Main board') },
            { key: 'p', label: 'Price band', render: (u) => u.price_range }, { key: 'o', label: 'Opens', render: (u) => u.open }, { key: 'c', label: 'Closes', render: (u) => u.close }]} />
        </Section>
      )}

      <Section title="Background">
        <Fold title="The rules, and what each one did">
          <ul>{['A', 'B', 'H', 'R'].filter((k) => data.tiers?.[k]).map((k) => <li key={k}><b>{k}</b>: {data.tiers[k]}</li>)}</ul>
          <p><b>The signal:</b> {data.rule}.</p>
          <p>{data.rank_note}</p>
          <p>Many past winners traded only a few lakh rupees a day, so check that you can actually build and leave a position.
            {data.ladder_sizes_ipo ? '' : ' The market ladder does not size IPO buys: they were not sensitive to it.'}</p>
        </Fold>
        <Fold title="IPO results since 2016"><Evidence lab={data.lab} /></Fold>
      </Section>

      {decide && ledger && (
        <DecideModal row={decide} asOf={ledger.ipo_as_of || ledger.as_of} onClose={() => setDecide(null)}
          onSaved={(v) => { setLedger(v); setDecide(null); }} />
      )}
    </div>
  );
}
