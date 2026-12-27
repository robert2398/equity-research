import React, { useEffect, useState } from 'react';
import { fetchBaseLab, fetchLedger, fmtNum, fmtPct } from '../api.js';
import { skipReasons } from '../chart/known.js';
import { Base, DecideModal, LedgerButton, MustTag, SizePill, ledgerEpisode, signed } from '../components/LedgerDecide.jsx';
import { DataTable, Fold, MarketBar, PageHead, Pill, Score, Section, Stat, Sym, traded } from '../components/ui.jsx';

const TONE = { BUY: 'green', SECOND: 'hi', BREAKOUT: 'amber', FAILED: 'red', BASING: 'grey' };
const NAME = { SECOND: 'second list', BASING: 'basing' };

/** The first IPO base against later ones, by the run before (base_lab.py). */
function Bases({ d }) {
  const h = (v) => `${Math.round(v * 100)}%`; const g = d.groups;
  return (
    <>
      <p><b>Base</b> is where the breakout came from. <b>First base</b> is the first breakout since listing. <b>Later base</b> is a breakout after at least 40 quiet sessions.
        <b> Same move</b> means it already broke out within the last 40 sessions, so it is not a new base. <b>Run</b> is how far the stock had already risen from its low.</p>
      <div className="table-panel"><div className="table-wrap"><table>
        <thead><tr><th className="left">Breakouts, 2012-24</th><th>Signals</th><th>Tripled in 2 years</th><th>Ordinary SMEs, same day</th><th>Fell 30% in a year</th><th>Ordinary SMEs</th></tr></thead>
        <tbody>{Object.entries(g).map(([k, s]) => <tr key={k} className="static"><td className="left">{k}</td><td>{s.n.toLocaleString('en-IN')}</td>
          <td><b>{h(s.x3)}</b></td><td>{h(s.o3)}</td><td>{h(s.fell)}</td><td>{h(s.o_fell)}</td></tr>)}</tbody>
      </table></div></div>
      <p className="small">NSE and BSE SMEs, in a washout or early bull. The {d.big}x line was drawn after seeing the results, so it is a lead and not a proven rule. It does not change the score, the order or the queue.</p>
    </>
  );
}

/** SME board: breakouts to a 1-year high, stocks near one, and the strongest SMEs (sme_watch.py). */
export default function Sme({ bundle, onOpen }) {
  const [ledger, setLedger] = useState(null);
  const [decide, setDecide] = useState(null);
  const [bases, setBases] = useState(null);
  useEffect(() => { fetchBaseLab().then(setBases); }, []);
  useEffect(() => { fetchLedger().then((v) => setLedger(v && !v.error ? v : null)); }, []);
  const sm = bundle?.candidates?.sme_momentum;
  const buy = sm?.buy;
  if (!buy || buy.error) return <div><PageHead title="SME" /><div className="panel">{buy?.error || 'No SME scan yet. Run the daily scan.'}</div></div>;
  const open = (r) => onOpen(r.symbol);
  const n = (s) => buy.signals.filter((r) => r.status === s).length;
  const act = { key: 'act', label: '', render: (r) => ledger && <span onClick={(e) => e.stopPropagation()}>
    <LedgerButton entry={ledgerEpisode(ledger, r.symbol, 'sme')} onClick={() => setDecide(ledgerEpisode(ledger, r.symbol, 'sme'))} /></span> };
  const stock = { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => (
    <Sym symbol={r.symbol} sub={r.lane === 'M' ? 'moved to the main board' : null} onOpen={onOpen}>
      {r.breakout_date && <MustTag r={ledgerEpisode(ledger, r.symbol, 'sme')} />}
      {r.status === 'BASING' && r.low_promoter && <Pill tone="red" title={`${skipReasons(r).join('; ')}. A breakout here would not be a buy.`}>skip</Pill>}
      {!!r.warnings?.length && <Pill tone="amber" title={r.warnings.join(' · ')}>{r.t2t ? 'T2T' : '!'}</Pill>}</Sym>) };
  const tv = { key: 'tv', label: 'Traded a day', title: 'median of 60 sessions: how much you can realistically buy', value: (r) => r.turnover_cr,
    render: (r) => <span className={r.turnover_cr < 0.1 ? 'neg' : ''}>{traded(r.turnover_cr)}</span> };
  const size = { key: 'size', label: 'Company size', title: 'shares outstanding times the close', value: (r) => r.size_cr,
    render: (r) => traded(r.size_cr) };
  const rs = { key: 'rs', label: 'Rank in SMEs', title: '6-month return rank among eligible SME stocks', value: (r) => r.rs_sme, render: (r) => (r.rs_sme != null ? Math.round(r.rs_sme) : '–') };
  const held = { key: 'p', label: 'Promoters', title: 'what the promoters own; the rule buys at 50% or more', value: (r) => r.prom,
    render: (r) => (r.prom != null ? <span className={r.low_promoter ? 'neg' : ''}>{Math.round(r.prom)}%</span> : '–') };
  const px = { key: 'px', label: 'Close ₹', value: (r) => r.close, render: (r) => fmtNum(r.close, 1) };

  return (
    <div>
      <PageHead title="SME" sub={`SME stocks listed over a year that close at a new 1-year high on heavy volume. Prices to ${sm.as_of || bundle.as_of}.`} />
      <MarketBar phase={buy.clock} ladder={buy.ladder} />
      <div className="grid cards" style={{ marginTop: 12 }}>
        <Stat label="Buy" value={n('BUY')} tone={n('BUY') ? 'pos' : ''} note={`broke out in the last ${buy.fresh} sessions`} />
        <Stat label="Second list" value={n('SECOND')} note="moved to the main board: free slots only" />
        <Stat label="Failed or blocked" value={n('FAILED') + n('BREAKOUT')} note="the reason is in the table" />
        <Stat label="Close to a breakout" value={buy.basing.length} note="within 10% of the 1-year high" />
      </div>

      <Section title="Breakouts" note="Best score first; stocks with promoters under 50% are marked skip. SMEs trade in lots and can be hard to leave, so check the daily traded value.">
        <DataTable rows={buy.signals} rowKey={(r) => r.symbol} onRow={open} limit={20} none="No breakouts in the last 10 sessions." columns={[
          { key: 'st', label: 'Rule says', left: true, render: (r) => <span title={r.why_not || undefined}>{r.low_promoter && r.status === 'BREAKOUT' ? <Pill tone="red">skip</Pill>
            : <Pill tone={TONE[r.status]}>{NAME[r.status] || r.status.toLowerCase()}</Pill>}
            {r.status === 'BUY' && <> <SizePill r={r} /></>}</span> },
          stock,
          { key: 'score', label: 'Score', title: 'tight base, not extended, breakout volume, promoter holding, balance sheet', value: (r) => r.score, render: (r) => <Score value={r.score} cut={null} /> },
          { key: 'd', label: 'Broke out', value: (r) => -r.sessions_ago, render: (r) => (r.sessions_ago === 0 ? 'today' : `${r.sessions_ago}d ago`) },
          { key: 'base', label: 'Base and run so far', title: 'sorts by how far the stock had already risen from its low before this signal', left: true, value: (r) => -r.base_run, render: (r) => <Base r={r} /> },
          px,
          { key: 'vs', label: 'From breakout', title: 'close against the breakout level; 10% below it the breakout has failed', value: (r) => r.vs_pivot,
            render: (r) => <span className={r.vs_pivot >= 0 ? 'pos' : 'neg'}>{signed(r.vs_pivot)}</span> },
          { key: 'v', label: 'Volume', title: 'breakout-day volume against its 50-day median (needs 2x)', value: (r) => r.vratio, render: (r) => `${r.vratio}x` },
          size, tv,
          held,
          buy.signals.some((r) => r.why_not || r.status === 'SECOND') && { key: 'why', label: 'Why it is not a buy', left: true, wrap: true, render: (r) => r.why_not || (r.status === 'SECOND' ? 'second-list setup: for free slots only' : '') },
          act].filter(Boolean)} />
      </Section>

      <Section title="Close to a breakout" note="Listed over a year and just under the 1-year high. A close above it on 2x volume makes it a signal.">
        <DataTable rows={buy.basing} rowKey={(r) => r.symbol} onRow={open} limit={20} columns={[stock,
          { key: 'g', label: 'To go', value: (r) => -r.to_pivot, render: (r) => signed(r.to_pivot, 1) },
          { key: 'pv', label: 'Breakout level ₹', value: (r) => r.pivot, render: (r) => fmtNum(r.pivot, 1) }, px, size, tv, held, rs]} />
      </Section>

      <Section title="Strongest SMEs" note={`Research list, not buys. ${sm.eligible} eligible stocks.`}>
        <DataTable rows={sm.names || []} rowKey={(r) => r.symbol} onRow={open} limit={10} columns={[stock, rs,
          { key: 'r6', label: '6 months', value: (r) => r.ret6m, render: (r) => <span className={r.ret6m >= 0 ? 'pos' : 'neg'}>{fmtPct(r.ret6m, 0)}</span> },
          px, tv,
          { key: 'a', label: 'Volume', title: '20-day against the prior 120-day traded value', value: (r) => r.turnover_accel, render: (r) => (r.turnover_accel != null ? `${r.turnover_accel}x` : '–') },
          { key: 'h', label: 'Off 1-year high', value: (r) => r.off_high, render: (r) => fmtPct(r.off_high, 0) }, act]} />
      </Section>

      <Section title="Background">
        <Fold title="The rule and its record"><p>{buy.rule}</p><p>{buy.note}</p>
          {ledger?.rules?.sme && <p><b>Record.</b> {ledger.rules.sme.hit2x}. The 2022-24 number is a small sample from one strong run.</p>}</Fold>
        {bases?.groups && <Fold title="First base, later base and the run so far"><Bases d={bases} /></Fold>}
        <Fold title="How the strongest-SME list is made"><p>{sm.rule}</p><p>{sm.note}</p></Fold>
      </Section>

      {decide && ledger && <DecideModal row={decide} asOf={ledger.sme_as_of || ledger.as_of} onClose={() => setDecide(null)}
        onSaved={(v) => { setLedger(v); setDecide(null); }} />}
    </div>
  );
}
