import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { fetchBundle, fetchDataHealth } from './api.js';
import Overview from './tabs/Overview.jsx';
import Breadth from './tabs/Breadth.jsx';
import Sectors from './tabs/Sectors.jsx';
import Movers from './tabs/Movers.jsx';
import Detail from './tabs/Detail.jsx';
import Candidates from './tabs/Candidates.jsx';
import Replay from './tabs/Replay.jsx';
import RotationBacktest from './tabs/RotationBacktest.jsx';
import MoversBacktest from './tabs/MoversBacktest.jsx';
import BigMovers from './tabs/BigMovers.jsx';
import NextBullWatch from './tabs/NextBullWatch.jsx';
import SignalLedger from './tabs/SignalLedger.jsx';
import IpoWatch from './tabs/IpoWatch.jsx';
import FnoAssistant from './tabs/FnoAssistant.jsx';
import Today from './tabs/Today.jsx';
import MustBuy from './tabs/MustBuy.jsx';
import BullStart from './tabs/BullStart.jsx';
import Sme from './tabs/Sme.jsx';
import Evidence from './tabs/Evidence.jsx';
import Giants from './tabs/Giants.jsx';
import { Chevrons } from './components/ui.jsx';

const SECTIONS = [
  ['Daily', [['today', 'Today'], ['start', 'Bull Start'], ['must', 'Must Buy'], ['ledger', 'Ledger']]],
  ['Find stocks', [['nbull', 'Next Bull'], ['ipo', 'IPO'], ['sme', 'SME'], ['candidates', 'Bear reversal'], ['detail', 'Stock chart']]],
  ['Market', [['overview', 'Overview'], ['breadth', 'Breadth'], ['sectors', 'Sectors'], ['movers', 'Top movers']]],
  ['Intraday', [['fno', 'F&O Assistant']]],
  ['Research', [['evidence', 'Evidence'], ['giants', '100x stocks'], ['replay', 'Week view'], ['rotation', 'Sector rotation'],
    ['bt_movers', 'Past top movers'], ['big_movers', 'Big movers']]],
];
const LABEL = Object.fromEntries(SECTIONS.flatMap(([, items]) => items));
const NEEDS_BUNDLE = new Set(['overview', 'sectors', 'movers', 'detail', 'candidates', 'sme']);
const KITE_PAGES = new Set(['overview', 'sectors', 'movers', 'candidates']);   // built on Kite candles, not the exchange files
const fromHash = () => { const id = window.location.hash.slice(1); return LABEL[id] ? id : null; };

/** Type any NSE symbol, press Enter, get its chart. */
function Jump({ index, onOpen }) {
  const [v, setV] = useState('');
  const go = (e) => { e.preventDefault(); const q = v.trim().toUpperCase(); if (q) { onOpen(q); setV(''); } };
  return (
    <form className="jump" onSubmit={go} role="search">
      <input list="all-symbols" value={v} onChange={(e) => setV(e.target.value)} placeholder="Open a stock…"
        aria-label="Open a stock chart by NSE symbol" spellCheck={false} autoComplete="off" />
      <datalist id="all-symbols">{v.length > 1 && (index || []).filter((x) => x.symbol.startsWith(v.toUpperCase())).slice(0, 12)
        .map((x) => <option key={x.symbol} value={x.symbol}>{x.sector}</option>)}</datalist>
    </form>
  );
}

export default function App() {
  const [tab, setTab] = useState(() => fromHash() || 'today');
  const [bundle, setBundle] = useState(null);
  const [error, setError] = useState(null);
  const [health, setHealth] = useState(null);
  const [focus, setFocus] = useState(null);   // symbol chosen anywhere -> Detail
  const [asOf, setAsOf] = useState(null);     // replay week context for Detail
  const [from, setFrom] = useState(null);     // list tab the chart was opened from (kept mounted)
  const [menu, setMenu] = useState(() => { try { return localStorage.getItem('menu') !== '0'; } catch { return true; } });
  const listScroll = useRef(0);
  const restoreScroll = useRef(null);
  const now = useRef({});
  now.current = { tab, from };

  useEffect(() => {
    fetchBundle().then(setBundle).catch((e) => setError(e.message));
    fetchDataHealth().then((h) => { if (!h.error) setHealth(h); });
  }, []);

  const openStock = (symbol, asof = null) => {
    setFocus(symbol);
    setAsOf(asof);
    if (tab !== 'detail') {                   // from a list: remember it and add a history step
      listScroll.current = window.scrollY;
      setFrom(tab);
      window.history.pushState({ chart: true }, '');
    }
    setTab('detail');
    window.scrollTo(0, 0);
  };

  // back to the list exactly as it was (filters, expanded rows, scroll)
  useEffect(() => {
    if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
    const onPop = () => {
      const { tab: t, from: f } = now.current;
      if (t !== 'detail' || !f) return;
      restoreScroll.current = listScroll.current;
      setTab(f);
      setFrom(null);
    };
    const onHash = () => { const id = fromHash(); if (id) { setFrom(null); setTab(id); window.scrollTo(0, 0); } };
    window.addEventListener('popstate', onPop);
    window.addEventListener('hashchange', onHash);
    return () => { window.removeEventListener('popstate', onPop); window.removeEventListener('hashchange', onHash); };
  }, []);
  useLayoutEffect(() => {
    if (restoreScroll.current != null && tab !== 'detail') {
      window.scrollTo(0, restoreScroll.current);
      restoreScroll.current = null;
    }
  }, [tab]);
  const oldPrices = health && bundle && (new Date(health.as_of) - new Date(bundle.as_of)) / 864e5 > 5;
  const goBack = () => window.history.back();    // -> popstate above (also the browser's Back)
  const goTab = (id) => {
    setFrom(null);
    setTab(id);
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#${id}`);
    window.scrollTo(0, 0);
  };

  const page = (id) => {
    if (NEEDS_BUNDLE.has(id) && !bundle) {
      return <div className="panel">
        <h1>{LABEL[id]}</h1>
        <p className="mut">{error || 'Loading daily scanner data...'}</p>
      </div>;
    }
    switch (id) {
      case 'fno': return <FnoAssistant />;
      case 'today': return <Today bundle={bundle} onOpen={openStock} goTab={goTab} />;
      case 'start': return <BullStart />;
      case 'must': return <MustBuy onOpen={openStock} goTab={goTab} />;
      case 'sme': return <Sme bundle={bundle} onOpen={openStock} />;
      case 'evidence': return <Evidence />;
      case 'giants': return <Giants onOpen={openStock} />;
      case 'nbull': return <NextBullWatch onOpen={openStock} />;
      case 'ledger': return <SignalLedger onOpen={openStock} />;
      case 'ipo': return <IpoWatch onOpen={openStock} />;
      case 'overview': return <Overview bundle={bundle} onOpen={openStock} goTab={goTab} />;
      case 'breadth': return <Breadth />;
      case 'sectors': return <Sectors bundle={bundle} onOpen={openStock} />;
      case 'movers': return <Movers bundle={bundle} onOpen={openStock} />;
      case 'detail': return <Detail bundle={bundle} focus={focus} onOpen={openStock} asOf={asOf}
        clearAsOf={() => setAsOf(null)} back={from ? { label: LABEL[from], onClick: goBack } : null} />;
      case 'candidates': return <Candidates bundle={bundle} onOpen={openStock} />;
      case 'replay': return <Replay onOpen={openStock} />;
      case 'rotation': return <RotationBacktest onOpen={openStock} />;
      case 'bt_movers': return <MoversBacktest onOpen={openStock} />;
      case 'big_movers': return <BigMovers onOpen={openStock} />;
      default: return null;
    }
  };
  const toggleMenu = () => {
    try { localStorage.setItem('menu', menu ? '0' : '1'); } catch { /* private window: works, not remembered */ }
    setMenu(!menu);
  };
  const mounted = tab === 'detail' && from ? [from, 'detail'] : [tab];

  return (
    <div className="app">
      <aside className={`sidebar ${menu ? '' : 'closed'}`}>
        <div className="side-top">
          {menu && <div className="logo">Equity Research<small>NSE multibagger scans</small></div>}
          <button type="button" className="side-toggle" onClick={toggleMenu} aria-expanded={menu}
            title={menu ? 'Hide the menu' : 'Show the menu'} aria-label={menu ? 'Hide the menu' : 'Show the menu'}><Chevrons right={!menu} /></button>
        </div>
        {menu && <>
        <Jump index={bundle?.stocks_index} onOpen={openStock} />
        <nav className="nav" aria-label="Pages">
          {SECTIONS.map(([section, items]) => (
            <div key={section} className="nav-group">
              <div className="nav-title">{section}</div>
              {items.map(([id, label]) => (
                <button key={id} type="button" className={tab === id ? 'active' : ''}
                  aria-current={tab === id ? 'page' : undefined} onClick={() => goTab(id)}>{label}</button>
              ))}
            </div>
          ))}
        </nav>
        <div className="side-foot">Prices to <b>{health?.as_of || bundle?.as_of || (error ? 'unavailable' : '…')}</b>
          {oldPrices && <><br />Market pages to <b className="neg">{bundle.as_of}</b></>}</div>
        </>}
      </aside>
      <main className="main">
        {mounted.map((id) => (
          <div key={id} style={id === tab ? undefined : { display: 'none' }}>
            {oldPrices && KITE_PAGES.has(id) && <div className="alert" style={{ margin: '0 0 16px' }}><b>This page stops at {bundle.as_of}.</b>
              <span>Its prices come from Kite. Run <code>python daily.py</code> and complete the login to refresh it.</span></div>}
            {page(id)}</div>
        ))}
      </main>
    </div>
  );
}
