import React, { useEffect, useState } from 'react';
import { fetchLedger, saveLedgerSettings, fmtNum } from '../api.js';
import { isSkip } from '../chart/known.js';
import { DossierModal } from './NextBullWatch.jsx';
import {
  Base, DecideModal, LedgerGrade, OnList, STATUS_PILL, Stage, Tags, signed, sizeLabel,
} from '../components/LedgerDecide.jsx';
import { DataTable, Fold, PageHead, Pill, Score, Section, Seg, Stat, Sym } from '../components/ui.jsx';

const VIEWS = [
  ['queue', 'Queue', (r) => r.in_queue],
  ['must', 'Must buy', (r) => r.must_buy],
  ['holdings', 'Holdings', (r) => r.status === 'BOUGHT'],
  ['wait', 'Wait', (r) => r.status === 'WAIT'],
  ['researching', 'Researching', (r) => r.status === 'RESEARCHING'],
  ['topup', 'Top up', (r) => r.in_topup],
  ['second', 'Second list', (r) => r.second_list && r.live],
  ['passed', 'Passed', (r) => r.status === 'PASSED'],
  ['exited', 'Exited', (r) => r.status === 'EXITED'],
  ['expired', 'Expired', (r) => r.shown_status === 'EXPIRED'],
  ['all', 'All', () => true],
];
const SOURCES = [['any', 'Every scan'], ['main', 'Next Bull'], ['ipo', 'IPO'], ['sme', 'SME'], ['bear', 'Bear reversal']];
const NOTE = {
  queue: 'In buying order: must buy, SME IPO, Next Bull A+ then A, SME breakout, main-board IPO, bear reversal. Within each, stocks still on their scan first, then best score.',
  must: 'Every must buy of the last year, newest first. A new one stays in the queue for 20 sessions.',
  topup: 'The market has climbed a rung since these fired. Holdings to top up come first.',
  second: 'Weaker setups (hot SME listings, later SME bases, stocks that just left the SME board). For slots the main setups cannot fill.',
  holdings: 'Sell on a close at or under the stop: 50% below the highest close since you bought.',
};

/** Every setup in buying order with its record, from signal_ledger.py. */
function Rules({ rules, ladder }) {
  const rows = [
    rules.must && { p: 0, k: 'Must buy', t: rules.must.main, e: '2016-24: 49% of 74 tripled, against 32% of the other signals; not yet proven on new companies' },
    rules.must?.above && { p: 6, k: 'Next Bull above ₹200', t: `${rules.must.above}; own group on the Must Buy page, never queued`, e: '2016-24: 9% of 65 reached 5x, against 15% of the cheaper ones' },
    ...Object.entries(rules.ipo || {}).map(([k, v]) => ({ p: v.priority, k: `IPO ${k}`, t: v.group, e: v.hit2x })),
    ...Object.entries(rules.priority || {}).map(([k, v]) => ({ p: Number(k), k: 'Next Bull', t: v.group, e: v.evidence })),
    rules.sme && { p: rules.sme.priority, k: 'SME', t: rules.sme.group, e: rules.sme.hit2x },
    rules.migrant && { p: rules.migrant.priority, k: 'SME, moved up', t: rules.migrant.group, e: rules.migrant.hit2x },
  ].filter(Boolean).map((r) => ({ ...r, second: /^IPO [HR]$|moved up/.test(r.k) }))
    .sort((a, b) => a.p - b.p || b.second - a.second);
  const z = ladder?.sizes;
  return (
    <>
      <div className="table-wrap"><table>
        <thead><tr><th>Order</th><th className="left">Setup</th><th className="left">Rule</th><th className="left">Record</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.k + r.p} className="static"><td><b>{r.second ? '2nd' : /above/.test(r.k) ? '₹200+' : r.p === 0 ? 'Must' : r.p === 7 ? 'Skip' : `P${r.p}`}</b></td><td className="left">{r.k}</td>
            <td className="left wrap">{r.t}</td><td className="left wrap">{r.e}</td></tr>))}</tbody>
      </table></div>
      <ul style={{ marginTop: 12 }}>
        {rules.must && <li>Must buys stay in the queue for {rules.must.open_sessions} sessions: bought that late, they did as well in the tests.</li>}
        <li>P1 to P{rules.queue_max_priority} enter the queue while under {rules.queue_signal_age} sessions old; SME breakouts stay for {rules.sme_queue_age ?? 10} sessions, as on the SME page. Wait and researching stay until you decide.</li>
        {z && <li>Next Bull and SME buys follow the market ladder: washout {sizeLabel(z.WASHOUT)}, attempt {sizeLabel(z.ATTEMPT)}, prove it {sizeLabel(z['PROVE IT'])},
          confirmed {sizeLabel(z.CONFIRMED)} of a position. Top-ups stay open for {ladder.carry_sessions} sessions. IPO buys are full size.</li>}
        <li>Bear-reversal breakouts (BR) come from their own page and rules.</li>
        <li>A signal expires {rules.live} sessions after it leaves its scan if you never decided on it.</li>
        <li>Prices are as quoted that day. Returns and stops are adjusted for splits.</li>
      </ul>
    </>
  );
}

export default function SignalLedger({ onOpen }) {
  const [data, setData] = useState(null);
  const [view, setView] = useState('queue');
  const [source, setSource] = useState('any');
  const [edit, setEdit] = useState(null);
  const [dossier, setDossier] = useState(null);
  const [slots, setSlots] = useState('');
  const [slotErr, setSlotErr] = useState(null);

  const load = () => fetchLedger().then((d) => { setData(d); if (!d.error) setSlots(String(d.slots)); });
  useEffect(() => { load(); }, []);

  if (!data) return <div className="loading">Loading the ledger…</div>;
  if (data.error) return <div className="panel">{data.error}</div>;

  const c = data.counts;
  const bySource = data.rows.filter((r) => source === 'any' || r.board === source);
  const listed = bySource.filter(VIEWS.find(([id]) => id === view)[2]);
  // top-ups: holdings first, then by priority, names still on today's list, newest signal first
  const rows = view === 'must' ? [...listed].sort((a, b) => b.first_date.localeCompare(a.first_date)) : view !== 'topup' ? listed : [...listed].sort((a, b) =>
    (a.ladder_action === 'TOP UP' ? 0 : 1) - (b.ladder_action === 'TOP UP' ? 0 : 1)
    || a.priority - b.priority || Number(b.on_list_today) - Number(a.on_list_today)
    || b.first_date.localeCompare(a.first_date));
  const alerts = data.rows.filter((r) => r.status === 'BOUGHT' && r.position?.stop_hit);
  const showPos = view === 'holdings' || view === 'exited';

  const saveSlots = async (e) => {
    e.preventDefault();
    const res = await saveLedgerSettings({ slots: Number(slots) });
    if (res.error) setSlotErr(res.error); else { setSlotErr(null); setData(res); }
  };

  const all = [
    { key: 'n', label: '#', render: (r, i) => <span className="mut">{r.queue_rank && view === 'queue' && source === 'any' ? r.queue_rank : i + 1}</span> },
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.industry || r.sector || r.source_label} onOpen={onOpen}><Tags r={r} /></Sym> },
    { key: 'pri', label: 'Order', title: 'buying order: must buys, then P1 to P6; 2nd = second list; ₹200+ = Next Bull above ₹200, never queued; BR = bear reversal; Skip = failed a safety check, do not buy', value: (r) => -r.priority,
      render: (r) => <>{!isSkip(r) && <b>{r.priority_label || `P${r.priority}`} </b>}<LedgerGrade r={r} /></> },
    { key: 'score', label: 'Score', title: 'the scan\'s own score; only Next Bull has a pass mark (50)', value: (r) => r.rank_score,
      render: (r) => <Score value={r.rank_score} cut={r.board === 'main' ? 50 : null} title={r.leader_note} /> },
    { key: 'first', label: 'First signal', value: (r) => r.first_date, render: (r) => <span title={`${r.first_signal_age_sessions} sessions ago`}>{r.first_date} <span className="mut">₹{fmtNum(r.first_price, 1)}</span><Base r={r} line /></span> },
    { key: 'on', label: 'Now', title: 'still on its scan today, or sessions since it left', value: (r) => (r.on_list_today ? 0 : -r.sessions_since_last), render: (r) => <OnList r={r} /> },
    { key: 'ret', label: 'Since signal', value: (r) => r.ret_since_signal, render: (r) => <span className={r.ret_since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.ret_since_signal)}</span> },
    { key: 'st', label: 'Status', value: (r) => r.shown_status, render: (r) => <Pill tone={STATUS_PILL[r.shown_status]}>{r.shown_status.toLowerCase()}</Pill> },
    { key: 'size', label: 'Size', title: 'share of a full position from the market ladder', render: (r) => <Stage r={r} /> },
    showPos && { key: 'buy', label: 'Bought', value: (r) => r.buy_date, render: (r) => (r.buy_price != null ? <>{r.buy_date} <span className="mut">₹{fmtNum(r.buy_price, 1)}</span></> : '–') },
    showPos && { key: 'pr', label: 'Return', value: (r) => r.position?.ret, render: (r) => <b className={r.position?.ret >= 0 ? 'pos' : 'neg'}>{signed(r.position?.ret, 1)}</b> },
    showPos && { key: 'stop', label: 'Stop ₹', title: 'sell if a close falls to this', value: (r) => r.position?.stop_price,
      render: (r) => (r.status === 'BOUGHT' ? <>{fmtNum(r.position?.stop_price, 1)}{r.position?.stop_hit && <> <Pill tone="red">stop hit</Pill></>}</> : '–') },
    { key: 'act', label: '', render: (r) => (
      <div className="cell-actions" onClick={(e) => e.stopPropagation()}>
        {!showPos && r.on_list_today && r.board === 'main' && <button type="button" className="btn xs" onClick={() => setDossier(r.symbol)}
          title="signal facts and a research checklist (no AI)">Dossier</button>}
        <button type="button" className="btn xs primary" onClick={() => setEdit(r)}>Decide</button>
      </div>) },
  ].filter(Boolean);
  // what you own: the money first, next to the name, where the fixed button column cannot cover it
  const columns = showPos ? ['n', 'sym', 'pr', 'stop', 'buy', 'size', 'first', 'ret', 'on', 'pri', 'score', 'act'].map((k) => all.find((x) => x.key === k)) : all;

  return (
    <div>
      <PageHead title="Ledger" sub={`Every signal of the last year, your decision on each, and the stop on what you hold. Prices to ${data.as_of}. Saved on this computer only.`} />
      <div className="grid cards">
        <Stat label="Queue" value={c.queue} note="new, wait and researching" onClick={() => setView('queue')} />
        <Stat label="Holdings" value={data.used} note={`${fmtNum(data.used_size ?? data.used, 2).replace(/\.?0+$/, '')} of ${data.slots} slots used`} onClick={() => setView('holdings')} />
        <Stat label="Top up" value={c.topup} tone={c.topup ? 'pos' : ''} note="the market climbed a rung" onClick={() => setView('topup')} />
        <Stat label="Stops hit" value={c.stop_alerts} tone={c.stop_alerts ? 'neg' : ''} note="holdings at their stop" onClick={() => setView('holdings')} />
        <form className="card stat" onSubmit={saveSlots}><label className="label" htmlFor="slots">Slots in the book</label>
          <span className="value" style={{ display: 'flex', gap: 8 }}><input id="slots" className="slot-input" type="number" min="1" max="500" value={slots} onChange={(e) => setSlots(e.target.value)} />
            <button type="submit" className="btn xs">Save</button></span>{slotErr && <span className="note neg">{slotErr}</span>}</form>
      </div>
      {alerts.length > 0 && <div className="alert bad"><b>Trailing stop hit:</b>
        {alerts.map((r) => <button key={r.id} type="button" className="btn xs" onClick={() => setEdit(r)}>{r.symbol} (stop ₹{fmtNum(r.position.stop_price, 1)})</button>)}</div>}

      <Section title={VIEWS.find(([id]) => id === view)[1]} note={NOTE[view]} side={
        <Seg label="Scan" value={source} onChange={setSource} options={SOURCES} />}>
        <div style={{ marginBottom: 10 }}><Seg label="Which signals" value={view} onChange={setView} options={VIEWS.map(([id, label, f]) => [id, label, bySource.filter(f).length])} /></div>
        <DataTable key={view + source} columns={columns} rows={rows} rowKey={(r) => r.id} onRow={setEdit} limit={40} none="Nothing here yet." />
      </Section>

      <Section title="Background"><Fold title="Buying order, the rules and their record"><Rules rules={data.rules} ladder={data.ladder} /></Fold></Section>

      {edit && <DecideModal row={edit} asOf={data.as_of} onClose={() => setEdit(null)}
        onSaved={(d) => { setData(d); setEdit(null); }} />}
      {dossier && <DossierModal symbol={dossier} onClose={() => setDossier(null)}
        onOpenChart={(x) => { setDossier(null); onOpen(x); }} />}
    </div>
  );
}
