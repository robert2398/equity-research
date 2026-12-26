// KLineCharts set-up: colours, the indicators in math.js, and the drawing tools it does not ship with.
import { getFigureClass, registerFigure, registerIndicator, registerOverlay, utils } from 'klinecharts';
import * as m from './math.js';

const FONT = "'Segoe UI Variable Text', 'Segoe UI', system-ui, sans-serif";
export const C = { bg: '#0f131a', grid: '#1a212c', line: '#232b38', text: '#939db0', bright: '#e4e9f1',
  up: '#2fb574', down: '#ee5570', blue: '#4f8cff', amber: '#e9ab3f', violet: '#c06ad8', cyan: '#3fc1c9', pink: '#ff8fb1' };
export const DRAW_COLORS = [C.bright, C.blue, C.amber, C.up, C.down, C.violet];      // the first is the default: no average uses it
const upDown = (up) => (up ? 'rgba(47,181,116,0.5)' : 'rgba(238,85,112,0.5)');

/** name -> what the Indicators menu shows, and its settings on daily / weekly / monthly bars. */
export const INDICATORS = [
  { id: 'MA', label: 'Moving average', on: 'price', params: { D: [20, 50, 200], W: [10, 30, 40], M: [6, 12, 24] }, hint: 'lengths', many: true },
  { id: 'EMA', label: 'Exponential average', on: 'price', params: { D: [9, 21] }, hint: 'lengths', many: true },
  { id: 'BB', label: 'Bollinger bands', on: 'price', params: { D: [20, 2] }, hint: 'length, width' },
  { id: 'ST', label: 'Supertrend', on: 'price', params: { D: [10, 3] }, hint: 'length, multiplier' },
  { id: 'HL', label: '52-week high and low', on: 'price', params: { D: [252], W: [52], M: [12] }, hint: 'bars' },
  { id: 'VOL', label: 'Volume', params: { D: [20] }, hint: 'average' },
  { id: 'RS', label: 'Strength against Nifty 500', params: { D: [50], W: [10], M: [3] }, hint: 'average' },
  { id: 'RSI', label: 'RSI', params: { D: [14] }, hint: 'length' },
  { id: 'MACD', label: 'MACD', params: { D: [12, 26, 9] }, hint: 'fast, slow, signal' },
  { id: 'STOCH', label: 'Stochastic', params: { D: [14, 3, 3] }, hint: 'length, smoothing, signal' },
  { id: 'ADX', label: 'ADX (trend strength)', params: { D: [14] }, hint: 'length' },
  { id: 'ATR', label: 'ATR (daily range)', params: { D: [14] }, hint: 'length' },
  { id: 'OBV', label: 'On-balance volume', params: { D: [] } },
];
export const defaultParams = (ind, tf) => ind.params[tf] || ind.params.D;
/** "20, 50,200" -> [20, 50, 200]; null when it is not a usable setting. */
export function readParams(ind, text) {
  const v = String(text).split(/[\s,]+/).filter(Boolean).map(Number);
  const want = ind.params.D.length;
  const ok = v.every((x) => Number.isFinite(x) && x > 0 && x <= 1000) && (ind.many ? v.length > 0 && v.length <= 6 : v.length === want);
  if (!ok) return null;
  return v.map((x, i) => ((ind.id === 'BB' || ind.id === 'ST') && i === 1 ? x : Math.max(1, Math.round(x))));
}

const LINES = [C.blue, C.amber, C.violet, C.up, C.cyan, C.pink].map((color) => ({ color, size: 1, style: 'solid', smooth: false, dashedValue: [2, 2] }));
const colored = (color, extra) => () => ({ color, ...extra });
const line = (key, title, color, extra) => ({ key, title, type: 'line', styles: color ? colored(color, extra) : undefined });
const averages = (name) => (params) => params.map((p, i) => ({ key: `m${i}`, title: `${name} ${p} `, type: 'line' }));

/** Dashed guide lines at fixed levels (RSI 30 / 70). False: the normal figures are drawn as well. */
const guides = (levels) => ({ ctx, bounding, yAxis }) => {
  ctx.save(); ctx.strokeStyle = '#3a4659'; ctx.setLineDash([4, 4]); ctx.lineWidth = 1;
  for (const v of levels) {
    const y = Math.round(yAxis.convertToPixel(v)) + 0.5;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(bounding.width, y); ctx.stroke();
  }
  ctx.restore();
  return false;
};

let ready = false;
export function register() {
  if (ready) return;
  ready = true;
  const P = (i) => i.calcParams;
  const multi = (name, short, f) => registerIndicator({ name, shortName: '', series: 'price', precision: 2, calcParams: [20],
    figures: [], regenerateFigures: averages(short),
    createTooltipDataSource: () => ({ name: '', calcParamsText: '' }),      // each line carries its own length
    calc: (b, i) => { const c = b.map((x) => x.close); const all = P(i).map((n) => f(c, n));
      return b.map((_, j) => Object.fromEntries(all.map((a, q) => [`m${q}`, a[j]]))); } });
  multi('MA', 'MA', m.sma);
  multi('EMA', 'EMA', m.ema);
  registerIndicator({ name: 'BB', shortName: 'BB', series: 'price', precision: 2, calcParams: [20, 2],
    figures: [line('up', '', C.cyan), line('mid', '', '#6d7a91'), line('dn', '', C.cyan)], calc: (b, i) => m.bollinger(b, ...P(i)) });
  registerIndicator({ name: 'ST', shortName: 'Supertrend', series: 'price', precision: 2, calcParams: [10, 3],
    figures: [line('rise', '', C.up, { size: 2 }), line('fall', '', C.down, { size: 2 })], calc: (b, i) => m.supertrend(b, ...P(i)) });
  registerIndicator({ name: 'HL', shortName: 'High / low', series: 'price', precision: 2, calcParams: [252],
    figures: [line('hi', '', '#7f8ca3', { style: 'dashed' }), line('lo', '', '#7f8ca3', { style: 'dashed' })], calc: (b, i) => m.highLow(b, ...P(i)) });
  registerIndicator({ name: 'VOL', shortName: 'Volume', series: 'volume', precision: 0, shouldFormatBigNumber: true, minValue: 0, calcParams: [20],
    figures: [{ key: 'v', title: '', type: 'bar', baseValue: 0, styles: ({ data }) => ({ color: upDown(data.current?.up) }) }, line('avg', 'avg ', C.amber)],
    calc: (b, i) => { const a = m.sma(b.map((x) => x.volume), P(i)[0]); return b.map((x, j) => ({ v: x.volume, avg: a[j], up: x.close >= x.open })); } });
  registerIndicator({ name: 'RS', shortName: 'Strength vs Nifty 500', precision: 4, calcParams: [50],
    figures: [line('rs', '', C.blue, { size: 2 }), line('avg', 'avg ', C.amber)],
    calc: (b, i) => { const a = m.sma(b.map((x) => x.rs), P(i)[0]); return b.map((x, j) => ({ rs: x.rs, avg: a[j] })); } });
  registerIndicator({ name: 'RSI', shortName: 'RSI', precision: 1, minValue: 0, maxValue: 100, calcParams: [14],
    figures: [line('rsi', '', C.violet, { size: 2 })], draw: guides([30, 50, 70]),
    calc: (b, i) => m.rsi(b, P(i)[0]).map((rsi) => ({ rsi })) });
  registerIndicator({ name: 'MACD', shortName: 'MACD', precision: 2, calcParams: [12, 26, 9],
    figures: [{ key: 'hist', title: 'hist ', type: 'bar', baseValue: 0, styles: ({ data }) => ({ color: upDown((data.current?.hist ?? 0) >= 0) }) },
      line('macd', '', C.blue), line('signal', 'signal ', C.amber)], calc: (b, i) => m.macd(b, ...P(i)) });
  registerIndicator({ name: 'STOCH', shortName: 'Stochastic', precision: 1, minValue: 0, maxValue: 100, calcParams: [14, 3, 3],
    figures: [line('k', '%K ', C.blue), line('d', '%D ', C.amber)], draw: guides([20, 80]), calc: (b, i) => m.stochastic(b, ...P(i)) });
  registerIndicator({ name: 'ADX', shortName: 'ADX', precision: 1, minValue: 0, calcParams: [14],
    figures: [line('adx', '', C.amber, { size: 2 }), line('pdi', '+DI ', C.up), line('mdi', '−DI ', C.down)], draw: guides([25]), calc: (b, i) => m.adx(b, P(i)[0]) });
  registerIndicator({ name: 'ATR', shortName: 'ATR', precision: 2, minValue: 0, calcParams: [14],
    figures: [line('atr', '', C.cyan)], calc: (b, i) => m.atr(b, P(i)[0]).map((atr) => ({ atr })) });
  registerIndicator({ name: 'OBV', shortName: 'OBV', precision: 0, shouldFormatBigNumber: true, calcParams: [],
    figures: [line('obv', '', C.blue)], calc: (b) => m.obv(b).map((obv) => ({ obv })) });

  // ---------- drawing tools ----------
  // lines can be picked up from 6 pixels away; the library wants the pointer within 2
  const Line = getFigureClass('line');
  registerFigure({ name: 'line', draw: (ctx, attrs, st) => new Line({ name: 'line', attrs, styles: st }).draw(ctx),
    checkEventOn: (p, attrs) => [[0, 0], [0, -4], [0, 4], [-4, 0], [4, 0]].some(([x, y]) => utils.checkCoordinateOnLine({ x: p.x + x, y: p.y + y }, attrs)) });
  const box = (a, b) => ({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) });
  const area = { totalStep: 3, needDefaultPointFigure: true, needDefaultXAxisFigure: true, needDefaultYAxisFigure: true };
  registerOverlay({ name: 'box', ...area,
    createPointFigures: ({ coordinates: c }) => (c.length < 2 ? [] : [{ type: 'rect', attrs: box(c[0], c[1]) }]) });
  registerOverlay({ name: 'measure', ...area,
    createPointFigures: ({ chart, coordinates: c, overlay }) => {
      const [p, q] = overlay.points;
      if (c.length < 2 || !p?.value || q?.value == null) return [];
      const d = q.value - p.value; const color = d >= 0 ? C.up : C.down; const b = box(c[0], c[1]);
      const n = Math.round(Math.abs(c[0].x - c[1].x) / chart.getBarSpace().bar);
      const mid = b.x + b.width / 2;
      return [
        { type: 'rect', attrs: b, styles: { style: 'stroke_fill', color: d >= 0 ? 'rgba(47,181,116,0.14)' : 'rgba(238,85,112,0.14)', borderColor: color, borderSize: 1 } },
        { type: 'line', attrs: { coordinates: [{ x: mid, y: c[0].y }, { x: mid, y: c[1].y }] }, styles: { color, size: 1 }, ignoreEvent: true },
        { type: 'text', ignoreEvent: true, styles: { backgroundColor: color, color: '#fff', size: 12, weight: 600 },
          attrs: { x: mid, y: d >= 0 ? b.y - 6 : b.y + b.height + 6, align: 'center', baseline: d >= 0 ? 'bottom' : 'top',
            text: `${d >= 0 ? '+' : '−'}${Math.abs((100 * d) / p.value).toFixed(1)}%   ₹${Math.abs(d).toFixed(2)}   ${n} bar${n === 1 ? '' : 's'}` } }];
    } });
  registerOverlay({ name: 'note', totalStep: 2, needDefaultPointFigure: false, needDefaultXAxisFigure: true, needDefaultYAxisFigure: true,
    createPointFigures: ({ coordinates: c, overlay }) => [{ type: 'text', attrs: { x: c[0].x, y: c[0].y, text: overlay.extendData || 'Type your note', baseline: 'middle' } }] });

  // ---------- what the scans and your ledger know; never part of your drawings ----------
  registerOverlay({ name: 'mark', totalStep: 2, needDefaultPointFigure: false,
    createPointFigures: ({ coordinates: [c], overlay: { extendData: e }, xAxis, yAxis }) => {
      const s = e.above ? -1 : 1;                     // e.side: every mark on this side of the bars, so labels can make room
      const y = m.place(e.side.map((k) => ({ x: xAxis.convertTimestampToPixel(k.at), y: yAxis.convertToPixel(k.price) + s * 8, w: utils.calcTextWidth(k.text, 11, 600, FONT) + 10 })), s)[e.nth];
      return [
        { type: 'polygon', ignoreEvent: true, styles: { style: 'fill', color: e.color },
          attrs: { coordinates: [{ x: c.x, y }, { x: c.x - 5, y: y + s * 7 }, { x: c.x + 5, y: y + s * 7 }] } },
        { type: 'text', ignoreEvent: true, styles: { color: e.ink || '#fff', backgroundColor: e.color, size: 11, weight: 600, paddingTop: 2, paddingBottom: 2, paddingLeft: 5, paddingRight: 5, borderRadius: 3 },
          attrs: { x: c.x, y: y + s * 7, text: e.text, align: 'center', baseline: e.above ? 'bottom' : 'top' } }];
    } });
  registerOverlay({ name: 'level', totalStep: 2, needDefaultPointFigure: false,
    createPointFigures: ({ coordinates: [c], bounding, overlay: { extendData: e } }) => [
      { type: 'line', ignoreEvent: true, attrs: { coordinates: [{ x: 0, y: c.y }, { x: bounding.width, y: c.y }] }, styles: { color: e.color, style: 'dashed', dashedValue: [6, 4], size: 1 } },
      { type: 'text', ignoreEvent: true, attrs: { x: bounding.width - 6, y: c.y - 2, text: e.text, align: 'right', baseline: 'bottom' },
        styles: { color: e.color, backgroundColor: 'rgba(15,19,26,0.8)', size: 11, weight: 600, paddingLeft: 4, paddingRight: 4, paddingTop: 1, paddingBottom: 1 } }],
    createYAxisFigures: ({ coordinates: [c], bounding, overlay }) => ({ type: 'text', ignoreEvent: true,
      attrs: { x: 0, y: c.y, text: overlay.points[0].value.toFixed(2), align: 'left', baseline: 'middle', width: bounding.width },
      styles: { color: '#0b0e13', backgroundColor: overlay.extendData.color, size: 11, weight: 600, paddingLeft: 4, paddingRight: 4, paddingTop: 2, paddingBottom: 2, borderRadius: 0 } }) });
}

export const TOOLS = [
  { id: 'segment', label: 'Trend line', key: 't' },
  { id: 'rayLine', label: 'Ray', key: 'r' },
  { id: 'horizontalStraightLine', label: 'Horizontal line', key: 'h' },
  { id: 'verticalStraightLine', label: 'Vertical line', key: 'v' },
  { id: 'parallelStraightLine', label: 'Parallel channel (3 clicks)', key: 'c' },
  { id: 'fibonacciLine', label: 'Fibonacci retracement', key: 'f' },
  { id: 'box', label: 'Rectangle', key: 'b' },
  { id: 'brush', label: 'Brush' },
  { id: 'note', label: 'Text note', key: 'n' },
  { id: 'measure', label: 'Measure move', key: 'm' },
];

/** The line, box and text styles of one drawing in one colour. */
export const drawStyles = (color, size = 1) => ({
  line: { color, size, style: 'solid' },
  rect: { style: 'stroke_fill', color: `${color}22`, borderColor: color, borderSize: size },
  polygon: { color: `${color}22`, borderColor: color, borderSize: size },
  text: { color: color === C.bright || color === C.amber ? '#0b0e13' : '#fff', backgroundColor: `${color}dd`, size: 12, family: FONT, borderSize: 0, paddingLeft: 5, paddingRight: 5, paddingTop: 3, paddingBottom: 3 },
  point: { color, borderColor: `${color}55`, activeColor: color, activeBorderColor: `${color}55` },
});

const axis = { axisLine: { show: true, color: C.line }, tickLine: { show: false }, tickText: { color: C.text, size: 11, family: FONT } };
const crossText = { color: C.bright, backgroundColor: '#34405a', borderColor: '#34405a', size: 11, family: FONT, borderRadius: 2 };
const legendText = { color: C.text, size: 12, family: FONT, marginLeft: 0, marginRight: 8, marginTop: 2, marginBottom: 2 };

export const styles = () => ({
  grid: { horizontal: { color: C.grid, style: 'solid' }, vertical: { color: C.grid, style: 'solid' } },
  candle: {
    bar: { compareRule: 'current_open', upColor: C.up, downColor: C.down, noChangeColor: '#8791a5', upBorderColor: C.up, downBorderColor: C.down,
      noChangeBorderColor: '#8791a5', upWickColor: C.up, downWickColor: C.down, noChangeWickColor: '#8791a5' },
    area: { lineSize: 2, lineColor: C.blue, point: { show: false }, backgroundColor: [{ offset: 0, color: 'rgba(79,140,255,0.02)' }, { offset: 1, color: 'rgba(79,140,255,0.22)' }] },
    priceMark: { high: { color: C.text, textFamily: FONT, textSize: 11 }, low: { color: C.text, textFamily: FONT, textSize: 11 },
      last: { compareRule: 'previous_close', upColor: C.up, downColor: C.down, noChangeColor: '#66718a', text: { size: 11, family: FONT, weight: 600 } } },
    tooltip: { offsetLeft: 8, offsetTop: 6, title: { ...legendText, color: C.bright, size: 13, weight: 600, template: '{ticker}' },
      legend: { ...legendText, defaultValue: '–',
        template: ({ prev, current: b }) => {
          if (!b) return [];
          const first = !prev || prev.timestamp === b.timestamp;
          const chg = first ? null : b.close - prev.close;
          const color = (first ? b.close >= b.open : chg >= 0) ? C.up : C.down;
          const cell = (t, v) => ({ title: { text: t, color: C.text }, value: { text: v, color } });
          return [cell('', new Date(b.timestamp).toLocaleDateString('en-GB', { timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })),
            cell('O ', b.open.toFixed(2)), cell('H ', b.high.toFixed(2)), cell('L ', b.low.toFixed(2)), cell('C ', b.close.toFixed(2)),
            cell('', chg == null ? '' : `${chg >= 0 ? '+' : '−'}${Math.abs(chg).toFixed(2)} (${chg >= 0 ? '+' : '−'}${Math.abs((100 * chg) / prev.close).toFixed(2)}%)`),
            cell('Vol ', m.shortNumber(b.volume))];
        } } },
  },
  indicator: { lines: LINES, lastValueMark: { show: false },
    tooltip: { offsetLeft: 8, offsetTop: 4, title: { ...legendText, showParams: true }, legend: { ...legendText, defaultValue: '–' },
      features: [{ id: 'remove', position: 'right', type: 'path', size: 10, marginLeft: 2, marginTop: 4, marginRight: 10, marginBottom: 0,
        paddingLeft: 3, paddingTop: 3, paddingRight: 3, paddingBottom: 3, borderRadius: 3, color: '#66718a', activeColor: C.bright,
        backgroundColor: 'transparent', activeBackgroundColor: '#34405a', content: { style: 'stroke', path: 'M1 1L9 9M9 1L1 9', lineWidth: 1.4 } }] } },
  xAxis: axis, yAxis: axis,
  separator: { size: 1, color: C.line, activeBackgroundColor: 'rgba(79,140,255,0.25)' },
  crosshair: { horizontal: { line: { color: '#66718a', dashedValue: [4, 3] }, text: crossText }, vertical: { line: { color: '#66718a', dashedValue: [4, 3] }, text: crossText } },
  overlay: drawStyles(DRAW_COLORS[0]),
});
