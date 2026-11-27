import React, { useEffect, useMemo, useRef, useState } from 'react';
import { downloadExplorerData, exportSelection, previewExplorerExport, saveExplorerCsv } from './explorerApi.js';
import { completedLocalDate } from './data.js';

export default function ExplorerExport({ overview, onClose }) {
  const dialog = useRef(null), download = useRef(null);
  const [start, setStart] = useState(overview.completed_days ? overview.start_date : completedLocalDate());
  const [end, setEnd] = useState(overview.end_date);
  const [stations, setStations] = useState(overview.stations.filter(s => s.status === 'active').map(s => s.code));
  const [variables, setVariables] = useState(overview.variables.slice(0, 3).map(v => v.code));
  const [resolution, setResolution] = useState('daily'), [preview, setPreview] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false), [loading, setLoading] = useState(false);
  const scope = useMemo(() => ({ start_date: start, end_date: end, station_codes: stations, variable_codes: variables, resolution }), [start, end, stations, variables, resolution]);
  const key = JSON.stringify(scope);
  const days = (new Date(end + 'T00:00:00Z') - new Date(start + 'T00:00:00Z')) / 86400000 + 1;
  const invalid = !start || !end ? 'Choose both dates.' : days < 1 || days > 366 ? 'Choose an inclusive period of 1–366 days.' : start < '1900-01-01' || end > completedLocalDate() ? 'Choose completed local days on or after 1900-01-01.' : !stations.length || !variables.length ? 'Choose at least one station and one variable.' : stations.length > 50 || variables.length > 10 ? 'Choose up to 50 stations and 10 variables per download.' : '';
  useEffect(() => { dialog.current.showModal(); return () => download.current?.abort(); }, []);
  useEffect(() => {
    const controller = new AbortController(); let current = true;
    setPreview(null); setError(''); setLoading(!invalid);
    if (invalid) return () => controller.abort();
    const timer = setTimeout(() => previewExplorerExport(scope, { signal: controller.signal }).then(result => { if (current) setPreview(result); }).catch(e => { if (current && e.name !== 'AbortError') setError(e.message); }).finally(() => { if (current) setLoading(false); }), 300);
    return () => { current = false; clearTimeout(timer); controller.abort(); };
  }, [key, invalid]);
  function toggle(value, items, setter) { setter(items.includes(value) ? items.filter(item => item !== value) : [...items, value]); }
  async function run(event) {
    event.preventDefault(); if (!preview || invalid || busy || JSON.stringify(exportSelection(preview.scope)) !== key) return;
    download.current = new AbortController(); setBusy(true); setError('');
    try { const blob = await downloadExplorerData(preview.scope, { signal: download.current.signal }); saveExplorerCsv(blob, preview.scope); }
    catch (e) { if (e.name !== 'AbortError') setError(e.message); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} className="ex-export-dialog" aria-labelledby="ex-export-title" onCancel={event => { event.preventDefault(); onClose(); }} onClick={event => { if (event.target === dialog.current) onClose(); }}><form onSubmit={run}>
    <header className="ex-drawer-head"><div><div className="ex-kicker">INDEPENDENT DATA EXPORT</div><h2 id="ex-export-title">Download data</h2><p>No chat question required</p></div><button type="button" className="ex-button" onClick={onClose} aria-label="Close export panel">×</button></header>
    <div className="ex-drawer-body"><section className="ex-card ex-pad"><h3>Date range</h3><div className="ex-form-grid"><label>Start date<input type="date" value={start} min="1900-01-01" max={completedLocalDate()} onChange={e => setStart(e.target.value)} required /></label><label>End date<input type="date" value={end} min="1900-01-01" max={completedLocalDate()} onChange={e => setEnd(e.target.value)} required /></label></div></section>
      <section className="ex-card ex-pad"><div className="ex-between"><h3>Stations</h3><button type="button" className="ex-button small" onClick={() => setStations(stations.length === overview.stations.length ? [] : overview.stations.map(s => s.code))}>{stations.length === overview.stations.length ? 'Clear all' : 'Select all'}</button></div><div className="ex-checks">{overview.stations.map(s => <label key={s.code}><input type="checkbox" checked={stations.includes(s.code)} onChange={() => toggle(s.code, stations, setStations)} /><span>{s.name}<small>{s.status}</small></span></label>)}</div></section>
      <section className="ex-card ex-pad"><div className="ex-between"><h3>Variables</h3><button type="button" className="ex-button small" onClick={() => setVariables(variables.length === overview.variables.length ? [] : overview.variables.map(v => v.code))}>{variables.length === overview.variables.length ? 'Clear all' : 'Select all'}</button></div><div className="ex-checks">{overview.variables.map(v => <label key={v.code}><input type="checkbox" checked={variables.includes(v.code)} onChange={() => toggle(v.code, variables, setVariables)} /><span>{v.name}<small>{v.unit}</small></span></label>)}</div></section>
      <section className="ex-card ex-pad"><h3>Resolution and format</h3><div className="ex-form-grid"><label>Temporal resolution<select value={resolution} onChange={e => setResolution(e.target.value)}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label><label>Export format<select aria-label="Export format"><option>CSV · UTF-8</option></select></label></div><p className="ex-muted">Aggregations follow variable metadata. Incomplete periods include observed and expected day counts.</p></section>
      <div className="ex-banner" aria-live="polite"><h3>Selection preview</h3>{loading ? <p>Checking database records…</p> : preview ? <><strong className="ex-preview-count">{preview.total_rows.toLocaleString()} rows</strong><p>{stations.length} stations · {variables.length} variables · {resolution}</p><p>{start} through {end}</p><p>{preview.missing_rows} unavailable · {preview.partial_rows} partial periods · Every matching row included</p></> : <p>Select a valid scope to preview the export.</p>}</div>
      {(invalid || error) && <div className="ex-notice error" role="alert">{invalid || error}</div>}
      <p className="ex-muted">Supported station-variable pairs only. Missing rows remain empty in CSV. Maximum 50,000 expected daily records per selection; reduce the scope for larger requests.</p>
    </div><footer className="ex-drawer-footer"><button className="ex-button primary" disabled={!!invalid || loading || busy || !preview?.total_rows || JSON.stringify(exportSelection(preview.scope)) !== key}>{busy ? 'Preparing CSV…' : 'Download complete CSV'}</button></footer>
  </form></dialog>;
}
