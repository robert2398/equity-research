import React, { useEffect, useState } from 'react';
import { ResponsiveContainer, BarChart, Bar, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ReferenceLine } from 'recharts';
import { fetchFundamentals } from '../api.js';
import { DataTable, Fold, Section, cx, niceDate } from './ui.jsx';
import { skipReasons } from '../chart/known.js';

const n1 = (v) => (v == null ? '–' : v.toLocaleString('en-IN', { maximumFractionDigits: Math.abs(v) < 10 ? 1 : 0 }));
const cr = (v) => (v == null ? '–' : `${v < 0 ? '−' : ''}₹${n1(Math.abs(v))} cr`);
const pct = (v) => `${Math.round(100 * v)}%`;
const move = (v) => `${v >= 0 ? '+' : '−'}${Math.abs(Math.round(100 * v))}%`;
const LENDER = 'not used for banks and lenders';

// check key -> [name, what passes, today's figure in words]
const CHECKS = {
  sales: ['Cheap against sales', 'the company costs no more than one year of sales', (f) => (f.lender ? LENDER : f.ps == null ? 'not known' : `${n1(f.ps)} years of sales`)],
  profit: ['Cheap against profit, net worth or cash', 'it costs 15 years of profit or less, or 1.5 times net worth or less, or a year of cash from the business is 8% or more of its price', (f) => [
    f.np != null && f.np <= 0 ? 'making a loss' : f.pe != null && `${n1(f.pe)} years of profit`, f.pb != null && `${n1(f.pb)} times net worth`,
    !f.lender && f.cfo > 0 && f.mcap_cr > 0 && `cash ${pct(f.cfo / f.mcap_cr)} of its price`].filter(Boolean).join(', ') || 'not known'],
  small: ['Small company', 'the market values it under ₹1,000 cr', (f) => (f.mcap_cr == null ? 'not known' : cr(f.mcap_cr))],
  early: ['Not crowded yet', 'big funds hold under 2%, or promoters raised their stake', (f) => [
    f.funds != null && `funds ${n1(f.funds)}%`, f.prom_chg != null && (Math.abs(f.prom_chg) <= 0.1 ? 'promoters steady' : `promoters ${f.prom_chg > 0 ? 'up' : 'down'} ${n1(Math.abs(f.prom_chg))} points in a year`)].filter(Boolean).join(', ') || 'not known'],
  earning: ['Making a profit', 'the last 12 months ended in profit', (f) => cr(f.np)],
  cash: ['Cash coming in', 'the business brought in cash last year', (f) => (f.lender ? LENDER : cr(f.cfo))],
  debt: ['Debt under control', 'debt is no more than net worth', (f) => (f.lender ? LENDER : f.de == null ? 'not known' : f.debt === 0 ? 'no debt' : f.de >= 0 && f.de < 0.05 ? 'almost no debt' : f.de < 0 ? 'net worth is negative' : `${n1(f.de)} times net worth`)],
  return: ['Earns well on its capital', 'the return is 10% or more', (f) => (f.roce == null ? 'not known' : `${n1(f.roce)}%`)],
};

function List({ title, sub, items, facts, note }) {
  const known = items.filter((c) => c.ok != null);
  return (
    <div className="fund-list">
      <h3>{title} <span className="fund-count">{known.filter((c) => c.ok).length} of {known.length}</span></h3>
      <p className="small">{sub}</p>
      <ul>{items.map(({ key, ok }) => {
        const [name, wants, say] = CHECKS[key];
        return (
          <li key={key} className={cx(ok === true && 'yes', ok === false && 'no')}>
            <span className="tick" aria-label={ok ? 'yes' : ok === false ? 'no' : 'not known'}>{ok ? '✓' : ok === false ? '✕' : '–'}</span>
            <span><b>{name}</b><span className="small">Yes when {wants}.</span></span>
            <span className="fund-value">{say(facts)}</span>
          </li>);
      })}</ul>
      {note && <p className="small fund-note">{note}</p>}
    </div>
  );
}

/** One figure by quarter; the latest period and the same one a year earlier stand out. */
function Quarters({ rows, k, title, say }) {
  const last = rows.length - 1;
  const [mon, year] = (rows[last]?.period || ' ').split(' ');
  const ago = rows.findIndex((r) => r.period === `${mon} ${year - 1}`);
  return (
    <div className="panel">
      <h3>{title}</h3><p className="fund-say">{say}</p>
      <ResponsiveContainer width="100%" height={190}>
        <BarChart data={rows} margin={{ top: 6, right: 4, left: -8, bottom: 0 }} barCategoryGap="28%">
          <CartesianGrid stroke="#1f2733" vertical={false} />
          <XAxis dataKey="period" tick={{ fill: '#939db0', fontSize: 11 }} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis tick={{ fill: '#939db0', fontSize: 11 }} tickLine={false} axisLine={false} width={56} tickFormatter={n1} />
          <Tooltip cursor={{ fill: '#1a202b' }} contentStyle={{ background: '#1a202b', border: '1px solid #2c3646', borderRadius: 8, fontSize: 12 }}
            labelStyle={{ color: '#e4e9f1' }} itemStyle={{ color: '#e4e9f1' }} formatter={(v) => [cr(v), title]} />
          <ReferenceLine y={0} stroke="#2a3342" />
          <Bar dataKey={k} radius={[4, 4, 0, 0]} maxBarSize={26} isAnimationActive={false}>
            {rows.map((r, i) => <Cell key={r.period} fill={i === last || i === ago ? '#4f8cff' : '#2f4a78'} />)}</Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function salesSay(q) {
  return <>{cr(q.sales)} in the {q.half} to {q.period}{q.sales_yoy != null && <>, <b className={q.sales_yoy >= 0 ? 'pos' : 'neg'}>{move(q.sales_yoy)}</b> on a year earlier</>}.</>;
}

function profitSay(q) {
  const { np, np_ago: was, np_yoy: g } = q;
  const change = was == null || np == null ? null : was <= 0 ? (np > 0 ? 'after a loss a year earlier' : 'also a loss a year earlier')
    : np <= 0 ? `after a profit of ${cr(was)} a year earlier` : null;
  return <>{np != null && np <= 0 ? `Loss of ${cr(Math.abs(np))}` : cr(np)}{change ? `, ${change}` : g != null && <>, <b className={g >= 0 ? 'pos' : 'neg'}>{move(g)}</b> on a year earlier</>}.</>;
}

export default function Fundamentals({ symbol, asOf }) {
  const [d, setD] = useState(null);
  useEffect(() => { let on = true; setD(null); fetchFundamentals(symbol).then((x) => on && setD(x)); return () => { on = false; }; }, [symbol]);
  if (!d) return <div className="loading">Loading the financials of {symbol}…</div>;
  if (d.error || d.empty) {
    return <div className="panel"><h2 style={{ marginTop: 0 }}>{d.empty ? 'Screener shows no results for this company yet' : 'No financials saved for this stock'}</h2>
      <p>{d.empty ? `Its page was read on ${niceDate(d.fetched)}. It is tried again while the stock stays on a scan list.`
        : <>The daily run fetches them once the stock is on a scan list. To fetch them now: <code>python bear_reversal/screener_fund.py {symbol}</code></>}</p></div>;
  }
  const { facts: f, quarters: Q, years, record: R } = d;
  const last = Q.length ? { ...Q[Q.length - 1], half: d.half_yearly ? 'half-year' : 'quarter' } : null;
  const top = R && { room: R.room.breakouts, safety: R.safety.breakouts };
  const own = [['Promoters', f.prom, f.prom_chg == null ? null : f.prom - f.prom_chg, '%'], ['Big funds, Indian and foreign', f.funds, f.funds_ago, '%'],
    ['Number of shareholders', f.holders, f.holders_ago, '']].filter((r) => r[1] != null);
  return (
    <div>
      {asOf && <p className="small">These are today's financials, not those of {niceDate(asOf)}.</p>}
      <div className="panel">
        {d.skip && <p className="fund-skip"><b>Next Bull says skip this stock.</b> {skipReasons({ vetoes: d.skip }).join('. ')}. That rule comes first, whatever the lists below show.</p>}
        <h2 className="fund-title">{d.verdict}</h2>
        <p className="small">{d.name}, worth {cr(f.mcap_cr)} at the close of {niceDate(d.price_date)}. Sales and profit are for the {f.period}.</p>
        <div className="fund-lists">
          <List title="Room to grow" items={d.room} facts={f} sub="More of these, better odds of a big winner."
            note={top && `Past breakouts: with 3 or more, ${pct(top.room.at(-1).x3)} tripled within two years. With none, ${pct(top.room[0].x3)} did.`} />
          <List title="Safety" items={d.safety} facts={f} sub="These do not add upside. They make a crash less likely."
            note={top && `Past breakouts: with all 4, ${pct(top.safety.at(-1).fell30)} fell 30% or more within a year. With one or none, ${pct(top.safety[0].fell30)} did.`} />
        </div>
      </div>

      {last && <Section title={d.half_yearly ? 'Results by half-year' : 'Results by quarter'} note="The bright bars are the latest period and the same one a year earlier.">
        <div className="examples">
          <Quarters rows={Q} k="sales" title="Sales" say={salesSay(last)} />
          <Quarters rows={Q} k="np" title="Profit" say={profitSay(last)} />
        </div></Section>}

      {own.length > 0 && <Section title="Who owns it">
        <DataTable rows={own} rowKey={(r) => r[0]} columns={[
          { key: 'w', label: 'Owner', left: true, render: (r) => <b>{r[0]}</b> },
          { key: 'n', label: 'Now', render: (r) => n1(r[1]) + r[3] },
          { key: 'a', label: 'A year ago', render: (r) => <span className="mut">{r[2] == null ? '–' : n1(r[2]) + r[3]}</span> }]} /></Section>}

      <Section title="More detail">
        <Fold title="Year by year">
          <DataTable rows={[...years].reverse()} rowKey={(r) => r.period} none="No yearly results on file." columns={[
            { key: 'p', label: 'Year to', left: true, render: (r) => <b>{r.period}</b> },
            { key: 's', label: 'Sales ₹ cr', render: (r) => n1(r.sales) }, { key: 'n', label: 'Profit ₹ cr', render: (r) => <span className={r.np < 0 ? 'neg' : ''}>{n1(r.np)}</span> },
            { key: 'm', label: f.lender ? 'Financing margin' : 'Operating margin', render: (r) => (r.opm == null ? '–' : `${n1(r.opm)}%`) },
            { key: 'r', label: f.lender ? 'Return on equity' : 'Return on capital', render: (r) => (r.roce == null ? '–' : `${n1(r.roce)}%`) },
            { key: 'b', label: 'Debt ₹ cr', render: (r) => n1(r.borr) }, { key: 'c', label: 'Cash from business ₹ cr', render: (r) => <span className={r.cfo < 0 ? 'neg' : ''}>{n1(r.cfo)}</span> }]} /></Fold>
        <Fold title="Why these eight checks"><ul>
          <li><b>They were tested, not picked by taste.</b> 29 financial traits were checked on {R ? R.span.breakouts.n.toLocaleString('en-IN') : 'past'} breakouts to a one-year high since 2015, each against other stocks of the same year.</li>
          <li><b>A low price for the sales helped most.</b> Big winners are usually ordinary businesses the market later pays much more for.</li>
          <li><b>Cash can show value that profit hides.</b> Of the stocks that looked dear on profit and net worth, the ones whose business brought in 8% or more of their price in cash each year tripled more often: 18% against 11%.</li>
          <li><b>Small and unnoticed cuts both ways.</b> Those stocks tripled more often, and also fell 30% more often. Read them together with the safety list.</li>
          <li><b>Not counted, because they did not raise the odds:</b> fast sales or profit growth, a high margin, a very high return on capital.</li>
          <li><b>Weaker on your own scan signals.</b> There, stocks with 2 or more room checks tripled about 6 points more often than others of the same year, against 9 points for breakouts in general, and stocks with none did nearly as well as stocks with 3. Use the lists to choose between signals, not to overrule a scan.</li>
          <li><b>Information only.</b> The scans keep their own buy rules, and this is not advice.</li></ul></Fold>
        <p className="small">Source: <a href={d.url} target="_blank" rel="noreferrer">Screener.in</a>{d.basis === 'S' ? ', standalone results' : ', consolidated results'}, read on {niceDate(d.fetched)}. The daily run reads it again when a newer quarter should be out.</p>
      </Section>
    </div>
  );
}
