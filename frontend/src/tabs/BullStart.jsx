import React, { useEffect, useState } from 'react';
import { fetchBullStart, fetchBullStartOld } from '../api.js';
import BreadthLine from '../components/BreadthLine.jsx';
import { signed } from '../components/LedgerDecide.jsx';
import { DataTable, Fold, PageHead, Section, Seg, niceDate } from '../components/ui.jsx';

const SPANS = [['252', '1 year'], ['756', '3 years'], ['all', 'Since 2015']];
const pct = (v) => `${Math.round(100 * v)}%`;
const tone = (v) => (v == null ? '' : v >= 0 ? 'pos' : 'neg');

// Best close within two years of the market low, as a multiple of the price on each day.
// One-off check of 26 Dec 2026: docs/BREADTH_AUDIT_2026-12-26.md, section 9.
const WINNERS = [
  ['Adani Enterprises', 2020, 16.9, 12.6, 9.6], ['Tata Elxsi', 2020, 16.6, 10.0, 8.4],
  ['Suzlon', 2023, 12.0, 9.8, 5.6], ['Cochin Shipyard', 2023, 13.7, 10.4, 10.4],
];

/** The one answer: where breadth is, which step that is, and what to watch for next. */
function Guide({ status, lines }) {
  const { step, title, text } = status.start.guide;
  const ch = status.change20_pp;
  const { hold } = lines;
  const [low, high] = [pct(lines.ready), pct(lines.confirmed)];
  const steps = [
    ['wait', `Below ${low}`, 'Make your list', 'Most rallies fade here. Buy nothing, or very small.'],
    ['enter', `${low} or more, ${hold} closes in a row`, 'Start entering', 'About half size. A bull run may be starting.'],
    ['full', `${high} or more, ${hold} closes in a row`, 'Full size', 'The run is broad.'],
  ];
  return (
    <div className={`panel guide ${step}`}>
      <div className="guide-top">
        <div className="guide-num"><b>{(100 * status.breadth200).toFixed(1)}%</b>
          <span>of stocks are above their 200-day average</span>
          {ch != null && <span className={tone(ch)}>{Math.abs(ch).toFixed(1)} points {ch >= 0 ? 'higher' : 'lower'} than a month ago</span>}</div>
        <div className="guide-say"><h2>{title}</h2><p>{text}</p></div>
      </div>
      <ol className="guide-steps" aria-label="What each level of breadth means">
        {steps.map(([key, when, what, why]) => (
          <li key={key} className={step === key ? 'on' : ''} aria-current={step === key ? 'step' : undefined}>
            <span className="when">{when}</span><b>{what}</b><span>{why}</span></li>))}
      </ol>
      <p className="guide-stop"><b>Stop rule:</b> if breadth goes back under {low} for {hold} closes in a row, stop new buying. It was a false start.</p>
    </div>
  );
}

const Key = () => <div className="chart-key"><span><i className="key-ready" />45% held 5 closes</span><span><i className="key-start" />60% held 5 closes</span></div>;

function Example({ data, title, from, to, children }) {
  return <div className="panel"><h3>{title}</h3><BreadthLine data={data} from={from} to={to} height={200} marks /><p className="small">{children}</p></div>;
}

function Past({ rows, kind, asOf }) {
  const cell = (k) => ({ value: (r) => r[kind][k], render: (r) => (r[kind][k] == null
    ? <span className="mut" title={`${signed(r[kind].to_date)} so far, to ${asOf}`}>not yet</span>
    : <span className={tone(r[kind][k])}>{signed(r[kind][k])}</span>) });
  const cols = [
    { key: 'd', label: kind === 'start' ? '60% held' : '45% held', left: true, value: (r) => r[kind].date, render: (r) => <b>{niceDate(r[kind].date)}</b> },
    { key: 'l', label: 'Low before it', left: true, value: (r) => r.low_date, render: (r) => `${pct(r.low)} on ${niceDate(r.low_date)}` },
    { key: 'g', label: 'Up from low by then', title: 'what waiting for the line cost', value: (r) => r[kind].gain_from_low, render: (r) => signed(r[kind].gain_from_low) },
    { key: 'm6', label: 'Next 6 months', ...cell('m6') },
    { key: 'm12', label: 'Next 12 months', ...cell('m12') },
    { key: 'worst', label: 'Worst fall', title: 'deepest fall below that day in the first six months', value: (r) => r[kind].worst,
      render: (r) => <span className={r[kind].worst < 0 ? 'neg' : ''}>{signed(r[kind].worst)}</span> },
    kind === 'ready' && { key: 's', label: 'Reached 60%', left: true, value: (r) => (r.start ? 1 : 0), render: (r) => (r.start ? `yes, ${niceDate(r.start.date)}` : <span className="mut">no</span>) },
  ].filter(Boolean);
  return <DataTable rows={rows.filter((r) => r[kind])} columns={cols} rowKey={(r) => r.low_date} none="None yet." />;
}

/** When to start entering: one number, three steps, two examples. The evidence is folded below. */
export default function BullStart() {
  const [d, setD] = useState(null);
  const [old, setOld] = useState(null);
  const [span, setSpan] = useState('252');
  useEffect(() => { fetchBullStart().then(setD); fetchBullStartOld().then((x) => setOld(x.error ? null : x)); }, []);
  if (!d) return <div className="loading">Loading the tracker…</div>;
  if (d.error) return <div className="panel"><h1>Bull Start</h1><p>{d.error}</p></div>;
  const { status, lines, recoveries } = d;
  const all = [...recoveries, ...(old ? old.recoveries : [])];           // both spans together
  const first = old ? old.from.slice(0, 4) : 2015;
  const starts = all.filter((r) => r.start);
  const done = starts.filter((r) => r.start.m12 != null);
  const big = done.filter((r) => r.start.m12 >= d.worked).length;
  const lower = done.filter((r) => r.start.m12 < 0).length;
  const usual = [d.every_day.worked, ...(old ? [old.every_day.worked] : [])].sort();
  const oldStarts = old ? old.recoveries.filter((r) => r.start) : [];
  const x = (v) => `${v.toFixed(1)}x`;
  return (
    <div>
      <PageHead title="Bull Start" sub={`When to start entering. Prices to ${niceDate(d.as_of)}.`} />
      <Guide status={status} lines={lines} />

      <Section title="Where breadth has been" side={<Seg label="Time span" options={SPANS} value={span} onChange={setSpan} />}>
        <div className="panel"><BreadthLine data={d} sessions={span === 'all' ? null : Number(span)} marks /><Key /></div>
      </Section>

      <Section title="A real start and a false start">
        <div className="examples">
          <Example data={d} title="2020: real" from="2020-03-01" to="2020-12-31">Breadth held 45% in June, stayed there, and held 60% in August. The bull run followed.</Example>
          <Example data={d} title="2026: false" from="2026-03-01" to="2026-12-23">Breadth held 45% in June but stalled at 54%. It never held 60% and fell back in October.</Example>
        </div>
      </Section>

      <Section title="Does waiting for 45% miss the big winners?" note="Mostly not. How many times your money each stock made, by the day you bought. The best price is within two years of the market low.">
        <DataTable rows={WINNERS} rowKey={(r) => r[0]} columns={[
          { key: 'n', label: 'Stock', left: true, value: (r) => r[0], render: (r) => <><b>{r[0]}</b> <span className="mut">{r[1]}</span></> },
          { key: 'l', label: 'At the exact low', value: (r) => r[2], render: (r) => <span className="mut">{x(r[2])}</span> },
          { key: 'e', label: 'At 45%', value: (r) => r[3], render: (r) => <b>{x(r[3])}</b> },
          { key: 'f', label: 'At 60%', value: (r) => r[4], render: (r) => x(r[4]) }]} />
        <p className="small">These four were picked looking back. Nobody can buy the exact low. Buying before 45% goes wrong when no bull run follows: Yes Bank broke out in July 2018 with breadth at 15% and fell 78% within a year.</p>
      </Section>

      <Section title="More detail">
        <Fold title="How far to trust it"><ul>
          <li><b>Better odds, not certainty.</b> Breadth held 60% after a washout {starts.length} times since {first}. {big} times the market rose {pct(d.worked)} or more in the next year, and {lower} times it ended lower. On an ordinary day the chance of such a rise was {usual.map(pct).join(' to ')}.</li>
          <li><b>45% fails more often.</b> Since 2000 it was a false start 9 times out of 23. The market was usually down 2% to 4% when the stop rule ended it, and 13% at worst. Single stocks can fall much more.</li>
          <li><b>It does not say when to sell.</b> The start of July 2007 was up 65% in six months and lost all of it in the 2008 crash.</li>
          <li><b>The two lines were chosen on the years since 2015,</b> so that record looks better than it should. The older years are the fairer test.</li></ul></Fold>
        <Fold title="How it is counted"><ul>
          <li><b>Breadth</b> is the share of NSE main-board stocks closing above their own 200-day average. A stock counts if it traded that day and on at least 160 of the last 200 sessions. Today that is {status.stocks?.toLocaleString('en-IN')} stocks.</li>
          <li><b>A start needs a washout first:</b> breadth under {pct(lines.washout)} within the last nine months. A new fall under {pct(lines.washout)} starts the count again.</li>
          <li>This page is information only. The scans keep their own buy rules and position sizes.</li></ul></Fold>
        <Fold title="Every time 60% was held since 2015"><p className="small">Returns are for an equal-weight index of stocks trading ₹1 crore or more a day, before costs.</p><Past rows={recoveries} kind="start" asOf={d.as_of} /></Fold>
        <Fold title="Every time 45% was held since 2015"><p className="small">The first time in each recovery.</p><Past rows={recoveries} kind="ready" asOf={d.as_of} /></Fold>
        {old && <Fold title={`Tested on older years: ${old.from.slice(0, 4)} to ${old.to.slice(0, 4)}`}>
          <p>The rule was fixed before it saw these years. The market rose {pct(old.worked)} or more in the year after {oldStarts.filter((r) => r.start.m12 >= old.worked).length} of {oldStarts.length} confirmed starts, and after {pct(old.every_day.worked)} of ordinary days.</p>
          <BreadthLine data={old} height={240} marks /><Key />
          <Past rows={old.recoveries} kind="start" asOf={old.to} />
          <Past rows={old.recoveries} kind="ready" asOf={old.to} /></Fold>}
      </Section>
    </div>
  );
}
