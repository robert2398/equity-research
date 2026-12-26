import React, { useEffect, useRef, useState } from 'react';

const svg = (d, extra) => <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} />{extra}</svg>;
const dot = (x, y) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.6" fill="currentColor" stroke="none" />;

export const ICON = {
  cursor: svg('M10 3v14M3 10h14'),
  segment: svg('M4 15 16 5', [dot(4, 15), dot(16, 5)]),
  rayLine: svg('M4 15 18 4', [dot(4, 15), dot(10, 10.3)]),
  horizontalStraightLine: svg('M2 10h16', dot(10, 10)),
  verticalStraightLine: svg('M10 2v16', dot(10, 10)),
  parallelStraightLine: svg('M3 11 14 3M6 17 17 9'),
  fibonacciLine: svg('M3 4h14M3 8.5h14M3 12h14M3 16h14'),
  box: svg('M4 5h12v10H4z', [dot(4, 5), dot(16, 15)]),
  brush: svg('M3 14c3-8 5 3 8-3s4-6 6-7'),
  note: svg('M4 5h12M10 5v11M8 16h4'),
  measure: svg('M10 3v14M7 6l3-3 3 3M7 14l3 3 3-3M3 3h3M3 17h3'),
  magnet: svg('M5 4v6a5 5 0 0 0 10 0V4M5 7.5h3M12 7.5h3M8 4v6a2 2 0 0 0 4 0V4M5 4h3M12 4h3'),
  eye: svg('M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5z', dot(10, 10)),
  trash: svg('M4 6h12M8 6V4h4v2M6 6l.7 10h6.6L14 6M9 9v4M11 9v4'),
  candles: svg('M6 3v3M6 13v4M14 3v4M14 14v3M4 6h4v7H4zM12 7h4v7h-4z'),
  indicators: svg('M3 14 7 8l4 4 6-8M3 17h14'),
  flag: svg('M5 17V4h9l-2 3 2 3H5'),
  undo: svg('M7 5 4 8l3 3M4 8h7a4 4 0 0 1 0 8H8'),
  redo: svg('M13 5l3 3-3 3M16 8H9a4 4 0 0 0 0 8h3'),
  camera: svg('M3 6.5h3L7.5 4h5L14 6.5h3V16H3z', <circle cx="10" cy="11" r="2.6" />),
  full: svg('M3 7V3h4M13 3h4v4M17 13v4h-4M7 17H3v-4'),
  list: svg('M4 5h12M4 10h12M4 15h12'),
};

/** A button that opens a small panel; closes on a click elsewhere, Escape, or close(). */
export function Menu({ label, title, wide, children }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === 'Escape') { setOpen(false); ref.current?.querySelector('button')?.focus(); } };
    document.addEventListener('pointerdown', away, true);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away, true); document.removeEventListener('keydown', esc); };
  }, [open]);
  return (
    <div className="tv-menu" ref={ref}>
      <button type="button" className={open ? 'on' : ''} aria-expanded={open} title={title} onClick={() => setOpen(!open)}>{label}<span className="tv-caret" aria-hidden="true">▾</span></button>
      {open && <div className={`tv-pop ${wide ? 'wide' : ''}`}>{children(() => setOpen(false))}</div>}
    </div>
  );
}
