import React, { useEffect, useMemo, useRef, useState } from 'react';
import { init, dispose } from 'klinecharts';
import { C, DRAW_COLORS, INDICATORS, TOOLS, defaultParams, drawStyles, readParams, register, styles } from './engine.js';
import { barAt, barsInRange, heikinAshi, rebase, resample, shortNumber, toBars, toDate } from './math.js';
import { ICON, Menu } from './controls.jsx';

const FRAMES = [['D', 'D', 'Daily', 'day'], ['W', 'W', 'Weekly', 'week'], ['M', 'M', 'Monthly', 'month']];
const RANGES = [['1M', '1M'], ['3M', '3M'], ['6M', '6M'], ['YTD', 'YTD'], ['1Y', '1Y'], ['3Y', '3Y'], ['5Y', '5Y'], ['ALL', 'All']];
const TYPES = [['candle_solid', 'Candles'], ['candle_up_stroke', 'Hollow candles'], ['ohlc', 'Bars'], ['line', 'Line'], ['area', 'Area'], ['heikin', 'Heikin Ashi']];
const SCALES = [['normal', 'Normal'], ['logarithm', 'Log'], ['percentage', 'Percent']];
const PRICE = 'candle_pane';
const START = { tf: 'D', range: '1Y', type: 'candle_solid', scale: 'normal', on: ['MA', 'VOL'], params: {}, heights: {}, magnet: false, marks: true };

const read = (k, dflt) => { try { return JSON.parse(localStorage.getItem(k)) ?? dflt; } catch { return dflt; } };
const write = (k, v) => { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch { /* private window: works, not remembered */ } };
export const typing = (t) => t?.closest?.('input, textarea, select, [contenteditable="true"]');

const axisDate = ({ timestamp, template, type }) => {
  const f = (o) => new Date(timestamp).toLocaleDateString('en-GB', { timeZone: 'UTC', ...o });
  if (type === 'crosshair') return f({ weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
  if (template === 'YYYY') return f({ year: 'numeric' });
  return template === 'MM-DD' || template === 'YYYY-MM-DD' ? f({ day: 'numeric', month: 'short' }) : f({ month: 'short', year: 'numeric' });
};

/**
 * The stock chart. `data` is /api/stock (daily bars; weeks and months are made here, so switching is instant).
 * `marks`  [{date, text, color, above}]  scan signals, buys and sells
 * `levels` [{value, text, color}]        your buy, your stop, a pivot
 * Settings and drawings are kept in this browser; drawings per stock.
 */
export default function StockChart({ data, marks, levels, tools, footer }) {
  const box = useRef(null);
  const shell = useRef(null);
  const chart = useRef(null);
  const bars = useRef([]);
  const drawing = useRef(null);                       // id of the drawing being placed
  const undo = useRef({ back: [], fwd: [], now: '[]' });
  const over = useRef(false);
  const loaded = useRef(null);
  const [set, setSet] = useState(() => ({ ...START, ...read('chart:settings', {}) }));
  const [tool, setTool] = useState(null);
  const [picked, setPicked] = useState(null);         // the selected drawing
  const [count, setCount] = useState(0);
  const [hidden, setHidden] = useState(false);
  const change = (patch) => setSet((s) => { const n = { ...s, ...(typeof patch === 'function' ? patch(s) : patch) }; write('chart:settings', n); return n; });
  const daily = useMemo(() => toBars(data), [data]);
  const live = useRef({});
  live.current = { set, key: `chart:draw:${data.symbol}`, daily, picked, tool };
  const paramsOf = (ind) => set.params[`${ind.id}:${set.tf}`] || defaultParams(ind, set.tf);

  // a text note is saved, or dropped if left empty, when you move on from it (declared first, so the chart is still there)
  useEffect(() => (picked?.note ? () => {
    if (!chart.current) return;
    mine().filter((o) => o.name === 'note' && !o.extendData?.trim()).forEach((o) => chart.current.removeOverlay({ id: o.id }));
    keep();
  } : undefined), [picked?.id]);                      // eslint-disable-line react-hooks/exhaustive-deps

  // ---------- the chart itself ----------
  useEffect(() => {
    register();
    const c = init(box.current, { timezone: 'UTC', styles: styles(), formatter: { formatDate: axisDate, formatBigNumber: shortNumber },
      hotkey: { enabled: false }, zoomAnchor: { main: 'cursor', xAxis: 'last_bar' },
      layout: { barSpaceLimit: { min: 0.2, max: 60 }, pane: { height: 96, minHeight: 44 } } });
    chart.current = c;
    c.setDataLoader({ getBars: ({ type, callback }) => callback(type === 'init' ? bars.current : [], false) });
    c.subscribeAction('onIndicatorTooltipFeatureClick', (e) => {
      if (e?.feature?.id === 'remove') change((s) => ({ on: s.on.filter((x) => x !== e.indicator.name) }));
    });
    c.subscribeAction('onPaneDrag', () => {
      const h = {};
      for (const id of live.current.set.on) { const s = c.getSize(`p:${id}`, 'root'); if (s) h[id] = Math.round(s.height); }
      change((s) => ({ heights: { ...s.heights, ...h } }));
    });
    return () => { dispose(c); chart.current = null; loaded.current = null; };
  }, []);                                             // eslint-disable-line react-hooks/exhaustive-deps

  /** Show the last n bars of a range; few bars stay candle-sized instead of filling the screen. */
  const fit = (range = live.current.set.range) => {
    const c = chart.current; const n = barsInRange(bars.current, range);
    const width = c?.getSize(PRICE, 'main')?.width;
    if (!width || !n) return;
    const pad = Math.min(90, width * 0.08);
    c.setBarSpace(Math.max(0.2, Math.min(18, (width - pad) / n)));
    c.setOffsetRightDistance(pad);
    c.overrideYAxis({ paneId: PRICE, name: live.current.set.scale });      // back to automatic height
    c.scrollToRealTime();
  };

  // ---------- drawings ----------
  const pick = (o) => setPicked({ id: o.id, color: o.styles?.line?.color || DRAW_COLORS[0], size: o.styles?.line?.size || 1,
    note: o.name === 'note', text: o.extendData || '' });
  const mine = () => chart.current.getOverlays({ groupId: 'mine' }).filter((o) => o.currentStep === -1);
  const pack = () => mine().filter((o) => o.name !== 'note' || o.extendData?.trim()).map((o) => ({ name: o.name, extendData: o.extendData ?? undefined,
    color: o.styles?.line?.color || DRAW_COLORS[0], size: o.styles?.line?.size || 1,
    points: o.points.map((p) => ({ timestamp: p.timestamp, value: p.value })) }));
  /** Save what is on the chart, with the last close so a later split can be allowed for. */
  const keep = (track = true) => {
    if (!chart.current) return;
    const items = pack(); const text = JSON.stringify(items); const u = undo.current;
    if (track && text !== u.now) { u.back.push(u.now); u.fwd = []; }
    u.now = text; setCount(items.length);
    const d = live.current.daily; const last = d[d.length - 1];
    write(live.current.key, items.length ? { ref: { date: toDate(last.timestamp), close: last.close }, items } : null);
  };
  const handlers = {
    onDrawEnd: ({ overlay }) => {
      drawing.current = null; setTool(null); pick(overlay);
      setTimeout(() => { chart.current?.overrideOverlay({ id: overlay.id, styles: drawStyles(DRAW_COLORS[0]) }); keep(); }, 0);   // repaints the finished shape
    },
    onPressedMoveEnd: () => { setTimeout(keep, 0); },
    onSelected: ({ overlay }) => pick(overlay),
    onClick: ({ overlay }) => pick(overlay),          // also when it was the last one picked
    onDeselected: () => setPicked(null),
    onRightClick: (e) => { e.preventDefault?.(); pick(e.overlay); },
  };
  const add = (o) => chart.current.createOverlay({ ...o, ...handlers, groupId: 'mine', paneId: PRICE, zLevel: 5 });
  const show = (items) => {
    chart.current.removeOverlay({ groupId: 'mine' });
    setPicked(null);
    items.forEach(({ color, size, ...o }) => add({ ...o, visible: !hidden, styles: drawStyles(color, size) }));
  };
  const step = (from, to) => {
    const u = undo.current;
    if (!u[from].length) return;
    u[to].push(u.now);
    const text = u[from].pop();
    show(JSON.parse(text)); u.now = text; keep(false);
  };
  const cancel = () => {
    if (drawing.current) chart.current.removeOverlay({ id: drawing.current });
    drawing.current = null; setTool(null);
  };
  const toggleHidden = () => { const h = !hidden; setHidden(h); setPicked(null); chart.current.overrideOverlay({ groupId: 'mine', visible: !h }); };
  const start = (id) => {
    cancel(); setPicked(null);
    if (hidden) toggleHidden();
    setTool(id);
    drawing.current = add({ name: id, mode: live.current.set.magnet ? 'weak_magnet' : 'normal', styles: drawStyles(DRAW_COLORS[0]) });
  };
  const restyle = (patch) => {
    const n = { ...picked, ...patch }; setPicked(n);
    chart.current.overrideOverlay({ id: n.id, styles: drawStyles(n.color, n.size) }); keep();
  };
  const retext = (text) => { setPicked((p) => ({ ...p, text })); chart.current.overrideOverlay({ id: picked.id, extendData: text }); };
  const remove = () => { const p = live.current.picked; if (!p) return; chart.current.removeOverlay({ id: p.id }); setPicked(null); keep(); };
  const clear = () => { cancel(); chart.current.removeOverlay({ groupId: 'mine' }); setPicked(null); keep(); };

  // ---------- data, then everything that hangs on it ----------
  const heikin = set.type === 'heikin';
  useEffect(() => {
    const c = chart.current;
    const plain = resample(daily, set.tf);
    bars.current = heikin ? heikinAshi(plain) : plain;
    const [, , name, type] = FRAMES.find(([id]) => id === set.tf);
    c.setPeriod({ type, span: 1 });
    c.setSymbol({ ticker: `${data.symbol} · ${name}${heikin ? ' · Heikin Ashi (averaged prices)' : ''}`, pricePrecision: 2, volumePrecision: 0 });
    fit();
    if (loaded.current !== data) {                    // another stock, or fresh prices: its own drawings
      loaded.current = data;
      cancel();
      show(rebase(read(live.current.key, null), daily));
      undo.current = { back: [], fwd: [], now: JSON.stringify(pack()) };
      setCount(mine().length);
    }
  }, [daily, set.tf, heikin]);                        // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const type = heikin ? 'candle_solid' : set.type === 'line' ? 'area' : set.type;
    chart.current.setStyles({ candle: { type, area: { backgroundColor: set.type === 'line' ? 'transparent' : styles().candle.area.backgroundColor } } });
  }, [set.type]);                                     // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { chart.current.overrideYAxis({ paneId: PRICE, name: set.scale }); }, [set.scale]);

  useEffect(() => {
    const c = chart.current;
    for (const ind of INDICATORS) {
      const id = `i:${ind.id}`; const has = c.getIndicators({ id }).length > 0; const want = set.on.includes(ind.id);
      const calcParams = paramsOf(ind);
      if (has && !want) c.removeIndicator({ id });
      else if (has) c.overrideIndicator({ id, name: ind.id, calcParams });
      else if (want && ind.on === 'price') c.createIndicator({ id, name: ind.id, calcParams, paneId: PRICE }, true);
      else if (want) {
        c.createIndicator({ id, name: ind.id, calcParams, paneId: `p:${ind.id}` });
        if (set.heights[ind.id]) c.setPaneOptions({ id: `p:${ind.id}`, height: set.heights[ind.id] });
      }
    }
  }, [set.on, set.params, set.tf]);                   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const c = chart.current; const all = bars.current;
    c.removeOverlay({ groupId: 'known' });
    if (!set.marks || !all.length) return;
    const common = { groupId: 'known', lock: true, paneId: PRICE };
    for (const above of [false, true]) {
      const side = (marks || []).filter((k) => Boolean(k.above) === above && k.date >= data.first_date)
        .map((k) => ({ ...k, bar: all[barAt(all, k.date)] })).filter((k) => k.bar).map((k) => ({ ...k, at: k.bar.timestamp, price: above ? k.bar.high : k.bar.low }));
      side.forEach((k, nth) => c.createOverlay({ ...common, name: 'mark', zLevel: 1, extendData: { ...k, side, nth },
        points: [{ timestamp: k.at, value: k.price }] }));
    }
    (levels || []).forEach((l) => c.createOverlay({ ...common, name: 'level', zLevel: 0, extendData: l,
      points: [{ timestamp: all[all.length - 1].timestamp, value: l.value }] }));
  }, [marks, levels, set.marks, daily, set.tf, heikin]);     // eslint-disable-line react-hooks/exhaustive-deps

  // ---------- keyboard ----------
  const act = useRef({});
  act.current = { start, cancel, remove, step };
  useEffect(() => {
    const down = (e) => {
      if (typing(e.target) || document.querySelector('.modal-backdrop') || !shell.current?.getClientRects().length) return;
      const a = act.current; const k = e.key.toLowerCase(); const c = chart.current;
      if (e.key === 'Escape') { if (live.current.tool) { a.cancel(); e.preventDefault(); } else if (live.current.picked) { setPicked(null); e.preventDefault(); } return; }
      if ((k === 'delete' || k === 'backspace') && live.current.picked) { a.remove(); e.preventDefault(); return; }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (k === 'z' || k === 'y')) {
        e.preventDefault();
        if (k === 'y' || e.shiftKey) a.step('fwd', 'back'); else a.step('back', 'fwd');
        return;
      }
      if (e.altKey && !e.ctrlKey && !e.metaKey) {
        const t = TOOLS.find((x) => x.key && e.code === `Key${x.key.toUpperCase()}`);
        if (t) { e.preventDefault(); a.start(t.id); }
        return;
      }
      if (e.ctrlKey || e.metaKey || !over.current) return;
      const move = { ArrowLeft: 5, ArrowRight: -5 }[e.key];
      if (move) { e.preventDefault(); c.scrollByDistance(move * Math.max(8, c.getBarSpace().bar)); }
      if (e.key === '+' || e.key === '=' || e.key === '-') { e.preventDefault(); c.zoomAtCoordinate(e.key === '-' ? 0.8 : 1.25); }
    };
    document.addEventListener('keydown', down);
    return () => document.removeEventListener('keydown', down);
  }, []);

  const picture = () => {
    const a = document.createElement('a');
    a.href = chart.current.getConvertPictureUrl(true, 'png', C.bg);
    a.download = `${data.symbol}_${set.tf}_${toDate(daily[daily.length - 1].timestamp)}.png`;
    a.click();
  };
  const goTo = (date) => {
    const i = date ? barAt(bars.current, date) : -1; const c = chart.current;
    if (i < 0) return;
    const shown = c.getSize(PRICE, 'main').width / c.getBarSpace().bar;
    c.scrollToDataIndex(Math.min(bars.current.length - 1, Math.round(i + shown / 2)));
  };
  const toggle = (id) => change((s) => ({ on: s.on.includes(id) ? s.on.filter((x) => x !== id) : [...s.on, id] }));
  const setParams = (ind, text) => {
    const v = readParams(ind, text);
    if (!v) return false;
    change((s) => ({ params: { ...s.params, [`${ind.id}:${s.tf}`]: v } }));
    return true;
  };

  return (
    <div className="tv" ref={shell} onMouseEnter={() => { over.current = true; }} onMouseLeave={() => { over.current = false; }}>
      <div className="tv-top" role="toolbar" aria-label="Chart settings">
        <div className="tv-group" role="group" aria-label="Candle length">
          {FRAMES.map(([id, short, name]) => <button key={id} type="button" className={set.tf === id ? 'on' : ''} aria-pressed={set.tf === id}
            title={`${name} candles`} onClick={() => change({ tf: id })}>{short}</button>)}</div>
        <Menu label={<>{ICON.candles}<span className="tv-word">{TYPES.find(([id]) => id === set.type)[1]}</span></>} title="Chart type">
          {(close) => TYPES.map(([id, name]) => <button key={id} type="button" className={set.type === id ? 'on' : ''}
            onClick={() => { change({ type: id }); close(); }}>{name}</button>)}</Menu>
        <Menu label={<>{ICON.indicators}<span className="tv-word">Indicators</span></>} title="Indicators" wide>
          {() => <>
            {[['On the price', (i) => i.on === 'price'], ['In their own pane', (i) => i.on !== 'price']].map(([head, f]) => (
              <React.Fragment key={head}><div className="tv-menu-head">{head}</div>
                {INDICATORS.filter(f).map((ind) => <IndicatorRow key={ind.id + set.tf} ind={ind} on={set.on.includes(ind.id)} value={paramsOf(ind)}
                  onToggle={() => toggle(ind.id)} onParams={(t) => setParams(ind, t)} />)}</React.Fragment>))}
            <button type="button" className="tv-reset" onClick={() => change({ on: START.on, params: {}, heights: {} })}>Back to the standard set</button>
          </>}</Menu>
        <Menu label={<span>{SCALES.find(([id]) => id === set.scale)[1]} scale</span>} title="Price scale. Log shows equal percentage moves as equal heights.">
          {(close) => SCALES.map(([id, name]) => <button key={id} type="button" className={set.scale === id ? 'on' : ''}
            onClick={() => { change({ scale: id }); close(); }}>{name}</button>)}</Menu>
        <button type="button" className={set.marks ? 'on' : ''} aria-pressed={set.marks} onClick={() => change({ marks: !set.marks })}
          title="Scan signals, your buys and sells, and your stop">{ICON.flag}<span className="tv-word">Signals</span></button>
        <span className="tv-gap" />
        <button type="button" onClick={() => step('back', 'fwd')} disabled={!undo.current.back.length} title="Undo drawing (Ctrl+Z)" aria-label="Undo drawing">{ICON.undo}</button>
        <button type="button" onClick={() => step('fwd', 'back')} disabled={!undo.current.fwd.length} title="Redo drawing (Ctrl+Y)" aria-label="Redo drawing">{ICON.redo}</button>
        <button type="button" onClick={picture} title="Save as a picture" aria-label="Save as a picture">{ICON.camera}</button>
        {tools}
      </div>
      <div className="tv-mid">
        <div className="tv-draw" role="toolbar" aria-label="Drawing tools" aria-orientation="vertical">
          <button type="button" className={tool ? '' : 'on'} onClick={cancel} title="Cursor (Esc)" aria-label="Cursor">{ICON.cursor}</button>
          {TOOLS.map((t) => <button key={t.id} type="button" className={tool === t.id ? 'on' : ''} aria-label={t.label} aria-pressed={tool === t.id}
            title={`${t.label}${t.key ? ` (Alt+${t.key.toUpperCase()})` : ''}`} onClick={() => (tool === t.id ? cancel() : start(t.id))}>{ICON[t.id]}</button>)}
          <hr />
          <button type="button" className={set.magnet ? 'on' : ''} aria-pressed={set.magnet} onClick={() => change({ magnet: !set.magnet })}
            title="Magnet: new drawings snap to open, high, low and close" aria-label="Magnet">{ICON.magnet}</button>
          <button type="button" className={hidden ? 'on' : ''} aria-pressed={hidden} onClick={toggleHidden} disabled={!count}
            title={hidden ? 'Show drawings' : 'Hide drawings'} aria-label="Hide drawings">{ICON.eye}</button>
          <button type="button" onClick={clear} disabled={!count} title="Remove all drawings (Ctrl+Z brings them back)" aria-label="Remove all drawings">{ICON.trash}</button>
        </div>
        <div className="tv-canvas">
          <div ref={box} className={`tv-box ${tool ? 'drawing' : ''}`} role="img" aria-label={`${data.symbol} price chart`} />
          {picked && !tool && <div className="tv-float" role="toolbar" aria-label="Selected drawing">
            {picked.note && <input key={picked.id} autoFocus maxLength={80} value={picked.text} placeholder="Type your note" aria-label="Note text"
              onChange={(e) => retext(e.target.value)} onBlur={() => keep()} onKeyDown={(e) => (e.key === 'Enter' || e.key === 'Escape') && setPicked(null)} />}
            {DRAW_COLORS.map((x) => <button key={x} type="button" className={`tv-dot ${picked.color === x ? 'on' : ''}`} style={{ '--dot': x }}
              onClick={() => restyle({ color: x })} aria-label={`Colour ${x}`} />)}
            {!picked.note && [1, 2, 3].map((n) => <button key={n} type="button" className={picked.size === n ? 'on' : ''} onClick={() => restyle({ size: n })}
              title={`Thickness ${n}`} aria-label={`Thickness ${n}`}><i style={{ height: n }} /></button>)}
            <button type="button" onClick={remove} title="Delete (Del)" aria-label="Delete drawing">{ICON.trash}</button></div>}
        </div>
      </div>
      <div className="tv-foot">
        <div className="tv-group" role="group" aria-label="Time span">
          {RANGES.map(([id, name]) => <button key={id} type="button" className={set.range === id ? 'on' : ''} aria-pressed={set.range === id}
            onClick={() => { change({ range: id }); fit(id); }}>{name}</button>)}</div>
        <label className="tv-goto" title="Jump to a date"><span>Go to</span>
          <input type="date" min={data.first_date} max={toDate(daily[daily.length - 1].timestamp)} onChange={(e) => goTo(e.target.value)} /></label>
        <span className="tv-gap" />
        {footer}
      </div>
    </div>
  );
}

function IndicatorRow({ ind, on, value, onToggle, onParams }) {
  const shown = value.join(', ');
  const [text, setText] = useState(shown);
  const [bad, setBad] = useState(false);
  useEffect(() => { setText(shown); setBad(false); }, [shown]);
  const save = () => setBad(!onParams(text));
  return (
    <div className="tv-ind">
      <label><input type="checkbox" checked={on} onChange={onToggle} />{ind.label}</label>
      {ind.hint && <input className={bad ? 'bad' : ''} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} aria-invalid={bad}
        onKeyDown={(e) => e.key === 'Enter' && save()} title={bad ? `Enter ${ind.hint} as numbers` : ind.hint} aria-label={`${ind.label}: ${ind.hint}`} />}
    </div>
  );
}
