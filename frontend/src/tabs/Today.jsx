import React, { useEffect, useMemo, useState } from 'react';
import { fetchBullStart, fetchDataHealth, fetchIpoWatch, fetchLedger, fetchNextBullWatch, fmtNum, fmtPct } from '../api.js';
import { skipReasons } from '../chart/known.js';
import { Base, DecideModal, STATUS_PILL, Stage, signed, sizeLabel } from '../components/LedgerDecide.jsx';
import { mustColumns, sizeColumn } from '../components/MustBuy.jsx';
import BreadthLine from '../components/BreadthLine.jsx';
import { Bars, DataTable, MarketBar, PageHead, Pill, Score, Section, StartAlert, Stat, Sym } from '../components/ui.jsx';

const SETUP = {
  main: (r) => `Next Bull ${r.grade || ''}${r.above_200 ? ', above ₹200' : ''}`, sme: (r) => (r.migrant ? 'SME, moved up' : 'SME breakout'),
  ipo: (r) => `IPO rule ${r.ipo_tier}`, bear: () => 'Bear reversal',
};
const setupOf = (r) => SETUP[r.board](r);

/** One plain line on why the scan likes it, from what the ledger already stores. */
function reason(r) {
  if (r.board === 'main') return r.leader_note;
  if (r.board === 'ipo') return `listed ${r.listing_date}, ${signed(r.listing_gain)} on day one`;
  if (r.board === 'sme') {
    return ['1-year high on heavy volume', r.prom != null && `promoters hold ${Math.round(r.prom)}%`,
      r.vs_pivot != null && `${signed(r.vs_pivot)} from the breakout level`].filter(Boolean).join(', ');
  }
  return [r.sector, (r.setups || []).join('+')].filter(Boolean).join(', ');
}

/** Traded value and warnings live in the scans, not in the ledger: look them up by symbol. */
function scanFacts(nb, ipo, sme) {
  const m = {};
  (nb?.signals || []).forEach((r) => { m[`main:${r.symbol}`] = { tv: r.turnover_cr, warn: r.warnings }; });
  (ipo?.rows || []).forEach((r) => { m[`ipo:${r.symbol}`] = { tv: r.turnover_cr, warn: r.warnings }; });
  (sme?.signals || []).forEach((r) => { m[`sme:${r.symbol}`] = { tv: r.turnover_cr, warn: r.warnings }; });
  return (r) => m[`${r.board}:${r.symbol}`] || {};
}

function nearNames(nb, ipo, sme) {
  const out = [];
  (nb?.signals || []).filter((r) => r.action === 'WAIT').forEach((r) => out.push({
    symbol: r.symbol, scan: 'Next Bull', sub: r.broad_industry, needs: r.action_why, score: r.leader_score, cut: 50, gap: 0, tv: r.turnover_cr }));
  (nb?.warming || []).filter((r) => r.fund_only || (['A+', 'A'].includes(r.grade) && r.leader_score >= 50)).forEach((r) => {
    const n = [r.rs126 < 90 && `6-month rank ${Math.round(r.rs126)} (needs 90)`,
      r.turnover_accel < 1.5 && `traded value ${fmtNum(r.turnover_accel, 1)}x normal (needs 1.5x)`].filter(Boolean);
    out.push({ symbol: r.symbol, scan: 'Next Bull', sub: r.broad_industry, needs: n.join(', '), score: r.leader_score, cut: 50, skip: r.fund_only && skipReasons({ vetoes: r.skip_why }),
      gap: Math.max(0, 90 - r.rs126) / 100, tv: r.turnover_cr });
  });
  const breakout = (r, scan) => out.push({ symbol: r.symbol, scan, sub: r.company,
    needs: `a close above ₹${fmtNum(r.pivot, 1)}${r.needs_turnover_cr ? ` with ₹${r.needs_turnover_cr} cr traded` : ' on 2x volume'}`,
    score: r.rank ?? null, cut: null, gap: r.to_pivot, tv: r.turnover_cr, skip: r.low_promoter && skipReasons(r) });
  (ipo?.rows || []).filter((r) => r.status === 'BASING' && r.tier === 'A' && r.to_pivot <= 0.05).forEach((r) => breakout(r, 'IPO rule A'));
  (sme?.basing || []).filter((r) => r.lane !== 'M' && r.to_pivot <= 0.03).forEach((r) => breakout(r, 'SME breakout'));
  return out.sort((a, b) => Number(!!a.skip) - Number(!!b.skip) || a.gap - b.gap);     // marked ones last
}

export function HealthList({ health }) {
  return (
    <div className="panel health">
      {health.checks.map((c) => (
        <div className="health-line" key={c.name}>
          <Pill tone={c.status === 'ok' ? 'green' : 'amber'}>{c.status === 'ok' ? '✓ ok' : '! check'}</Pill>
          <div><b>{c.name}</b>: {c.detail}{c.fix && <span className="mut">. To fix: {c.fix}</span>}</div>
        </div>))}
    </div>
  );
}

/** The daily page: market, what fired, what waits on you, what you hold, what is close. */
export default function Today({ bundle, onOpen, goTab }) {
  const [nb, setNb] = useState(null);
  const [ipo, setIpo] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [health, setHealth] = useState(null);
  const [track, setTrack] = useState(null);
  const [edit, setEdit] = useState(null);
  useEffect(() => {
    fetchNextBullWatch().then(setNb).catch(() => {});
    fetchIpoWatch().then(setIpo);
    fetchLedger().then(setLedger);
    fetchDataHealth().then(setHealth);
    fetchBullStart().then((d) => { if (!d.error) setTrack(d); });
  }, []);
  const sme = bundle?.candidates?.sme_momentum?.buy;
  const facts = useMemo(() => scanFacts(nb, ipo, sme), [nb, ipo, sme]);
  const near = useMemo(() => nearNames(nb, ipo, sme), [nb, ipo, sme]);

  if (!ledger) return <div className="loading">Loading today…</div>;
  if (ledger.error) return <div className="panel"><h1>Today</h1><p>{ledger.error}</p><p>Run <code>python daily.py</code> first.</p></div>;

  const rows = ledger.rows;
  const must = rows.filter((r) => r.must_open).sort((a, b) => b.first_date.localeCompare(a.first_date));
  const lastMust = rows.filter((r) => r.must_buy && !r.must_open).sort((a, b) => b.first_date.localeCompare(a.first_date))[0];
  const fresh = rows.filter((r) => r.in_queue && r.status === 'NEW' && !r.must_open).sort((a, b) => a.priority - b.priority);
  const waiting = rows.filter((r) => ['WAIT', 'RESEARCHING'].includes(r.status));
  const held = rows.filter((r) => r.status === 'BOUGHT');
  const stops = held.filter((r) => r.position?.stop_hit);
  const second = rows.filter((r) => r.second_list && r.status === 'NEW' && r.on_list_today);
  const free = Math.max(0, ledger.free_size ?? ledger.free);
  const n500 = bundle?.n500 || {};
  const problems = (health?.checks || []).filter((c) => c.status !== 'ok');
  const groups = (nb?.groups || []).slice(0, 8);
  const jump = (id) => () => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' });

  const signalCols = [
    { key: 'n', label: '#', render: (r, i) => <span className="mut">{i + 1}</span> },
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol,
      render: (r) => <Sym symbol={r.symbol} sub={r.industry || r.sector} onOpen={onOpen}>
        {facts(r).warn?.length > 0 && <Pill tone="amber" title={facts(r).warn.join(' · ')}>!</Pill>}</Sym> },
    { key: 'setup', label: 'Setup', left: true, value: setupOf, render: (r) => <>{setupOf(r)}<Base r={r} line /></> },
    { key: 'score', label: 'Score', title: 'the scan\'s own 0-100 score; the tick is the pass mark', value: (r) => r.rank_score,
      render: (r) => <Score value={r.rank_score} cut={r.board === 'main' ? 50 : null} title={reason(r)} /> },
    { key: 'fired', label: 'Fired', title: 'trading sessions since the first signal', value: (r) => -r.first_signal_age_sessions,
      render: (r) => (r.first_signal_age_sessions === 0 ? 'today' : `${r.first_signal_age_sessions}d ago`) },
    { key: 'ret', label: 'Since', value: (r) => r.ret_since_signal,
      render: (r) => <span className={r.ret_since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.ret_since_signal)}</span> },
    { key: 'px', label: 'Close ₹', value: (r) => r.last_price, render: (r) => fmtNum(r.last_price, 1) },
    { key: 'tv', label: 'Traded a day', title: 'median daily traded value, ₹ crore: how much you can realistically buy',
      value: (r) => facts(r).tv, render: (r) => { const v = facts(r).tv; return v == null ? '–'
        : <span className={v < 0.1 ? 'neg' : ''}>{v < 1 ? `₹${Math.round(v * 100)} lakh` : `₹${fmtNum(v, 1)} cr`}</span>; } },
    { key: 'size', label: 'Size', title: 'share of a full position at this point of the market ladder',
      render: (r) => (r.ladder_action ? <Stage r={r} /> : <span className="mut">full</span>) },
    { key: 'why', label: 'Why', left: true, wrap: true, render: reason },
    { key: 'act', label: '', render: (r) => <button type="button" className="btn xs primary"
      onClick={(e) => { e.stopPropagation(); setEdit(r); }}>Decide</button> },
  ];

  const holdCols = [
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={setupOf(r)} onOpen={onOpen} /> },
    { key: 'ret', label: 'Return', value: (r) => r.position?.ret,
      render: (r) => <b className={r.position?.ret >= 0 ? 'pos' : 'neg'}>{signed(r.position?.ret)}</b> },
    { key: 'best', label: 'Best', title: 'highest close since you bought', value: (r) => r.position?.peak_ret, render: (r) => signed(r.position?.peak_ret) },
    { key: 'room', label: 'Room to stop', title: 'how far the close can fall before the 50% trailing stop', value: (r) => 1 - r.position?.stop_price / r.last_price,
      render: (r) => (r.position?.stop_price ? (r.position.stop_hit ? <Pill tone="red">stop hit</Pill>
        : fmtPct(1 - r.position.stop_price / r.last_price, 0)) : '–') },
    { key: 'size', label: 'Size', value: (r) => r.size_held, render: (r) => sizeLabel(r.size_held) },
  ];

  const waitCols = [
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={setupOf(r)} onOpen={onOpen} /> },
    { key: 'st', label: 'Status', value: (r) => r.status, render: (r) => <Pill tone={STATUS_PILL[r.status]}>{r.status.toLowerCase()}</Pill> },
    { key: 'ret', label: 'Since signal', value: (r) => r.ret_since_signal,
      render: (r) => <span className={r.ret_since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.ret_since_signal)}</span> },
    { key: 'on', label: 'Signal', value: (r) => (r.on_list_today ? 1 : 0), render: (r) => (r.on_list_today ? 'still on' : <span className="mut">ended</span>) },
  ];

  const nearCols = [
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.sub} onOpen={onOpen} /> },
    { key: 'scan', label: 'Scan', left: true, value: (r) => r.scan, render: (r) => r.scan },
    { key: 'needs', label: 'Still needs', left: true, wrap: true, render: (r) => <>{r.needs}{r.skip && <> <Pill tone="red">skip</Pill> {r.skip.join('. ')}</>}</> },
    { key: 'gap', label: 'Distance', title: 'rise to the breakout level, or points of 6-month rank', value: (r) => -r.gap,
      render: (r) => (r.scan === 'Next Bull' ? (r.gap ? `${Math.round(r.gap * 100)} pts` : '–') : signed(r.gap, 1)) },
    { key: 'score', label: 'Score', value: (r) => r.score, render: (r) => <Score value={r.score} cut={r.cut} /> },
  ];

  return (
    <div>
      <PageHead title="Today" sub={`Everything the scans found at the close of ${ledger.as_of}, in buying order.`} />
      <MarketBar phase={nb?.regime?.phase || ipo?.clock?.phase} ladder={ledger.ladder}>
        {track && <div className="market-chart"><span className="label">Stocks above their 200-day average, 1 year</span>
          <BreadthLine data={track} sessions={252} height={190} /></div>}
      </MarketBar>
      <StartAlert ladder={ledger.ladder} onOpen={() => goTab('start')} />

      {stops.length > 0 && <div className="alert bad"><b>Trailing stop hit:</b>
        {stops.map((r) => <button key={r.id} type="button" className="btn xs" onClick={() => setEdit(r)}>{r.symbol} (stop ₹{fmtNum(r.position.stop_price, 1)})</button>)}</div>}
      {problems.length > 0 && <div className="alert"><b>{problems.length} data {problems.length === 1 ? 'check needs' : 'checks need'} attention.</b>
        <span>Some stocks may be missing or mispriced until you run <code>python daily.py</code>.</span>
        <button type="button" className="btn xs" onClick={jump('data-health')}>See checks</button></div>}

      <div className="grid cards" style={{ marginTop: 12 }}>
        <Stat label="Must buys" value={must.length} tone={must.length ? 'pos' : ''} note="open now" onClick={() => goTab('must')} />
        <Stat label="New signals" value={fresh.length} note="under 5 sessions old, SME up to 10" onClick={jump('new-signals')} />
        <Stat label="Waiting on you" value={waiting.length} note="marked wait or researching" onClick={jump('waiting')} />
        <Stat label="Free slots" value={`${fmtNum(free, 2).replace(/\.?0+$/, '') || 0} of ${ledger.slots}`} note={`${held.length} stocks held`} onClick={jump('holdings')} />
        <Stat label="Stops hit" value={stops.length} tone={stops.length ? 'neg' : ''} note="50% below the highest close" />
        <Stat label="Nifty 500, 1 month" value={signed(n500.ret_1m, 1)} tone={n500.ret_1m >= 0 ? 'pos' : 'neg'} note={bundle && bundle.as_of < ledger.as_of ? `only to ${bundle.as_of}` : `3 months ${signed(n500.ret_3m, 1)}`} onClick={() => goTab('overview')} />
      </div>

      <Section title="Must buy" note="The strongest Next Bull signals. Of those from 2016-24, 49% tripled within two years, against 32% of the other signals. Not yet proven on new companies."
        side={<button type="button" className="btn" onClick={() => goTab('must')}>Record and watchlist</button>}>
        <DataTable rows={must} rowKey={(r) => r.id} onRow={setEdit} columns={mustColumns({ onOpen, onDecide: setEdit, more: [sizeColumn,
          { key: 'why', label: 'Why', left: true, wrap: true, render: (r) => r.must_why }] })}
          none={<><b>No must buy is open today.</b>{lastMust && ` The last one was ${lastMust.symbol} on ${lastMust.first_date} (${signed(lastMust.ret_since_signal)} since${lastMust.status === 'BOUGHT' ? ', you hold it' : ''}).`} They come in bursts once the market has recovered. Most months have none.</>} />
      </Section>

      <Section id="new-signals" title="New signals" note={free <= 0
        ? 'All slots are in use. In the tests a new stock was only bought when a slot came free, so treat this as the waiting line.'
        : 'Best first: by setup, then by score. Most signals fail; a few big winners carry the result, so keep positions small.'}
        side={<button type="button" className="btn" onClick={() => goTab('ledger')}>Open the ledger</button>}>
        <DataTable columns={signalCols} rows={fresh} rowKey={(r) => r.id} onRow={setEdit} limit={12} none="No new signals today. That is a normal result." />
      </Section>

      <div className="two-up">
        <Section id="holdings" title="What you hold"><DataTable columns={holdCols} rows={held} rowKey={(r) => r.id} onRow={setEdit} limit={8} none="Nothing marked as bought yet." /></Section>
        <Section id="waiting" title="Waiting on your decision"><DataTable columns={waitCols} rows={waiting} rowKey={(r) => r.id} onRow={setEdit} limit={8} none="Nothing is waiting." /></Section>
      </div>

      <Section title="Close to a signal" note="Not buys yet. These need one more thing to happen.">
        <DataTable columns={nearCols} rows={near} rowKey={(r) => r.scan + r.symbol} onRow={(r) => onOpen(r.symbol)} limit={20} none="Nothing is close today." />
      </Section>

      <div className="two-up">
        {groups.length > 0 && <Section title="Strongest industries" note="Average 6-month strength rank of the stocks in each industry. Past winners usually came from strong groups.">
          <div className="panel"><Bars rows={groups.map((g) => ({ name: g.name, value: g.rs, note: `${g.leaders} of ${g.n} in the top 10%`, title: `${g.sector}: ${g.n} stocks, median 3-month return ${signed(g.ret3m)}` }))} /></div>
        </Section>}
        {second.length > 0 && <Section title="Second list" note="Weaker setups. In tests they hurt a 20-stock book when they took slots from the main ones, so they are only for slots you cannot fill.">
          <DataTable columns={[holdCols[0], signalCols[3], signalCols[4], signalCols[5], signalCols[7]]} rows={second} rowKey={(r) => r.id} onRow={setEdit} limit={6} />
        </Section>}
      </div>

      {health && !health.error && <Section id="data-health" title="Data health" note={`Checked against prices to ${health.as_of}.`}><HealthList health={health} /></Section>}

      {edit && <DecideModal row={edit} asOf={ledger[`${edit.board}_as_of`] || ledger.as_of} onClose={() => setEdit(null)}
        onSaved={(d) => { setLedger(d); setEdit(null); }} />}
    </div>
  );
}
