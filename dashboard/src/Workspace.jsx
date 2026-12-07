import React, { useEffect, useRef, useState } from 'react';
import Dashboard from './App.jsx';
import ChatInterface from './ChatInterface.jsx';
import Icons from './Icons.jsx';
import DataExplorer from './DataExplorer.jsx';

export function ChatIcon({ name, ...props }) {
  return <svg aria-hidden="true" {...props}><use href={`#${name}`} /></svg>;
}

export default function Workspace() {
  const hashView = () => ['explorer', 'analyst'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard';
  const [view, setView] = useState(hashView);
  const [visited, setVisited] = useState(view === 'dashboard');
  const [explorerVisited, setExplorerVisited] = useState(view === 'explorer');
  const [menuOpen, setMenuOpen] = useState(false);
  const [dashboardTarget, setDashboardTarget] = useState(null);
  const info = useRef(null);
  useEffect(() => {
    const changed = () => {
      const next = hashView();
      setView(next); if (next === 'dashboard') setVisited(true); if (next === 'explorer') setExplorerVisited(true);
    };
    window.addEventListener('hashchange', changed);
    return () => window.removeEventListener('hashchange', changed);
  }, []);
  function navigate(next) {
    setMenuOpen(false);
    setView(next); if (next === 'dashboard') setVisited(true); if (next === 'explorer') setExplorerVisited(true);
    location.hash = next;
  }
  useEffect(() => {
    if (view === 'dashboard' && dashboardTarget) {
      const frame = requestAnimationFrame(() => { const target = document.getElementById(dashboardTarget); if (target?.tagName === 'DETAILS') target.open = true; target?.scrollIntoView({ block:'start' }); setDashboardTarget(null); });
      return () => cancelAnimationFrame(frame);
    }
  }, [view, dashboardTarget]);
  function openDashboardSection(id) { navigate('dashboard'); setDashboardTarget(id); }
  return <div className="monitoring-workspace"><Icons />
  <div className="mobile-workspace-bar"><span>American Samoa · Drought monitoring</span><button className="icon-button" aria-label="Toggle navigation" aria-expanded={menuOpen} aria-controls="workspace-sidebar" onClick={() => setMenuOpen(!menuOpen)}><ChatIcon name={menuOpen ? 'close' : 'sidebar'} /></button></div>
  <aside className={`workspace-header ${menuOpen ? 'is-open' : ''}`} id="workspace-sidebar" aria-label="Application navigation">
    <a className="workspace-brand" href="#dashboard" onClick={() => navigate('dashboard')}>
      <svg className="island-emblem" viewBox="0 0 140 60" aria-hidden="true"><path d="m9 45 27-29 18 14L76 4l28 31 25 10" fill="#6faea9" stroke="#aeddd6"/><path d="m42 40 34-36 19 35" fill="#c9db87" stroke="#f1f5c9"/><path d="m65 17 11-13 11 16-12-5Z" fill="#faf6ce" stroke="none"/><path d="M3 48c27 8 38-15 62-11s32 19 69 8M16 54c28 6 35-11 55-8s27 13 54 5" fill="none" stroke="#7ed1cd" strokeWidth="3"/></svg><strong>American Samoa<br />Drought Decision<br />Dashboard</strong>
    </a>
    <nav className="workspace-switch" aria-label="Workspace view">
      <button className={view === 'dashboard' ? 'active' : ''} aria-current={view === 'dashboard' ? 'page' : undefined} onClick={() => navigate('dashboard')}><ChatIcon name="dashboard" />Dashboard</button>
      <button className={view === 'explorer' ? 'active' : ''} aria-current={view === 'explorer' ? 'page' : undefined} onClick={() => navigate('explorer')}><ChatIcon name="chart" />Data Explorer</button>
      <button className={view === 'analyst' ? 'active' : ''} aria-current={view === 'analyst' ? 'page' : undefined} onClick={() => navigate('analyst')}><ChatIcon name="sparkles" />AI Analyst</button>
    </nav>
    <nav className="workspace-resources" aria-label="Monitoring resources"><button onClick={() => openDashboardSection('station-network')}><ChatIcon name="pin" />Stations</button><button onClick={() => navigate('explorer')}><ChatIcon name="layers" />Variables</button><button onClick={() => openDashboardSection('report-tools')}><ChatIcon name="file" />Reports</button></nav>
    <svg className="sidebar-landscape" viewBox="0 0 200 250" preserveAspectRatio="none" aria-hidden="true"><path d="M0 80 25 67 50 82 76 54 110 85 143 65 175 91 200 79V250H0Z" fill="#245865"/><path d="m0 126 33-24 41 34 40-23 39 35 47-22v124H0Z" fill="#1b4c58"/><path d="m0 174 39-21 43 27 38-16 39 32 41-18v72H0Z" fill="#123e49"/><path d="m0 217 47-15 50 17 51-11 52 16v26H0Z" fill="#0b303b"/></svg>
    <button className="workspace-about" onClick={() => { setMenuOpen(false); info.current.showModal(); }}><ChatIcon name="info" />About</button>
  </aside>
  <div className="workspace-content">
    <div hidden={view !== 'dashboard'}>{visited && <Dashboard />}</div>
    <div hidden={view !== 'explorer'}>{explorerVisited && <DataExplorer visible={view === 'explorer'} />}</div>
    <div hidden={view !== 'analyst'}><ChatInterface visible={view === 'analyst'} onExplorer={() => navigate('explorer')} /></div>
  </div>
    <dialog className="workspace-dialog" ref={info}><form method="dialog"><h2>About this application</h2><p>Dashboard and Data Explorer use database observations. Data Explorer supports observation queries, charts, and CSV downloads. AI Analyst connects to the routed AI agent for analysis, research and visualizations. Explorer history clears on page reload; Analyst messages are saved on this device; server follow-up sessions expire after inactivity or an API restart.</p><button className="chat-primary">Close</button></form></dialog>
  </div>;
}
