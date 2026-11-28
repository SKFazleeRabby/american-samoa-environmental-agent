import React, { useEffect, useRef, useState } from 'react';
import { completedLocalDate, number, timestamp } from './data.js';
import { downloadExplorerData, exploreData, loadExplorerOverview, loadExplorerPage, saveExplorerCsv } from './explorerApi.js';
import ExplorerChart from './ExplorerChart.jsx';
import ExplorerMap from './ExplorerMap.jsx';
import ExplorerExport from './ExplorerExport.jsx';
import '../explorer.css';

const Icon = ({ name }) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;
const prompts = ['Show rainfall trends for Aasu over the last 30 days', 'Compare temperature across all stations this week', 'Show the relationship between temperature and humidity', 'Which stations have incomplete reporting coverage this week?'];

function ExplorationResult({ item, onExport }) {
  const result = item.result;
  const [type, setType] = useState(result.scope.chart_type), [data, setData] = useState(result.data), [loading, setLoading] = useState(false), [error, setError] = useState('');
  const [view, setView] = useState('data');
  const tabButtons = useRef([]);
  const request = useRef(null), article = useRef(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { article.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }); }, []);
  async function page(next, size = data.page_size) {
    request.current?.abort(); const controller = new AbortController(); request.current = controller; setLoading(true); setError('');
    try { const value = await loadExplorerPage(result.scope, next, size, { signal: controller.signal }); if (!controller.signal.aborted) setData(value); }
    catch (e) { if (e.name !== 'AbortError') setError(e.message); }
    finally { if (request.current === controller) setLoading(false); }
  }
  const names = Object.fromEntries(result.stations.map(s => [s.code, s.name]));
  function navigateTabs(event, index) {
    const key = event.key;
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(key)) return;
    event.preventDefault();
    const next = key === 'Home' ? 0 : key === 'End' ? 1 : 1 - index;
    setView(next ? 'chart' : 'data'); tabButtons.current[next]?.focus();
  }
  return <><div className="ex-user-message">{item.question}</div><article className="ex-card ex-answer" ref={article}>
    <div className="ex-between"><div><h2>{result.variables.map(v => v.name).join(' & ')}</h2><p className="ex-muted">{result.stations.map(s => s.name).join(', ')} · {result.scope.start_date} to {result.scope.end_date} · Pacific/Pago_Pago</p></div><button className="ex-button small" onClick={() => onExport(result.scope)}><Icon name="download" />Download CSV · {data.total_rows.toLocaleString()} rows</button></div>
    <section className="ex-result-summary"><h3 className="ex-sr-only">Summary</h3><p>{result.summary}</p></section>
    <div className="ex-result-tabs" role="tablist" aria-label="Result view">{['data', 'chart'].map((tab, index) => <button key={tab} type="button" ref={node => { tabButtons.current[index] = node; }} role="tab" id={`${item.id}-${tab}-tab`} aria-controls={`${item.id}-${tab}`} aria-selected={view === tab} tabIndex={view === tab ? 0 : -1} onClick={() => setView(tab)} onKeyDown={event => navigateTabs(event, index)}>{tab === 'data' ? 'Data' : 'Chart'}</button>)}</div>
    <section role="tabpanel" id={`${item.id}-data`} aria-labelledby={`${item.id}-data-tab`} hidden={view !== 'data'} aria-busy={loading}><div className="ex-between"><h3>Observations</h3><label className="ex-chart-select">Rows per page<select value={data.page_size} disabled={loading} onChange={e => page(1, Number(e.target.value))}>{[8, 25, 50, 100].map(n => <option key={n}>{n}</option>)}</select></label></div>{error && <div className="ex-notice error" role="alert">{error}</div>}
      <div className="ex-table-wrap"><table><thead><tr><th>Date (SST)</th><th>Station</th><th>Variable</th><th>Value</th><th>Unit</th><th>Availability</th><th>Completeness</th></tr></thead><tbody>{data.rows.map(row => <tr key={`${row.period}/${row.station_code}/${row.variable_code}`}><td>{row.period}</td><td>{row.station_name}</td><td>{row.variable_name}</td><td>{number(row.value, 2)}</td><td>{row.unit}</td><td>{row.status}</td><td>{row.completeness_pct == null ? '—' : `${number(row.completeness_pct, 2)}%`}</td></tr>)}</tbody></table>{!data.rows.length && <div className="ex-empty">No observations for this selection. Try another period or station.</div>}</div>
      <div className="ex-between ex-pagination"><span>{loading ? 'Loading page…' : `Page ${data.page} of ${data.total_pages} · ${data.total_rows.toLocaleString()} matching rows`}</span><div className="ex-row"><button className="ex-button small" disabled={loading || data.page <= 1} onClick={() => page(data.page - 1)}>Previous</button><button className="ex-button small" disabled={loading || data.page >= data.total_pages} onClick={() => page(data.page + 1)}>Next</button></div></div>
    </section>
    <section role="tabpanel" id={`${item.id}-chart`} aria-labelledby={`${item.id}-chart-tab`} hidden={view !== 'chart'}><div className="ex-between"><h3>Chart</h3><label className="ex-chart-select">Chart type<select value={type} onChange={e => setType(e.target.value)}><option value="bar">Daily bars</option><option value="line">Time-series line</option><option value="compare">Station comparison</option>{result.variables.length > 1 && <option value="scatter">Scatterplot</option>}</select></label></div><ExplorerChart result={result} type={type} /><p className="ex-muted">Chart visibility does not change the records or download.</p></section>
    <details className="ex-result-methods"><summary>Station summary and methods</summary><h3>Summary data table</h3><div className="ex-table-wrap"><table><thead><tr><th>Station</th><th>Variable</th><th>Statistic</th><th>Value</th><th>Coverage</th><th>Observed / expected</th></tr></thead><tbody>{result.summary_table.map(row => <tr key={`${row.station_code}/${row.variable_code}`}><td>{names[row.station_code]}</td><td>{row.variable_name}</td><td>{row.aggregation}</td><td>{number(row.value, 2)} {row.unit}</td><td>{number(row.coverage_percent, 0)}%</td><td>{row.observed_days} / {row.expected_days}{row.status !== 'ok' && <span className="ex-cell-note">{row.status}</span>}</td></tr>)}</tbody></table></div><h3>Detailed analysis</h3>{result.detailed_analysis.map((text, i) => <p key={i}>{text}</p>)}</details><p className="ex-muted">Downloads include all {data.total_rows.toLocaleString()} matching rows.</p>
  </article></>;
}

export default function DataExplorer({ visible }) {
  const [overview, setOverview] = useState(null), [loading, setLoading] = useState(true), [error, setError] = useState(''), [revision, setRevision] = useState(0);
  const [showInactive, setShowInactive] = useState(false);
  const [focused, setFocused] = useState(null), [question, setQuestion] = useState(''), [history, setHistory] = useState([]), [querying, setQuerying] = useState(false), [queryError, setQueryError] = useState('');
  const [exportOpen, setExportOpen] = useState(false), [downloadStatus, setDownloadStatus] = useState('');
  const prompt = useRef(null), query = useRef(null), download = useRef(null), exportButton = useRef(null);
  const pendingStation = useRef(null);
  useEffect(() => {
    const controller = new AbortController(); let current = true; setLoading(true); setError('');
    const timer = setTimeout(() => loadExplorerOverview({ signal: controller.signal }).then(data => { if (current) setOverview(data); }).catch(e => { if (current && e.name !== 'AbortError') setError(e.message); }).finally(() => { if (current) setLoading(false); }), 180);
    return () => { current = false; clearTimeout(timer); controller.abort(); };
  }, [revision]);
  useEffect(() => () => { query.current?.abort(); download.current?.abort(); }, []);
  useEffect(() => { if (visible && prompt.current) { prompt.current.style.height = 'auto'; prompt.current.style.height = Math.min(150, prompt.current.scrollHeight) + 'px'; } }, [question, visible]);
  async function ask(text = question) {
    if (!text.trim() || querying || !overview) return;
    query.current?.abort(); const controller = new AbortController(); query.current = controller; setQuerying(true); setQueryError('');
    const previous = history.at(-1)?.result.scope;
    const stationContext = previous ? pendingStation.current : focused;
    try { const result = await exploreData(text.trim(), previous, stationContext, { signal: controller.signal }); if (!controller.signal.aborted) { setHistory(items => [...items, { id: crypto.randomUUID(), question: text.trim(), result }]); setQuestion(''); if (pendingStation.current === stationContext) pendingStation.current = null; } }
    catch (e) { if (e.name !== 'AbortError') setQueryError(e.message); }
    finally { if (query.current === controller) setQuerying(false); }
  }
  async function exportResult(scope) {
    download.current?.abort(); const controller = new AbortController(); download.current = controller; setDownloadStatus('Preparing complete result CSV…');
    try { const blob = await downloadExplorerData(scope, { signal: controller.signal }); if (!controller.signal.aborted) { saveExplorerCsv(blob, scope); setDownloadStatus('Complete result CSV downloaded. Every matching page is included.'); } }
    catch (e) { if (e.name !== 'AbortError') setDownloadStatus(e.message); }
  }
  const selected = overview?.stations.find(s => s.code === focused);
  const active = overview?.stations.filter(s => s.status === 'active') || [];
  const scope = history.at(-1)?.result.scope;
  function selectStation(code) { setFocused(code); pendingStation.current = code; }
  const contextText = selected ? `Station context: ${selected.name}. Mention another station to change scope.` : scope ? `${scope.station_codes.length} stations · ${scope.variable_codes.join(', ')} · ${scope.start_date} to ${scope.end_date}` : 'Name a variable, station, and period';
  return <div className="data-explorer"><main className="ex-shell">
    <div className="ex-between"><div><h1>Data Explorer</h1><p className="ex-muted">Station observations · Pacific/Pago_Pago</p></div><div className="ex-row"><button className="ex-button" disabled={loading} onClick={() => setRevision(n => n + 1)}>Refresh</button><button className="ex-button primary" ref={exportButton} disabled={!overview} onClick={() => setExportOpen(true)}>Download data</button></div></div>
    {error && <div className="ex-notice error" role="alert">{error}<button className="ex-button small" onClick={() => setRevision(n => n + 1)}>Retry</button></div>}
    {loading && !overview && <div className="ex-empty" role="status">Loading this week’s station observations…</div>}
    {overview && <><div className="ex-period"><strong>Week of {overview.start_date} to {overview.week_end}</strong><span>{overview.completed_days ? `Completed days through ${overview.end_date}` : 'No completed days this week'}</span></div>
      <p className="ex-counts">{active.length} active stations · {overview.reporting_station_codes.length} reporting this week · {overview.stations.length} registered stations</p>
      <section className="ex-card ex-pad ex-inventory"><div className="ex-between"><h2>This week’s observations</h2><span className="ex-muted">Select a variable to view its records</span></div>
        <div className="ex-table-wrap"><table aria-label="Current week variable summary"><thead><tr><th>Variable</th><th>Value</th><th>Unit</th><th>Statistic</th><th>Observed / expected station-days</th><th>Coverage</th></tr></thead><tbody>{overview.summaries.map(v => <tr key={v.variable_code}><td><button className="ex-variable-link" disabled={querying || !overview.completed_days} aria-label={`View ${v.variable_name} data this week`} onClick={() => ask(`Show ${v.variable_name.toLowerCase()} this week`)}>{v.variable_name}</button></td><td>{number(v.value, 2)}</td><td>{v.unit}</td><td>{{ sum: 'Total', mean: 'Mean', min: 'Minimum', max: 'Maximum' }[v.aggregation] || v.aggregation}</td><td>{v.observed_days} / {v.expected_days}</td><td>{v.coverage_percent === null ? 'Not available' : `${number(v.coverage_percent, 0)}%`}</td></tr>)}</tbody></table></div>
        <details className="ex-methods"><summary>Coverage and calculation notes</summary>{overview.notices.map(note => <p key={note}>{note}</p>)}<p>Latest stored measurement: {overview.latest_observed_at ? timestamp(overview.latest_observed_at) : 'Unavailable'}. Inventory updated: {timestamp(overview.generated_at)}.</p></details></section>
      <section className="ex-card ex-pad"><div className="ex-between"><div><h2>Monitoring stations</h2><p className="ex-muted">Select a station for your next query.</p></div><div className="ex-row"><label className="ex-map-filter"><input type="checkbox" checked={showInactive} onChange={event => setShowInactive(event.target.checked)} />Include inactive</label><button className="ex-button small" onClick={() => selectStation(null)}>Clear station scope</button></div></div><div className="ex-map-grid"><div><ExplorerMap stations={showInactive ? overview.stations : active} reporting={overview.reporting_station_codes} selected={focused} onSelect={selectStation} /><div className="ex-row ex-map-legend"><span className="ex-dot" />Active · Reporting <span className="ex-dot delayed" />Active · Not reporting this week <span className="ex-dot inactive" />Inactive</div></div><div><div className="ex-between"><h3>Station registry</h3><span className="ex-badge">{showInactive ? overview.stations.length : active.length} stations</span></div><div className="ex-station-list">{(showInactive ? [...active, ...overview.stations.filter(s => s.status !== 'active')] : active).map(s => { const status = s.status !== 'active' ? 'inactive' : overview.reporting_station_codes.includes(s.code) ? 'reporting' : 'delayed'; return <button className={`ex-station ${focused === s.code ? 'selected' : ''}`} key={s.code} onClick={() => selectStation(s.code)}><span className="ex-row"><i className={`ex-dot ${status === 'reporting' ? '' : status}`} /><span><strong>{s.name}</strong><small>{s.code}</small></span></span><span className={`ex-badge ${status === 'reporting' ? 'good' : status === 'delayed' ? 'warn' : ''}`}>{status === 'reporting' ? 'Reporting' : status === 'delayed' ? 'No data this week' : 'Inactive'}</span></button>; })}</div></div></div><p className="ex-scope-note">{selected ? `Selected station: ${selected.name}` : 'Query a station by selecting it here or naming it in your question.'}</p></section>
    </>}
    <section><div className="ex-between"><div><h2>Query results</h2></div><button className="ex-button small" disabled={!history.length || querying} onClick={() => { setHistory([]); setQueryError(''); }}>Clear results</button></div><div className="ex-conversation">{history.length ? history.map(item => <ExplorationResult key={item.id} item={item} onExport={exportResult} />) : <div className="ex-empty"><strong>No queries yet</strong><p>Select a variable above or enter a question below.</p></div>}{querying && <div className="ex-notice" role="status">Resolving your question and reading database observations…<button className="ex-button small" onClick={() => { query.current?.abort(); setQuerying(false); }}>Cancel</button></div>}{queryError && <div className="ex-notice error" role="alert">{queryError}</div>}</div></section>
    {downloadStatus && <div className="ex-notice" role="status">{downloadStatus}</div>}
  </main>
    <div className="ex-floating" hidden={!visible || exportOpen}><div className="ex-float-inner"><div className="ex-chips">{prompts.map(text => <button key={text} className="ex-chip" disabled={querying || !overview} onClick={() => ask(text)}>{text === prompts[0] ? 'Aasu rainfall · 30 days' : text === prompts[1] ? 'Compare temperatures' : text === prompts[2] ? 'Temperature vs humidity' : 'Check coverage'}</button>)}</div><form className="ex-composer" onSubmit={event => { event.preventDefault(); ask(); }}><label className="ex-sr-only" htmlFor="ex-prompt">Ask your data</label><textarea ref={prompt} id="ex-prompt" value={question} maxLength={2000} placeholder="Example: Compare rainfall at Aasu and Afono over the last 30 days" onChange={event => setQuestion(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); ask(); } }} /><div className="ex-between"><span className="ex-context"><Icon name="sparkles" />{contextText}</span><button className="ex-button primary" disabled={querying || !overview || !question.trim()}>{querying ? 'Running…' : 'Run query'}</button></div></form><p className="ex-composer-hint">Enter to run · Shift+Enter for a new line</p></div></div>
    {exportOpen && overview && <ExplorerExport overview={overview} onClose={() => { setExportOpen(false); requestAnimationFrame(() => exportButton.current?.focus()); }} />}
  </div>;
}
