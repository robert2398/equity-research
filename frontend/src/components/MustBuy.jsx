import React from 'react';
import { fmtNum } from '../api.js';
import { isSkip } from '../chart/known.js';
import { Base, STATUS_PILL, Stage, TRACK_SIZE, signed } from './LedgerDecide.jsx';
import { Pill, Sym, traded } from './ui.jsx';

export const SETUP = {
  main: (r) => `Next Bull ${r.first_grade || r.grade || ''}${r.above_200 ? ', above ₹200' : ''}`, sme: () => 'SME breakout',
  ipo: (r) => ({ A: 'SME IPO', H: 'SME IPO, hot listing', R: 'SME IPO, later base', B: 'Main-board IPO' }[r.ipo_tier]),
  bear: () => 'Bear reversal',
};
export const setupName = (r) => SETUP[r.board](r);
/** The setup in a table cell, with "above ₹200" on its own line. */
export const setupCell = (r) => (r.above_200 ? <>{setupName(r).split(', ')[0]}<span className="sub-line">above ₹200</span></> : <>{setupName(r)}<Base r={r} line /></>);
/** Has the stock split or issued a bonus since it fired? Then its old price does not compare with today's. */
export const splitSince = (r) => r.ret_since_signal != null && Math.abs(r.last_price / (r.first_price * (1 + r.ret_since_signal)) - 1) > 0.05;

export const ago = (n) => (n === 0 ? 'today' : `${n}d ago`);

/** The columns every must-buy table shares; `more` goes before the button. */
export function mustColumns({ onOpen, onDecide, more = [], past = false }) {
  return [
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.industry || r.sector} onOpen={onOpen} /> },
    { key: 'setup', label: 'Setup', left: true, value: setupName, render: setupCell },
    { key: 'fired', label: 'Fired', title: 'date of the signal, and sessions since', value: (r) => r.first_date,
      render: (r) => <>{r.first_date} <span className="mut">{ago(r.first_signal_age_sessions)}</span></> },
    { key: 'px', label: 'Close ₹', title: 'last close; the signal-day close is in brackets', value: (r) => r.last_price,
      render: (r) => <>{fmtNum(r.last_price, 1)} <span className="mut">({fmtNum(r.first_price, 1)})</span>{splitSince(r) && <span className="sub-line" title="Its shares split, or it issued a bonus, after the signal, so the old price in brackets does not compare with today's. The return beside this allows for it.">before a split</span>}</> },
    { key: 'ret', label: 'Since signal', value: (r) => r.ret_since_signal,
      render: (r) => <span className={r.ret_since_signal >= 0 ? 'pos' : 'neg'}>{signed(r.ret_since_signal)}</span> },
    { key: 'co', label: 'Company size', title: 'market value on the signal day', value: (r) => r.size_cr ?? r.first_mcap, render: (r) => traded(r.size_cr ?? r.first_mcap) },
    { key: 'tv', label: 'Traded a day', title: 'median daily traded value on the signal day: how much you can realistically buy', value: (r) => r.traded_cr,
      render: (r) => <span className={r.traded_cr < 0.1 ? 'neg' : ''}>{traded(r.traded_cr)}</span> },
    ...more,
    { key: 'act', label: '', render: (r) => <div className="cell-actions"><button type="button" className={`btn xs ${past ? '' : 'primary'}`}
      onClick={(e) => { e.stopPropagation(); onDecide(r); }}>Decide</button></div> },
  ];
}

/** Opens the decision window ready for a tracking buy. Nothing is saved until Save. */
export const toTrack = (r, status) => ({ ...r, start: { size: TRACK_SIZE, status } });
/** For signals that are not must buys: record a very small buy, or show what was decided. */
export const trackColumn = (onDecide) => ({ key: 'act', label: '', render: (r) => <div className="cell-actions">
  {r.status && r.status !== 'NEW' && <Pill tone={STATUS_PILL[r.status]}>{r.status.toLowerCase()}</Pill>}
  <button type="button" className={`btn xs ${r.status === 'BOUGHT' || isSkip(r) ? '' : 'primary'}`}
    title={r.status === 'BOUGHT' ? undefined : 'Records a very small buy in your ledger so you can follow it. It does not place an order.'}
    onClick={(e) => { e.stopPropagation(); onDecide(r.status === 'BOUGHT' ? r : toTrack(r, 'BOUGHT')); }}>{r.status === 'BOUGHT' ? 'Update' : 'Buy to track'}</button></div> });

export const sizeColumn = { key: 'size', label: 'Position', title: 'share of a full position at this point of the market ladder',
  render: (r) => (r.ladder_action ? <Stage r={r} /> : <span className="mut">full</span>) };
