import React, { lazy, Suspense, useEffect, useRef, useState } from 'react';
import Icons from './Icons.jsx';
import PageLoading from './PageLoading.jsx';

const Dashboard = lazy(() => import('./App.jsx'));
const ChatInterface = lazy(() => import('./ChatInterface.jsx'));
const DataExplorer = lazy(() => import('./DataExplorer.jsx'));

class PageBoundary extends React.Component {
  state = {failed:false};
  static getDerivedStateFromError() { return {failed:true}; }
  render() {
    return this.state.failed ? <div className="page-loading" role="alert"><p>This page could not load. Your saved chats remain on this device.</p><button className="chat-primary" onClick={()=>location.reload()}>Reload page</button></div> : this.props.children;
  }
}

export function ChatIcon({ name, ...props }) {
  return <svg aria-hidden="true" {...props}><use href={`#${name}`} /></svg>;
}

export default function Workspace() {
  const hashView = () => ['explorer', 'analyst'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard';
  const [view, setView] = useState(hashView);
  const [visited, setVisited] = useState(view === 'dashboard');
  const [explorerVisited, setExplorerVisited] = useState(view === 'explorer');
  const [analystVisited, setAnalystVisited] = useState(view === 'analyst');
  const [menuOpen, setMenuOpen] = useState(false);
  const info = useRef(null);
  useEffect(() => {
    const changed = () => {
      const next = hashView();
      setView(next); if (next === 'dashboard') setVisited(true); if (next === 'explorer') setExplorerVisited(true); if (next === 'analyst') setAnalystVisited(true);
    };
    window.addEventListener('hashchange', changed);
    return () => window.removeEventListener('hashchange', changed);
  }, []);
  function navigate(next) {
    setMenuOpen(false);
    setView(next); if (next === 'dashboard') setVisited(true); if (next === 'explorer') setExplorerVisited(true); if (next === 'analyst') setAnalystVisited(true);
    location.hash = next;
  }
  useEffect(() => {
    document.title = `${{dashboard:'Dashboard',explorer:'Data Explorer',analyst:'Pip · AI Analyst'}[view]} · Samoa Drought`;
  }, [view]);
  return <div className="monitoring-workspace"><Icons />
  <div className="mobile-workspace-bar"><span>American Samoa · Drought monitoring</span><button className="icon-button" aria-label="Toggle navigation" aria-expanded={menuOpen} aria-controls="workspace-sidebar" onClick={() => setMenuOpen(!menuOpen)}><ChatIcon name={menuOpen ? 'close' : 'sidebar'} /></button></div>
  <aside className={`workspace-header ${menuOpen ? 'is-open' : ''}`} id="workspace-sidebar" aria-label="Application navigation">
    <a className="workspace-brand" href="#dashboard" onClick={() => navigate('dashboard')}>
      <svg className="island-emblem" viewBox="0 0 140 60" aria-hidden="true"><path d="m9 45 27-29 18 14L76 4l28 31 25 10" fill="#6faea9" stroke="#aeddd6"/><path d="m42 40 34-36 19 35" fill="#c9db87" stroke="#f1f5c9"/><path d="m65 17 11-13 11 16-12-5Z" fill="#faf6ce" stroke="none"/><path d="M3 48c27 8 38-15 62-11s32 19 69 8M16 54c28 6 35-11 55-8s27 13 54 5" fill="none" stroke="#7ed1cd" strokeWidth="3"/></svg><strong>American Samoa<br />Drought Decision<br />Dashboard</strong>
    </a>
    <nav className="workspace-switch" aria-label="Workspace view">
      <button className={view === 'dashboard' ? 'active' : ''} aria-current={view === 'dashboard' ? 'page' : undefined} onClick={() => navigate('dashboard')}><ChatIcon name="dashboard" />Dashboard</button>
      <button className={view === 'explorer' ? 'active' : ''} aria-current={view === 'explorer' ? 'page' : undefined} onClick={() => navigate('explorer')}><ChatIcon name="chart" />Data Explorer</button>
      <button className={view === 'analyst' ? 'active' : ''} aria-current={view === 'analyst' ? 'page' : undefined} onClick={() => navigate('analyst')}><ChatIcon name="pip" />AI Analyst</button>
    </nav>
    <svg className="sidebar-landscape" viewBox="0 0 200 250" preserveAspectRatio="none" aria-hidden="true"><path d="M0 80 25 67 50 82 76 54 110 85 143 65 175 91 200 79V250H0Z" fill="#245865"/><path d="m0 126 33-24 41 34 40-23 39 35 47-22v124H0Z" fill="#1b4c58"/><path d="m0 174 39-21 43 27 38-16 39 32 41-18v72H0Z" fill="#123e49"/><path d="m0 217 47-15 50 17 51-11 52 16v26H0Z" fill="#0b303b"/></svg>
    <button className="workspace-about" onClick={() => { setMenuOpen(false); info.current.showModal(); }}><ChatIcon name="info" />About</button>
  </aside>
  <div className="workspace-content">
    <div className="workspace-page" hidden={view !== 'dashboard'}>{visited && <PageBoundary><Suspense fallback={<PageLoading label="Loading dashboard" />}><Dashboard /></Suspense></PageBoundary>}</div>
    <div className="workspace-page" hidden={view !== 'explorer'}>{explorerVisited && <PageBoundary><Suspense fallback={<PageLoading label="Loading Data Explorer" />}><DataExplorer visible={view === 'explorer'} /></Suspense></PageBoundary>}</div>
    <div className="workspace-page" hidden={view !== 'analyst'}>{analystVisited && <PageBoundary><Suspense fallback={<PageLoading label="Loading Pip" />}><ChatInterface visible={view === 'analyst'} onExplorer={() => navigate('explorer')} /></Suspense></PageBoundary>}</div>
  </div>
    <dialog className="workspace-dialog" ref={info}><form method="dialog"><h2>About this application</h2><p>Dashboard and Data Explorer use database observations. Data Explorer supports observation queries, charts, and CSV downloads. AI Analyst connects to the routed AI agent for analysis, research and visualizations. Explorer history clears on page reload; Analyst messages are saved on this device; server follow-up sessions expire after inactivity or an API restart.</p><button className="chat-primary">Close</button></form></dialog>
  </div>;
}
