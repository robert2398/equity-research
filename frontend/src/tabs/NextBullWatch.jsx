import React, { useEffect, useState } from 'react';
import {
  fetchNextBullWatch, fetchDossier, fetchLedger, requestAiNote, requestAiBrief, fmtPct, fmtNum,
} from '../api.js';
import { skipReasons } from '../chart/known.js';
import { DecideModal, LedgerButton, MustTag, SizePill, ledgerEpisode, sizeLabel } from '../components/LedgerDecide.jsx';
import { DataTable, Fold, MarketBar, PageHead, Pill, Score, Section, Stat, Sym } from '../components/ui.jsx';

const RISK_PILL = { high: 'red', medium: 'amber', low: 'green' };
const FRESH_DAYS = 3;

const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return u; } };

/** Compact per-row AI button: opens the research pop-up, never calls the model by itself. */
function AiButton({ note, busy, onClick }) {
  if (busy) return <span className="small">researching…</span>;
  if (note && !note.error) {
    return (
      <button type="button" className={`btn xs pill ${RISK_PILL[note.risk] || 'grey'}`}
        style={{ border: 'none' }} onClick={onClick} title="open AI research note">
        {note.risk || 'note'} risk · view
      </button>
    );
  }
  return <button type="button" className="btn xs ghost" onClick={onClick}
    title="open AI research (nothing is spent until you choose Quick or Deep)">AI</button>;
}

/** Pop-up with the stock's signal facts and its AI note. Model calls only from its buttons. */
function ResearchModal({ row, note, busy, meta, isSignal, onRun, onClose, onOpenChart }) {
  const [confirmDeep, setConfirmDeep] = useState(false);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  useEffect(() => { setConfirmDeep(false); }, [row.symbol]);

  const quickCost = meta?.cost_hint || '~$0.03';
  const deepCost = meta?.deep_cost_hint || '~$0.70';
  const hasNote = note && !note.error;
  const run = (opts) => { setConfirmDeep(false); onRun(row.symbol, opts); };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="title">
              {row.symbol}{' '}
              {isSignal
                ? <Pill tone={ACTION_TONE[row.action] || 'green'} title={row.action_why}>signal{row.action ? `: ${row.action.toLowerCase()}` : ''}</Pill>
                : <span className="pill amber">WARMING · watch only</span>}
            </div>
            <div className="subtitle">
              {hasNote && note.company ? `${note.company} · ${note.sector}` : 'NSE · next-bull watch'}
            </div>
          </div>
          <button type="button" className="btn ghost" onClick={onClose} aria-label="close">✕</button>
        </div>

        <div className="modal-body">
          <div className="facts">
            <div className="fact"><div className="k">Close</div><div className="v">₹{fmtNum(row.close, 1)}</div></div>
            <div className="fact"><div className="k">Market cap</div>
              <div className="v">{row.mcap_cr != null ? `₹${fmtNum(row.mcap_cr, 0)}cr` : '–'}</div></div>
            <div className="fact"><div className="k">RS 6m / 12m</div>
              <div className="v">{fmtNum(row.rs126, 0)} / {fmtNum(row.rs252, 0)}</div></div>
            <div className="fact"><div className="k">Turnover accel</div>
              <div className="v">{fmtNum(row.turnover_accel, 1)}x</div></div>
            <div className="fact"><div className="k">Turnover</div><div className="v">₹{fmtNum(row.turnover_cr, 1)}cr</div></div>
            <div className="fact"><div className="k">6M return</div>
              <div className={`v ${row.ret6m >= 0 ? 'pos' : 'neg'}`}>{fmtPct(row.ret6m, 0)}</div></div>
            <div className="fact"><div className="k">Off 3y high</div><div className="v neg">{fmtPct(row.dd3y, 0)}</div></div>
            {isSignal && <div className="fact"><div className="k">Signal age</div>
              <div className="v">{row.days_on} sessions</div></div>}
          </div>

          {busy && (
            <div className="empty-ai">
              {busy === 'deep' ? 'Deep research running — the model runs several searches (1-3 min)…'
                : 'Researching recent news and filings (30-60s)…'}
            </div>
          )}

          {!busy && note?.error && <div className="empty-ai neg">{note.error}</div>}

          {!busy && !hasNote && !note?.error && (
            <div className="empty-ai">
              No AI research yet for {row.symbol}. Nothing is spent until you choose below.
              <div className="small" style={{ marginTop: 6 }}>
                Quick ({quickCost}): 5 web results — recent results, filings, news. ·
                Deep ({deepCost}): the model runs its own searches and checks ASM/GSM surveillance,
                promoter pledges, SEBI orders, auditor exits and dilution explicitly.
              </div>
            </div>
          )}

          {!busy && hasNote && (
            <>
              <div className="note-sec">
                <h3>
                  Summary{' '}
                  {note.risk && <span className={`pill ${RISK_PILL[note.risk] || 'grey'}`}>{note.risk} risk</span>}{' '}
                  <span className={`pill ${note.depth === 'deep' ? 'hi' : 'grey'}`}>{note.depth || 'quick'}</span>
                </h3>
                <div className="summary">{note.summary}</div>
              </div>
              {!!note.red_flags?.length && (
                <div className="note-sec flags"><h3>Red flags</h3>
                  <ul>{note.red_flags.map((t) => <li key={t}>{t}</li>)}</ul></div>
              )}
              {!!note.catalysts?.length && (
                <div className="note-sec cats"><h3>Catalysts</h3>
                  <ul>{note.catalysts.map((t) => <li key={t}>{t}</li>)}</ul></div>
              )}
              {!!note.sources?.length && (
                <div className="note-sec sources"><h3>Sources</h3>
                  <ul>{note.sources.map((u) => (
                    <li key={u}><a href={u} target="_blank" rel="noreferrer noopener">{host(u)}</a>
                      <span className="small"> {u.length > 70 ? `${u.slice(0, 70)}…` : u}</span></li>
                  ))}</ul></div>
              )}
            </>
          )}
        </div>

        <div className="modal-foot">
          <div className="small">
            {hasNote ? <>
              {note.as_of}{note.cached ? ' · cached' : ''}
              {note.usage?.cost != null ? ` · cost $${Number(note.usage.cost).toFixed(3)}` : ''}
              {meta?.model ? ` · ${meta.model}` : ''}
            </> : 'AI notes are advisory — they never change the rule-based list'}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => onOpenChart(row.symbol)}>Open chart</button>
            {confirmDeep ? (
              <>
                <span className="small" style={{ alignSelf: 'center' }}>Spend {deepCost}?</span>
                <button type="button" className="btn warn" disabled={!!busy}
                  onClick={() => run({ deep: true, refresh: true })}>Yes, run deep</button>
                <button type="button" className="btn ghost" onClick={() => setConfirmDeep(false)}>Cancel</button>
              </>
            ) : (
              <>
                {!hasNote && (
                  <button type="button" className="btn primary" disabled={!!busy}
                    onClick={() => run({})}>Quick research {quickCost}</button>
                )}
                {hasNote && (
                  <button type="button" className="btn" disabled={!!busy}
                    onClick={() => (note.depth === 'deep' ? setConfirmDeep(true) : run({ refresh: true }))}>
                    Refresh {note.depth === 'deep' ? deepCost : quickCost}
                  </button>
                )}
                {(!hasNote || note.depth !== 'deep') && (
                  <button type="button" className="btn warn" disabled={!!busy}
                    onClick={() => setConfirmDeep(true)}>Deep research {deepCost}</button>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function AiBrief({ initial, enabled }) {
  const [b, setB] = useState(initial || null);
  const [busy, setBusy] = useState(false);
  if (!enabled) return null;
  const run = async (refresh) => { setBusy(true); setB(await requestAiBrief(refresh)); setBusy(false); };
  return (
    <div className="panel" style={{ marginTop: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ margin: 0 }}>AI market brief</h2>
        {!busy && (!b || b.error) && (
          <button type="button" className="btn" onClick={() => run(false)}>Generate brief (1 call)</button>
        )}
        {!busy && b && !b.error && (
          <button type="button" className="btn ghost" onClick={() => run(true)}>refresh</button>
        )}
      </div>
      {busy && <div className="small" style={{ marginTop: 8 }}>researching… (30-90s)</div>}
      {!busy && b?.error && <div className="small neg" style={{ marginTop: 8 }}>{b.error}</div>}
      {!busy && !b && <div className="small" style={{ marginTop: 6 }}>
        what is driving small/mid-cap breadth now, and what would confirm or break a recovery</div>}
      {!busy && b && !b.error && (
        <div style={{ marginTop: 8 }}>
          <div className="summary">{b.summary}</div>
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', marginTop: 4 }}>
            {!!b.drivers?.length && <div className="note-sec"><h3>Drivers</h3>
              <ul>{b.drivers.map((t) => <li key={t}>{t}</li>)}</ul></div>}
            {!!b.watch_for?.length && <div className="note-sec"><h3>Watch for</h3>
              <ul>{b.watch_for.map((t) => <li key={t}>{t}</li>)}</ul></div>}
          </div>
          <div className="small sources" style={{ marginTop: 6 }}>
            {b.sources?.slice(0, 4).map((u) => (
              <a key={u} href={u} target="_blank" rel="noreferrer noopener" style={{ marginRight: 10 }}>{host(u)}</a>))}
            {b.as_of}{b.cached ? ' · cached' : ''}
          </div>
        </div>
      )}
    </div>
  );
}

/** Checklist with per-stock ticks remembered in this browser (convenience only). */
function Checklist({ symbol, sections }) {
  const key = `dossier-checks:${symbol}`;
  const [done, setDone] = useState(() => {
    try { return JSON.parse(localStorage.getItem(key) || '{}'); } catch { return {}; }
  });
  const toggle = (id) => {
    const next = { ...done, [id]: !done[id] };
    setDone(next);
    try { localStorage.setItem(key, JSON.stringify(next)); } catch { /* storage unavailable */ }
  };
  const isList = (s) => s.title.startsWith('Kill') || s.title.startsWith('Where');
  const total = sections.filter((s) => !isList(s)).reduce((n, s) => n + s.items.length, 0);
  const ticked = Object.values(done).filter(Boolean).length;
  return (
    <div>
      <div className="small" style={{ marginBottom: 6 }}>{ticked} of {total} checked · ticks are saved in this browser</div>
      {sections.map((s, si) => {
        const kill = s.title.startsWith('Kill');
        return (
          <div key={s.title} className={`note-sec ${kill ? 'flags' : ''}`}>
            <h3>{s.title}</h3>
            {isList(s) ? (
              <ul>{s.items.map((it) => <li key={it}>{it}</li>)}</ul>
            ) : (
              <div>
                {s.items.map((it, ii) => {
                  const id = `${si}-${ii}`;
                  return (
                    <label key={id} className="check">
                      <input type="checkbox" checked={!!done[id]} onChange={() => toggle(id)} />
                      <span className={done[id] ? 'mut' : ''}>{it}</span>
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Research dossier: everything behind the signal + what to research next. No LLM. */
export function DossierModal({ symbol, onClose, onOpenChart }) {
  const [d, setD] = useState(null);
  const [copied, setCopied] = useState('');
  useEffect(() => { setD(null); fetchDossier(symbol).then(setD); }, [symbol]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const copy = async (text, what) => {
    try { await navigator.clipboard.writeText(text); setCopied(what); } catch { setCopied('copy blocked'); }
    setTimeout(() => setCopied(''), 1800);
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([d.markdown], { type: 'text/markdown' }));
    const a = document.createElement('a');
    a.href = url; a.download = `${symbol}_dossier_${d.facts.screen_date}.md`; a.click();
    URL.revokeObjectURL(url);
  };

  const fx = d?.facts;
  const p = fx?.price;
  const v = fx?.volume;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal wide" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <div className="title">
              {symbol} — research dossier{' '}
              {d && !d.error && (d.kind === 'SIGNAL'
                ? <Pill tone={ACTION_TONE[d.action] || 'green'} title={d.action_why}>signal{d.action ? `: ${d.action.toLowerCase()}` : ''}</Pill>
                : <span className="pill amber">WARMING · watch only</span>)}
            </div>
            <div className="subtitle">
              {fx ? `screen date ${fx.screen_date} · market filter ${d.regime.phase.toLowerCase()} · built from price/volume data, no AI`
                : 'loading…'}
            </div>
          </div>
          <button type="button" className="btn ghost" onClick={onClose} aria-label="close">✕</button>
        </div>

        {d?.error && <div className="modal-body"><div className="empty-ai neg">{d.error}</div></div>}

        {fx && (
          <div className="modal-body">
            <div className="note-sec" style={{ marginTop: 0 }}>
              <h3>Why the rules flagged it</h3>
              <table className="plain">
                <tbody>
                  {fx.signal_checks.map((c) => (
                    <tr key={c.rule}>
                      <td>{c.pass ? <span className="pos">✓</span> : <span className="neg">✗</span>}</td>
                      <td><b>{c.rule}</b></td>
                      <td>{c.value}</td>
                      <td className="small">{c.why}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="small" style={{ marginTop: 6 }}>
                Eligibility: {fx.eligibility.map((e) => `${e.pass ? '✓' : '✗'} ${e.rule} (${e.value})`).join(' · ')}
              </div>
              {fx.size?.mcap_cr != null && (
                <div className="small" style={{ marginTop: 4 }}>
                  Market cap <b>₹{fmtNum(fx.size.mcap_cr, 0)}cr</b>
                  {fx.size.small ? ' — inside the small-cap layer (≤ ₹1,000cr)' : ''} · {fx.size.note}
                </div>)}
              <div className="small" style={{ marginTop: 4 }}>
                Signal held <b>{fx.signal_history.age_sessions}</b> sessions
                {fx.signal_history.streak_start ? ` (since ${fx.signal_history.streak_start})` : ''} ·
                switched on {fx.signal_history.streaks_last_year} time(s) in the last year
              </div>
            </div>

            <div className="note-sec">
              <h3>Price context</h3>
              <div className="facts">
                <div className="fact"><div className="k">Close</div><div className="v">₹{fmtNum(p.close, 1)}</div></div>
                <div className="fact"><div className="k">52w high</div><div className="v">₹{fmtNum(p.hi52, 1)}</div>
                  <div className="small">{p.hi52_date} · {fmtPct(p.off_hi52, 0)}</div></div>
                <div className="fact"><div className="k">52w low</div><div className="v">₹{fmtNum(p.lo52, 1)}</div>
                  <div className="small">{p.lo52_date} · {fmtPct(p.off_lo52, 0)}</div></div>
                <div className="fact"><div className="k">Off 3y high</div><div className="v neg">{fmtPct(p.dd3y, 0)}</div>
                  <div className="small">high on {p.hi3y_date}</div></div>
                <div className="fact"><div className="k">vs 50-DMA</div>
                  <div className={`v ${p.vs_ma50 >= 0 ? 'pos' : 'neg'}`}>{fmtPct(p.vs_ma50, 0)}</div></div>
                <div className="fact"><div className="k">vs 200-DMA</div>
                  <div className={`v ${p.vs_ma200 >= 0 ? 'pos' : 'neg'}`}>{fmtPct(p.vs_ma200, 0)}</div>
                  <div className="small">200-DMA {p.ma200_rising ? 'rising' : 'falling'}</div></div>
              </div>
              <div className="small" style={{ marginTop: 6 }}>
                Returns: {Object.entries(p.returns).map(([k, x]) => `${k} ${fmtPct(x, 0)}`).join(' · ')}
              </div>
            </div>

            <div className="note-sec">
              <h3>Volume &amp; demand</h3>
              <div className="facts">
                <div className="fact"><div className="k">Turnover 20d</div><div className="v">₹{fmtNum(v.turnover_20d_cr, 1)}cr</div>
                  <div className="small">vs ₹{fmtNum(v.turnover_base_cr, 1)}cr prior 120d</div></div>
                <div className="fact"><div className="k">Acceleration</div><div className="v">{fmtNum(v.accel, 1)}x</div></div>
                <div className="fact"><div className="k">Biggest day</div><div className="v">{fmtPct(v.max_day_share_20d, 0)}</div>
                  <div className="small">of 20-day turnover</div></div>
                <div className="fact"><div className="k">Delivery %</div><div className="v">{fmtNum(v.delivery_20d, 0)}%</div>
                  <div className="small">vs {fmtNum(v.delivery_base, 0)}% before</div></div>
              </div>
              {!!v.thrust_days_63d.length && (
                <div className="small" style={{ marginTop: 6 }}>
                  Volume-thrust days (≥2x turnover, +5%, above 20-DMA):{' '}
                  {v.thrust_days_63d.map((t) => `${t.date} ${fmtPct(t.move, 0)} on ${t.turnover_x}x`).join(' · ')}
                </div>
              )}
            </div>

            <div className="note-sec flags">
              <h3>Watch-outs from the data</h3>
              {fx.watch_outs.length
                ? <ul>{fx.watch_outs.map((w) => <li key={w}>{w}</li>)}</ul>
                : <div className="small">none triggered</div>}
            </div>

            {!!d.backtest.length && (
              <div className="note-sec">
                <h3>How this rule has done historically</h3>
                <ul>{d.backtest.map((x) => <li key={x} className="small">{x}</li>)}</ul>
              </div>
            )}

            <div className="note-sec">
              <h3>Research checklist</h3>
              <Checklist symbol={symbol} sections={d.checklist} />
            </div>

            <div className="note-sec">
              <h3>
                Prompt for your own research agent{' '}
                <button type="button" className="btn xs" onClick={() => copy(d.agent_prompt, 'prompt copied')}>copy</button>
              </h3>
              <div className="prompt-box">{d.agent_prompt}</div>
            </div>
          </div>
        )}

        <div className="modal-foot">
          <div className="small">{copied || 'no AI used · research list, not advice'}</div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button type="button" className="btn" onClick={() => onOpenChart(symbol)}>Open chart</button>
            {d && !d.error && <>
              <button type="button" className="btn" onClick={() => copy(d.markdown, 'markdown copied')}>Copy as Markdown</button>
              <button type="button" className="btn primary" onClick={download}>Download .md</button>
            </>}
          </div>
        </div>
      </div>
    </div>
  );
}

const ACTION_TONE = { BUY: 'green', WAIT: 'amber', SKIP: 'grey' };

/** Signals, warming names and the above-200 watchlist share these columns. */
function columnsFor({ kind, marked, onOpen, aiMeta, notes, busy, onAi, onDossier, ledgerOf, onLedger }) {
  const isSignal = kind === 'signal';
  return [
    isSignal && { key: 'action', label: 'Rule says', title: 'what the rules say today, and the grade: A+ and A pass every check, B waits for the market clock, X has a hard veto', left: true, value: (r) => ({ BUY: 0, WAIT: 1, SKIP: 2 }[r.action] ?? 3),
      render: (r) => (r.action ? <span title={r.action_why}><Pill tone={ACTION_TONE[r.action]}>{r.action.toLowerCase()}</Pill>
        {' '}<GradePill r={r} />{r.action === 'BUY' && <> <SizePill r={r} /></>}</span> : <GradePill r={r} />) },
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => (
      <Sym symbol={r.symbol} sub={r.broad_industry} onOpen={onOpen}
        title={r.mcap_cr != null ? `${r.broad_industry || ''}: market cap ₹${Math.round(r.mcap_cr).toLocaleString('en-IN')} cr, ${fmtPct(r.dd3y, 0)} from the 3-year high` : undefined}>
        {isSignal && ledgerOf && <MustTag r={ledgerOf(r.symbol)} />}
        {isSignal && r.days_on <= FRESH_DAYS && <Pill tone="green" title="fired in the last 3 sessions">new</Pill>}
        {r.small && <Pill title="market cap up to ₹1,000 cr">small</Pill>}
        {!!r.warnings?.length && <Pill tone="amber" title={r.warnings.join(' · ')}>!</Pill>}</Sym>) },
    !isSignal && { key: 'grade', label: 'Grade', title: 'A+ and A pass every check; B waits for the market clock; X has a hard veto',
      value: (r) => -['A+', 'A', 'B', 'X'].indexOf(r.grade), render: (r) => <GradePill r={r} /> },
    { key: 'leader', label: 'Leader score', title: 'cheap on sales (40) + strong industry (40) + growing sales (20); 50 passes',
      value: (r) => r.leader_score, render: (r) => <Score value={r.leader_score} title={r.leader_note} /> },
    { key: 'close', label: 'Close ₹', value: (r) => r.price ?? r.close, render: (r) => fmtNum(r.price ?? r.close, 1) },
    { key: 'rs', label: '6m rank', title: '6-month return rank in the whole market (needs 90)', value: (r) => r.rs126, render: (r) => fmtNum(r.rs126, 0) },
    { key: 'accel', label: 'Volume', title: '20-day traded value against the prior 120 days (needs 1.5x)', value: (r) => r.turnover_accel, render: (r) => `${fmtNum(r.turnover_accel, 1)}x` },
    { key: 'tv', label: '₹cr a day', title: 'median daily traded value, 60 sessions', value: (r) => r.turnover_cr, render: (r) => fmtNum(r.turnover_cr, 1) },
    { key: 'r6', label: '6 months', value: (r) => r.ret6m, render: (r) => <span className={r.ret6m >= 0 ? 'pos' : 'neg'}>{fmtPct(r.ret6m, 0)}</span> },
    isSignal && { key: 'age', label: 'On for', title: 'sessions in a row the signal has held', value: (r) => r.days_on, render: (r) => `${r.days_on}d` },
    marked && { key: 'skip', label: 'Why skip', title: 'listed, but these checks keep it from being a buy', left: true, wrap: true,
      render: (r) => (r.skip_why ? <><Pill tone={r.fund_only ? 'red' : 'grey'}>skip</Pill> {skipReasons({ vetoes: r.skip_why }).join('. ')}</> : '') },
    { key: 'why', label: isSignal ? 'Why' : 'Leader score made of', left: true, wrap: true,
      render: (r) => (!isSignal || !r.action_why ? r.leader_note || '–' : r.grade === 'X' ? skipReasons({ vetoes: r.skip_why || r.vetoes }).join('. ') : r.action_why) },
    kind !== 'leader' && { key: 'act', label: '', render: (r) => (
      <div className="cell-actions" onClick={(e) => e.stopPropagation()}>
        {isSignal && ledgerOf && <LedgerButton entry={ledgerOf(r.symbol)} onClick={() => onLedger(ledgerOf(r.symbol))} />}
        <button type="button" className="btn xs" onClick={() => onDossier(r.symbol)}
          title="everything behind the signal and a research checklist (free, no AI)">Dossier</button>
        {aiMeta && <AiButton note={notes[r.symbol]} busy={busy[r.symbol]} onClick={() => onAi(r, isSignal)} />}
      </div>) },
  ].filter(Boolean);
}

const GRADE_PILL = { 'A+': 'green', A: 'green', B: 'grey', X: 'red' };

function GradePill({ r }) {
  if (!r.grade) return <span className="mut">–</span>;
  const tip = [
    r.vetoes?.length ? `vetoes: ${r.vetoes.join(', ')}` : 'no veto',
    r.boosters?.length ? `boosters: ${r.boosters.join(', ')}` : null,
    r.has_fund ? `FY${r.fy}: sales ${r.sales_g != null ? fmtPct(r.sales_g, 0) : '–'} · promoter ${r.prom ?? '–'}%`
      + `${r.prom_chg != null ? ` (${r.prom_chg >= 0 ? '+' : ''}${fmtNum(r.prom_chg, 1)}pp)` : ''} · institutions ${r.inst != null ? fmtNum(r.inst, 1) : '–'}%`
      : 'no fundamentals on file',
  ].filter(Boolean).join(' · ');
  return <span className={`pill ${GRADE_PILL[r.grade] || 'grey'}`} title={tip}>{r.grade}</span>;
}

function Grading({ g }) {
  if (!g) return null;
  const cell = (e) => (e?.n ? `${e.n} trades, median ${fmtPct(e.median, 0)}, doubled ${Math.round(e.hit2x * 100)}%` : '–');
  return (
    <Fold title="What the grades mean, and how each did">
      <div className="table-wrap"><table>
        <thead><tr><th>Grade</th><th className="left">Meaning</th><th>Every signal 2016-24, 50% trailing stop</th></tr></thead>
        <tbody>
          {['A+', 'A', 'B', 'X'].map((k) => (
            <tr key={k} className="static"><td><Pill tone={GRADE_PILL[k]}>{k}</Pill></td><td className="left wrap" style={{ maxWidth: 'none' }}>{g.notes[k]}</td>
              <td title={Object.entries(g.evidence_halves?.[k] || {}).map(([h, e]) => `${h}: ${cell(e)}`).join('\n')}>{cell(g.evidence?.[k])}</td></tr>
          ))}
          <tr className="static"><td className="mut">all</td><td className="left mut">every signal, no grading</td><td>{cell(g.evidence?.all)}</td></tr>
        </tbody>
      </table></div>
      <p style={{ marginTop: 10 }}><b>Hard vetoes</b> (grade X): {g.hard_vetoes.join(' · ')}.</p>
      <p><b>Soft vetoes</b> (block A+ only): {g.soft_vetoes.join(' · ')}. <b>Boosters:</b> {g.boosters.join(' · ')}.</p>
      <p>Fundamentals are the annual figures already public on the signal day. A+ did better than A in 2020-24 but not in 2016-19.</p>
    </Fold>
  );
}

function HowItWorks({ data }) {
  const L = data.ladder;
  return (
    <Fold title="How this scan works">
      <ul>
        <li><b>The stocks.</b> {data.source}.</li>
        <li><b>The signal.</b> At today&apos;s close: price up to ₹200, 6-month return in the top 10% of the market, and 20-day traded
          value at least 1.5x the prior 120 days. Buying on day 1 did not beat buying after 10-20 sessions, so there is time to research.</li>
        <li><b>The leader score.</b> {data.leader?.note}. In 2016-24, 24 of the 25 grade A+ / A signals that reached 5x scored 50 or more.
          Under 50, 1 in 73 did.</li>
        <li><b>When.</b> Signals in a washout or early bull market did best. Grades A+ and A need one of those two.</li>
        {L && <li><b>How much.</b> The market ladder sets the size: washout {sizeLabel(L.sizes.WASHOUT)}, attempt {sizeLabel(L.sizes.ATTEMPT)},
          prove it {sizeLabel(L.sizes['PROVE IT'])}, confirmed {sizeLabel(L.sizes.CONFIRMED)} of a position. Holdings are topped up in the ledger as it climbs.</li>}
        <li><b>Grade X.</b> Never a buy: the stock has a hard veto, such as heavy crowding or promoters selling.</li>
        <li><b>Expect losers.</b> Most signals fail and a few big winners carry the result, so many small positions work better than a few large ones.</li>
      </ul>
    </Fold>
  );
}

/** Find stocks > Next Bull: bull-run clock + buy signals + warming list, refreshed daily. */
export default function NextBullWatch({ onOpen }) {
  const [data, setData] = useState(null);
  const [notes, setNotes] = useState({});
  const [busy, setBusy] = useState({});
  const [modal, setModal] = useState(null);           // { row, isSignal }
  const [dossier, setDossier] = useState(null);       // symbol
  const [ledger, setLedger] = useState(null);         // signal_ledger view
  const [decide, setDecide] = useState(null);         // ledger row being decided
  useEffect(() => { fetchLedger().then((v) => setLedger(v && !v.error ? v : null)); }, []);
  const ledgerOf = (symbol) => ledgerEpisode(ledger, symbol);

  useEffect(() => {
    fetchNextBullWatch().then((d) => {
      setData(d);
      if (!d) return;
      const n = {};
      [...(d.signals || []), ...(d.warming || [])].forEach((r) => { if (r.ai) n[r.symbol] = r.ai; });
      setNotes(n);
    });
  }, []);

  const runAi = async (symbol, opts) => {
    setBusy((b) => ({ ...b, [symbol]: opts.deep ? 'deep' : 'quick' }));
    const note = await requestAiNote(symbol, opts);
    setNotes((n) => ({ ...n, [symbol]: note }));
    setBusy((b) => ({ ...b, [symbol]: null }));
  };

  if (!data) return <div className="loading">Loading Next Bull… (made by the daily run)</div>;
  if (!data.regime) return <div className="loading">This file is in an old format. Run the daily scan again.</div>;

  const props = { onOpen, aiMeta: data.ai_meta, notes, busy,
    onAi: (row, isSignal) => setModal({ row, isSignal }), onDossier: setDossier,
    ledgerOf: ledger ? ledgerOf : null, onLedger: setDecide };
  const n = (a) => data.signals.filter((r) => r.action === a).length;
  const open = (r) => onOpen(r.symbol);
  const groups = data.groups || [];

  return (
    <div>
      <PageHead title="Next Bull" sub={`Stocks up to ₹200 that lead the market on rising volume. Prices to ${data.as_of}.`} />
      <MarketBar phase={data.regime.phase} ladder={data.ladder} />
      <div className="grid cards" style={{ marginTop: 12 }}>
        <Stat label="Buy" value={n('BUY')} tone={n('BUY') ? 'pos' : ''} note="passes every rule today" />
        <Stat label="Wait" value={n('WAIT')} note="one condition missing" />
        <Stat label="Skip" value={n('SKIP')} note="vetoed or a weak leader score" />
        <Stat label="Warming up" value={data.warming_total} note="not a signal yet" />
      </div>

      <Section title="Signals today" note="The letter is the grade; X means a hard veto. Buys first, then by grade and leader score. Click a row for the chart.">
        <DataTable columns={columnsFor({ kind: 'signal', ...props })} rows={data.signals} rowKey={(r) => r.symbol} onRow={open}
          none="No stock passes the signal today. That is a normal result." />
      </Section>

      <Section title="Warming up" note="Rank 75 or more and volume picking up. Watch only.">
        <DataTable columns={columnsFor({ kind: 'warming', marked: data.warming.some((r) => r.skip_why), ...props })} rows={data.warming} rowKey={(r) => r.symbol} onRow={open} limit={20} />
      </Section>

      {!!data.leaders?.length && <Section title="Leaders above ₹200" note={data.leaders_note}>
        <DataTable columns={columnsFor({ kind: 'leader', marked: data.leaders.some((r) => r.skip_why), ...props })} rows={data.leaders} rowKey={(r) => r.symbol} onRow={open} limit={20} />
      </Section>}

      {!!groups.length && <Section title="Industries by strength" note="Average 6-month rank of each industry's stocks. It is 40 of the leader score's 100 points.">
        <DataTable rows={groups} rowKey={(g) => g.name} limit={12} columns={[
          { key: 'name', label: 'Industry', left: true, value: (g) => g.name, render: (g) => <span className="sym-cell"><b>{g.name}</b><span className="sym-sub">{g.sector}</span></span> },
          { key: 'rs', label: 'Strength', value: (g) => g.rs, render: (g) => <Score value={g.rs} /> },
          { key: 'n', label: 'Stocks', value: (g) => g.n, render: (g) => g.n },
          { key: 'l', label: 'In the top 10%', value: (g) => g.leaders, render: (g) => g.leaders },
          { key: 'r3', label: 'Median 3 months', value: (g) => g.ret3m, render: (g) => <span className={g.ret3m >= 0 ? 'pos' : 'neg'}>{fmtPct(g.ret3m, 0)}</span> },
          { key: 'a', label: 'Above 200-day', value: (g) => g.above200, render: (g) => fmtPct(g.above200, 0) }]} />
      </Section>}

      <Section title="Background">
        <HowItWorks data={data} />
        <Grading g={data.grading} />
        <Fold title="Test of the original signal, 2015-24"><BacktestPanel bt={data.backtest} /></Fold>
        <AiBrief initial={data.ai_brief} enabled={!!data.ai_meta} />
        <p className="small">A research list, not advice. {data.ai_meta && <>AI notes ({data.ai_meta.model}) run only when you click and never change the list.</>}</p>
      </Section>

      {modal && (
        <ResearchModal row={modal.row} isSignal={modal.isSignal} meta={data.ai_meta}
          note={notes[modal.row.symbol]} busy={busy[modal.row.symbol]}
          onRun={runAi} onClose={() => setModal(null)}
          onOpenChart={(x) => { setModal(null); onOpen(x); }} />
      )}
      {dossier && (
        <DossierModal symbol={dossier} onClose={() => setDossier(null)}
          onOpenChart={(x) => { setDossier(null); onOpen(x); }} />
      )}
      {decide && ledger && (
        <DecideModal row={decide} asOf={ledger.as_of} onClose={() => setDecide(null)}
          onSaved={(v) => { setLedger(v); setDecide(null); }} />
      )}
    </div>
  );
}

function BacktestPanel({ bt }) {
  if (!bt) return null;
  const halves = Object.keys(bt.rules || {});
  const names = halves.length ? Object.keys(bt.rules[halves[0]]) : [];
  return (
    <div className="table-wrap">
      <p>The whole market including delisted stocks, using only what was known on each date.</p>
      <table>
        <thead><tr><th>rule</th>{halves.map((h) => (
          <th key={h} colSpan={3}>{h}</th>))}</tr>
          <tr><th />{halves.map((h) => (
            <React.Fragment key={h}><th>names/date</th><th>≥5x in 2y</th><th>≥10x in 2y</th></React.Fragment>))}</tr>
        </thead>
        <tbody>
          {names.map((n) => (
            <tr key={n}><td>{n}</td>{halves.map((h) => {
              const s = bt.rules[h][n] || {};
              return (
                <React.Fragment key={h}>
                  <td>{fmtNum(s.names_per_date, 0)}</td>
                  <td>{s.hit5 != null ? `${s.hit5.toFixed(1)}%` : '–'}</td>
                  <td>{s.hit10 != null ? `${s.hit10.toFixed(2)}% (${fmtNum(s.lift10, 1)}x)` : '–'}</td>
                </React.Fragment>);
            })}</tr>
          ))}
        </tbody>
      </table>
      {!!Object.keys(bt.exits_gated || {}).length && (
        <table style={{ marginTop: 10 }}>
          <thead><tr><th>realised, signals in washout/early bull</th><th>trades</th>
            <th>hold 2y: mean / losers / ≥5x</th><th>trail 50%: mean / losers / ≥5x</th>
            <th>below 200-DMA: mean / losers / ≥5x</th></tr></thead>
          <tbody>
            {Object.entries(bt.exits_gated).map(([h, e]) => (
              <tr key={h}><td>{h}</td><td>{e.trades}</td>
                {['hold 2 years', 'trail 50% from peak close', 'close below 200-DMA'].map((k) => (
                  <td key={k}>{e[k] ? `${e[k].mean_x}x / ${e[k].loss_pct}% / ${e[k].ge5x_pct}%` : '–'}</td>
                ))}</tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="small" style={{ marginTop: 6 }}>
        hit rates use the max close within 2 years (a hindsight ceiling); realised rows use the
        exit rule · ¹ market-cap rows are measured on stocks with a known NSE share count
        (2024+ counts carried back; stocks delisted before 2024 excluded) · full tables:
        bear_reversal/reports/BAGGER_LAB.md
      </div>
    </div>
  );
}
