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
    setView(next); if (next === 'dashboard') setVisited(true); if (next === 'explorer') setExplorerVisited(true);
    location.hash = next;
  }
  return <><Icons /><header className="workspace-header">
    <a className="workspace-brand" href="#dashboard" onClick={() => navigate('dashboard')}>
      <span className="workspace-mark">D</span><span><strong>Drought Decision Dashboard</strong><small>American Samoa · Monitoring & analysis</small></span>
    </a>
    <nav className="workspace-switch" aria-label="Workspace view">
      <button className={view === 'dashboard' ? 'active' : ''} aria-current={view === 'dashboard' ? 'page' : undefined} onClick={() => navigate('dashboard')}>Dashboard</button>
      <button className={view === 'explorer' ? 'active' : ''} aria-current={view === 'explorer' ? 'page' : undefined} onClick={() => navigate('explorer')}>Data Explorer</button>
      <button className={view === 'analyst' ? 'active' : ''} aria-current={view === 'analyst' ? 'page' : undefined} onClick={() => navigate('analyst')}>AI Analyst</button>
    </nav>
    <div className="workspace-meta"><span>American Samoa workspace</span><button className="workspace-info" aria-label="About this workspace" onClick={() => info.current.showModal()}><ChatIcon name="info" /></button></div>
  </header>
    <div hidden={view !== 'dashboard'}>{visited && <Dashboard />}</div>
    <div hidden={view !== 'explorer'}>{explorerVisited && <DataExplorer visible={view === 'explorer'} />}</div>
    <div hidden={view !== 'analyst'}><ChatInterface visible={view === 'analyst'} onExplorer={() => navigate('explorer')} /></div>
    <dialog className="workspace-dialog" ref={info}><form method="dialog"><h2>About this application</h2><p>Dashboard and Data Explorer use database observations. Data Explorer supports observation queries, charts, and CSV downloads. AI Analyst connects to the routed AI agent for analysis, research and visualizations. Explorer history clears on page reload; Analyst messages are saved on this device; server follow-up sessions expire after inactivity or an API restart.</p><button className="chat-primary">Close</button></form></dialog>
  </>;
}
