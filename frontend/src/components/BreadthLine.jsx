import React from 'react';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ReferenceLine, ReferenceDot } from 'recharts';
import { niceDate } from './ui.jsx';

const INK = '#939db0';
const READY = '#d9a441', START = '#3fbf83';

/** Share of stocks above their 200-day average, with both start lines. `sessions` = how far back;
 *  or give `from` and `to` as dates. Long spans are thinned to one point a week, but every marked
 *  day keeps its own point. */
export default function BreadthLine({ data, sessions, from: start, to: end, height = 300, marks = false }) {
  const { dates: every, breadth200 } = data.series;
  const dates = end ? every.filter((d) => d <= end) : every;
  const from = start ? Math.max(0, dates.findIndex((d) => d >= start)) : Math.max(0, dates.length - (sessions || dates.length));
  const events = marks ? data.recoveries.flatMap((r) => [r.ready && { date: r.ready.date, kind: 'ready' }, r.start && { date: r.start.date, kind: 'start' }]).filter(Boolean)
    .filter((e) => e.date >= dates[from] && e.date <= dates[dates.length - 1]) : [];
  const keep = new Set(events.map((e) => e.date));
  const step = dates.length - from > 800 ? 5 : 1;
  const rows = [];
  for (let i = from; i < dates.length; i += 1) {
    if (breadth200[i] != null && ((dates.length - 1 - i) % step === 0 || keep.has(dates[i]))) rows.push({ date: dates[i], v: 100 * breadth200[i] });
  }
  const at = Object.fromEntries(rows.map((r) => [r.date, r.v]));
  const { ready, confirmed } = data.lines;
  const long = rows.length && new Date(rows[rows.length - 1].date) - new Date(rows[0].date) > 2 * 365 * 864e5;
  const line = (y, color, text) => <ReferenceLine y={100 * y} stroke={color} strokeDasharray="5 4"
    label={{ value: text, position: 'right', fill: '#c4ccd9', fontSize: 11 }} />;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={rows} margin={{ top: 8, right: 74, left: -18, bottom: 0 }}>
        <CartesianGrid stroke="#1f2733" vertical={false} />
        <XAxis dataKey="date" tick={{ fill: INK, fontSize: 11 }} minTickGap={60} tickLine={false} axisLine={{ stroke: '#2a3342' }}
          tickFormatter={(d) => new Date(d).toLocaleDateString('en-GB', long ? { year: 'numeric' } : { month: 'short', year: '2-digit' })} />
        <YAxis domain={[0, 100]} ticks={[0, 20, 40, 60, 80, 100]} tick={{ fill: INK, fontSize: 11 }} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
        <Tooltip contentStyle={{ background: '#1a202b', border: '1px solid #2c3646', borderRadius: 8, fontSize: 12 }} labelFormatter={niceDate}
          formatter={(v) => [`${v.toFixed(1)}%`, 'above 200-day average']} />
        {line(ready, READY, `${Math.round(100 * ready)}% enter`)}
        {line(confirmed, START, `${Math.round(100 * confirmed)}% full`)}
        <Line dataKey="v" stroke="#4f8cff" dot={false} strokeWidth={long ? 1.5 : 2} isAnimationActive={false} />
        {events.map((e) => <ReferenceDot key={e.kind + e.date} x={e.date} y={at[e.date]} r={e.kind === 'start' ? 6 : 4.5}
          fill={e.kind === 'start' ? START : '#12161d'} stroke={e.kind === 'start' ? '#12161d' : READY} strokeWidth={2} />)}
      </LineChart>
    </ResponsiveContainer>
  );
}
