import React, { useEffect, useState } from 'react';
import { fetchBreadthHistory, fetchBullStart } from '../api.js';
import BreadthPanels from '../components/BreadthPanels.jsx';
import BreadthHistory, { BreadthConfirmation } from '../components/BreadthHistory.jsx';
import { Fold, MarketBar, PageHead, niceDate } from '../components/ui.jsx';

/** Market breadth day by day. The 200-day number is the one every page and scan uses. */
export default function Breadth() {
  const [d, setD] = useState(null);
  const [track, setTrack] = useState(null);
  useEffect(() => {
    fetchBreadthHistory().then((x) => setD(x && Array.isArray(x.rows) ? x : { error: x?.error || 'no rows' })).catch((e) => setD({ error: e.message }));
    fetchBullStart().then(setTrack);
  }, []);
  if (!d) return <div className="loading">Loading market breadth…</div>;
  if (d.error) return <div className="panel"><h1>Breadth</h1><p>The breadth history is missing. Run <code>python daily.py</code>.</p></div>;
  return (
    <div>
      <PageHead title="Breadth" sub={`How many NSE main-board stocks are above their averages. Prices to ${niceDate(d.as_of)}.`} />
      {track?.status && <MarketBar ladder={track.status} />}
      <div style={{ height: 14 }} />
      <BreadthHistory data={d} />
      <BreadthPanels breadth={d.charts || {}} />
      <Fold title="Short-term check on the 50-day averages">
        <p className="small">A faster and noisier test that the Bear reversal scan uses. It says nothing about the start of a bull run.</p>
        <BreadthConfirmation confirmation={d.confirmation} />
      </Fold>
    </div>
  );
}
