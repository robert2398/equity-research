import React from 'react';
import { DataTable, Pill, Section } from './ui.jsx';

const pct = (v) => (v == null ? '–' : `${Math.round(100 * v)}%`);
const TONE = { passed: 'green', 'leaning yes': 'amber', failed: 'red', 'too few': 'grey' };
const SAYS = { passed: 'holds up', 'leaning yes': 'could be luck', failed: 'did not hold up', 'too few': 'too few to tell' };
/** [row in ui_data/unseen_lab.json, name on the page, the companies it was tried on] */
export const ROWS = [
  ['SME IPO', 'SME IPO breakouts', 'NSE SME 2012-19, BSE SME 2012-24'],
  ['SME BUY', 'SME breakouts', 'NSE SME 2012-19, BSE SME 2012-24'],
  ['Main-board IPO', 'Main-board IPO breakouts', 'NSE listings 2001-15'],
  ['Next Bull, wider sample', 'Next Bull', 'stocks only on BSE, 2015-24, ₹50 lakh or more a day'],
  ['Must Buy, leader, wider sample', 'Must buy: Next Bull leader', 'the same BSE stocks'],
  ['Must Buy, small SME', 'Small SME, a must buy until 27 Dec 2026', 'NSE SME 2012-19, BSE SME 2012-24'],
];

/** The rules on companies and years they were not chosen on (unseen_lab.py). */
export default function Unseen({ d }) {
  const rows = ROWS.filter(([k]) => d.rules[k]).map(([k, name, where]) => ({ k, name, where, ...d.rules[k] }));
  const pair = (a, b) => <><b>{pct(a)}</b><span className="sub-line">{pct(b)} ordinary</span></>;
  return (
    <Section title="Tested on companies the rules never saw" note="Same rules, nothing adjusted. Each signal is compared with ordinary stocks of the same market on the same day.">
      <DataTable rows={rows} rowKey={(r) => r.k} columns={[
        { key: 'n', label: 'Rule', left: true, wrap: true, render: (r) => <><b>{r.name}</b><span className="sub-line">{r.where}</span></> },
        { key: 's', label: 'Signals', render: (r) => r.all.n },
        { key: '3', label: 'Tripled in 2 years', render: (r) => (r.all.n ? pair(r.all.x3, r.all.o3) : '–') },
        { key: '2', label: 'Doubled', render: (r) => (r.all.n ? pair(r.all.x2, r.all.o2) : '–') },
        { key: 'f', label: 'Fell 30% in a year', render: (r) => (r.all.n ? pair(r.all.fell, r.all.o_fell) : '–') },
        { key: 'v', label: 'Result', left: true, render: (r) => <Pill tone={TONE[r.verdict]}>{SAYS[r.verdict]}</Pill> }]} />
      <p className="small">What counts as holding up was written down before the first result: at least 30 signals, more of them tripled than ordinary stocks, and 95% sure it is not luck.</p>
    </Section>
  );
}
