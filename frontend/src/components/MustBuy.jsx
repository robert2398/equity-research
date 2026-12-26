import React from 'react';
import { fmtNum } from '../api.js';
import { Stage, signed } from './LedgerDecide.jsx';
import { Sym, traded } from './ui.jsx';

export const SETUP = {
  main: (r) => `Next Bull ${r.first_grade || r.grade || ''}`, sme: () => 'SME breakout',
  ipo: (r) => ({ A: 'SME IPO', H: 'SME IPO, hot listing', R: 'SME IPO, later base', B: 'Main-board IPO' }[r.ipo_tier]),
  bear: () => 'Bear reversal',
};
export const setupName = (r) => SETUP[r.board](r);

export const ago = (n) => (n === 0 ? 'today' : `${n}d ago`);

/** The columns every must-buy table shares; `more` goes before the button. */
export function mustColumns({ onOpen, onDecide, more = [], past = false }) {
  return [
    { key: 'sym', label: 'Stock', left: true, value: (r) => r.symbol, render: (r) => <Sym symbol={r.symbol} sub={r.industry || r.sector} onOpen={onOpen} /> },
    { key: 'setup', label: 'Setup', left: true, value: setupName, render: setupName },
    { key: 'fired', label: 'Fired', title: 'date of the signal, and sessions since', value: (r) => r.first_date,
      render: (r) => <>{r.first_date} <span className="mut">{ago(r.first_signal_age_sessions)}</span></> },
    { key: 'px', label: 'Close ₹', title: 'last close; the signal-day close is in brackets', value: (r) => r.last_price,
      render: (r) => <>{fmtNum(r.last_price, 1)} <span className="mut">({fmtNum(r.first_price, 1)})</span></> },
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

export const sizeColumn = { key: 'size', label: 'Position', title: 'share of a full position at this point of the market ladder',
  render: (r) => (r.ladder_action ? <Stage r={r} /> : <span className="mut">full</span>) };
