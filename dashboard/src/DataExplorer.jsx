import React, { useEffect, useRef, useState } from 'react';
import { completedLocalDate, dateLabel, number, timestamp } from './data.js';
import { downloadExplorerData, exploreData, loadExplorerOverview, loadExplorerPage, saveExplorerCsv } from './explorerApi.js';
import ExplorationResult from './ExplorerResult.jsx';
import { ExplorerTopBar, WeeklyGlance, AskPanel } from './ExplorerPanels.jsx';
import DateRangePicker from './DateRangePicker.jsx';
import { explorerErrorMessage, explorerQueryContext, queryShareUrl, readSavedQueries, readSharedQuery, saveQuery } from './explorerPresentation.js';
import ExplorerMap from './ExplorerMap.jsx';
import ExplorerExport from './ExplorerExport.jsx';
import ExplorerComposer from './ExplorerComposer.jsx';
import '../explorer.css';

const Icon = ({ name }) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;

export default function DataExplorer({ visible }) {
  const [overview, setOverview] = useState(null), [loading, setLoading] = useState(true), [error, setError] = useState(''), [revision, setRevision] = useState(0);
  const [shared] = useState(() => readSharedQuery(location.search));
  const [overviewDates,setOverviewDates] = useState(null);
  const [saved,setSaved] = useState(() => { try { return readSavedQueries(localStorage); } catch { return []; } });
  const [shareLink,setShareLink] = useState('');
  const browse = useRef(null), shareDialog = useRef(null), pendingScope = useRef(shared?.scope || null);
  const [showInactive, setShowInactive] = useState(false);
  const [focused, setFocused] = useState(null), [question, setQuestion] = useState(shared?.question || ''), [history, setHistory] = useState([]), [querying, setQuerying] = useState(false), [queryError, setQueryError] = useState('');
  const [exportOpen, setExportOpen] = useState(false), [downloadStatus, setDownloadStatus] = useState('');
  const [dockActive,setDockActive] = useState(false), [dockHeight,setDockHeight] = useState(190);
  const [completion,setCompletion] = useState(null), [failedQuestion,setFailedQuestion] = useState('');
  const askPanel = useRef(null), dockPrompt = useRef(null), dock = useRef(null), revealed = useRef(null);
  const prompt = useRef(null), query = useRef(null), download = useRef(null), exportButton = useRef(null);
  const pendingStation = useRef(null);
  useEffect(() => {
    const controller = new AbortController(); let current = true; setLoading(true); setError('');
    const timer = setTimeout(() => loadExplorerOverview({ signal: controller.signal, dates: overviewDates }).then(data => { if (current) setOverview(data); }).catch(e => { if (current && e.name !== 'AbortError') setError(e.message); }).finally(() => { if (current) setLoading(false); }), 180);
    return () => { current = false; clearTimeout(timer); controller.abort(); };
  }, [revision, overviewDates?.start, overviewDates?.end]);
  useEffect(() => () => { query.current?.abort(); download.current?.abort(); }, []);
  useEffect(() => {
    if (!visible || !askPanel.current) return;
    const observer = new IntersectionObserver(entries=>setDockActive(entries[0].boundingClientRect.bottom < 80), {threshold:[0,1],rootMargin:'-80px 0px 0px 0px'});
    observer.observe(askPanel.current);
    return ()=>observer.disconnect();
  },[visible]);
  useEffect(() => {
    if (!dock.current) return;
    const observer = new ResizeObserver(entries=>setDockHeight(entries[0].borderBoxSize?.[0]?.blockSize || entries[0].contentRect.height));
    observer.observe(dock.current);
    return ()=>observer.disconnect();
  },[dockActive,visible]);
  useEffect(() => { if (visible) [prompt.current,dockPrompt.current].filter(Boolean).forEach(input=>{input.style.height='auto';input.style.height=Math.min(130,input.scrollHeight)+'px';}); }, [question, visible,dockActive]);
  function revealResult(id) {
    const element = document.getElementById(`ex-result-${id}`);
    if (!element) return;
    element.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
    element.querySelector('h2')?.focus({preventScroll:true});
  }
  useEffect(()=>{
    if (!visible || !completion || revealed.current === completion.id) return;
    const frame=requestAnimationFrame(()=>{revealResult(completion.id);revealed.current=completion.id;});
    return ()=>cancelAnimationFrame(frame);
  },[completion,visible]);
  function focusPrompt() { (dockActive ? dockPrompt : prompt).current?.focus(); }
  function cancelQuery() { query.current?.abort();query.current=null;setQuerying(false);setDownloadStatus('Query canceled. Your question is kept so you can edit or try again.'); }
  async function ask(text = question) {
    if (!text.trim() || query.current || !overview) return;
    query.current?.abort(); const controller = new AbortController(); query.current = controller; setQuerying(true); setQueryError('');
    setDownloadStatus(''); setCompletion(null);
    const submitted = text.trim();
    const previous = pendingScope.current || history.at(-1)?.result.scope;
    const context = explorerQueryContext(previous);
    const stationContext = previous ? pendingStation.current : focused;
    try { const result = await exploreData(submitted, context, stationContext, { signal: controller.signal }); if (!controller.signal.aborted) { const id=crypto.randomUUID();setHistory(items => [...items, { id, question:submitted, result, createdAt:new Date().toISOString() }]);setCompletion({id,question:submitted,records:result.data.total_rows,sequence:history.length+1});setQuestion(current=>current.trim()===submitted ? '' : current);pendingScope.current = null;if (pendingStation.current === stationContext) pendingStation.current = null; } }
    catch (e) { if (!controller.signal.aborted && e.name !== 'AbortError') {setFailedQuestion(submitted);setQueryError(explorerErrorMessage(e.message));} }
    finally { if (query.current === controller) {setQuerying(false);query.current=null;} }
  }
  async function exportResult(scope) {
    download.current?.abort(); const controller = new AbortController(); download.current = controller; setDownloadStatus('Preparing complete result CSV…');
    try { const blob = await downloadExplorerData(scope, { signal: controller.signal }); if (!controller.signal.aborted) { saveExplorerCsv(blob, scope); setDownloadStatus('Complete result CSV downloaded. Every matching page is included.'); } }
    catch (e) { if (e.name !== 'AbortError') setDownloadStatus(e.message); }
  }
  const selected = overview?.stations.find(s => s.code === focused);
  const active = overview?.stations.filter(s => s.status === 'active') || [];
  const scope = history.at(-1)?.result.scope;
  const dates = overviewDates || {start:overview?.start_date || completedLocalDate(),end:overview?.end_date || completedLocalDate()};
  function selectStation(code) { setFocused(code); pendingStation.current = code; }
  function bookmark(item) { try { const next = saveQuery(localStorage,saved,{question:item.question,scope:item.result.scope}); setSaved(next); setDownloadStatus('Query saved on this device. Open Saved queries to reuse it.'); } catch { setDownloadStatus('The browser could not save this query. Device storage may be unavailable.'); } }
  function restore(item) { setQuestion(item.question); pendingScope.current = item.scope; focusPrompt(); setDownloadStatus('Saved query restored. Run it to load fresh data.'); }
  function share(item) { setShareLink(queryShareUrl(location.href,item.question,item.result.scope)); shareDialog.current.showModal(); }
  async function copyShare() { try { await navigator.clipboard.writeText(shareLink); shareDialog.current.close(); setDownloadStatus('Query link copied. Recipients must be able to access this application.'); } catch { setDownloadStatus('Copy the link from the Share dialog. Clipboard access is unavailable.'); } }
  function openBrowse() { if (browse.current) { browse.current.open = true; browse.current.scrollIntoView({block:'start'}); } }
  const contextText = (selected ? `Station context: ${selected.name}. Mention another station to change scope.` : scope ? `${scope.station_codes.length} stations · ${scope.variable_codes.join(', ')} · ${scope.start_date} to ${scope.end_date}` : 'Chat defaults to the latest available 7 days · Active stations by default') + ' · Chat dates come from your question or earlier chat, independently of the overview.';
  const feedback = {error:queryError,failedQuestion,onRetry:()=>ask(failedQuestion),onEditFailed:()=>{setQuestion(failedQuestion);focusPrompt();},onDismissError:()=>setQueryError(''),onCancel:cancelQuery,completion,onViewResult:revealResult,notice:downloadStatus,onDismissNotice:()=>setDownloadStatus('')};
  return <div className={`data-explorer ex-reference-design ${dockActive ? 'has-explorer-dock' : ''}`} style={{'--ex-dock-height':`${dockHeight}px`}}><ExplorerTopBar /><main className="ex-shell">
    <header className="ex-page-heading"><div className="ex-page-title"><Icon name="search" /><div><h1>Data Explorer</h1><p>Explore, query, and download station observations across American Samoa.</p></div></div><div className="ex-header-actions"><div className="ex-query-date"><span>Overview period</span><DateRangePicker idPrefix="explorer" value={dates} maxDate={completedLocalDate()} onChange={setOverviewDates} /></div><button className="ex-button" disabled={loading} onClick={()=>setRevision(value=>value+1)}><Icon name="refresh" />Refresh</button><button className="ex-button" disabled={loading || !overview} onClick={()=>exportResult({start_date:overview.start_date,end_date:overview.end_date,station_codes:active.map(s=>s.code),variable_codes:overview.variables.map(v=>v.code),resolution:"daily"})}><Icon name="download" />Download overview data</button></div></header>
    {error && <div className="ex-notice error" role="alert">{error}<button className="ex-button small" onClick={()=>setRevision(value=>value+1)}>Retry</button></div>}
    <WeeklyGlance overview={overview} />
    <AskPanel question={question} setQuestion={setQuestion} prompt={prompt} ask={ask} querying={querying} overview={overview} contextText={contextText} panelRef={askPanel} feedback={feedback} docked={dockActive} />
    <div className="ex-tools-row"><button className="ex-button small" disabled={!overview} onClick={openBrowse}><Icon name="filter" />Browse variables &amp; stations</button><button className="ex-button small" ref={exportButton} disabled={!overview} onClick={()=>setExportOpen(true)}><Icon name="download" />Custom data download</button><details className="ex-saved-menu"><summary><Icon name="bookmark" />Saved queries <span>{saved.length}</span></summary><div>{saved.length ? saved.map((item,index)=><button key={index} disabled={querying} onClick={event=>{restore(item);event.currentTarget.closest('details').open=false;}}>{item.question}<small>{item.scope.start_date} to {item.scope.end_date}</small></button>) : <p>Save a successful query to reuse its question and filters on this device.</p>}</div></details></div>
        <section aria-label="Query results"><div className="ex-between ex-history-toolbar"><span>{history.length ? `${history.length} successful ${history.length === 1 ? 'query' : 'queries'}` : 'Explore your observations'}</span><button className="ex-button small" disabled={!history.length || querying} onClick={() => { setHistory([]); setQueryError(''); setCompletion(null); pendingScope.current = null; }}>Clear results</button></div><div className="ex-conversation">{history.length ? history.map((item,index) => <ExplorationResult sequence={index+1} latest={completion?.id === item.id} key={item.id} item={item} onExport={exportResult} onSave={bookmark} onShare={share} saved={saved.some(value=>value.question === item.question && JSON.stringify(value.scope) === JSON.stringify(item.result.scope))} />) : <div className="ex-reference-result ex-results-empty"><div className="ex-section-title"><Icon name="chart" /><div><h2>Results</h2><p>Your answer, visualization, and station data will appear here.</p></div></div><div className="ex-empty"><Icon name="search" /><strong>Start with a question</strong><p>Choose an example above or describe the observations you want to explore.</p></div></div>}</div></section>

    <details className="ex-browse-panel" ref={browse}><summary><Icon name="stations" />Variables &amp; monitoring stations<span>Browse the catalog and set station context</span></summary><div className="ex-browse-content">{overview && <>      <section className="ex-card ex-pad ex-inventory"><div className="ex-between"><h2>This week’s observations</h2><span className="ex-muted">Select a variable to view its records</span></div>
        <div className="ex-table-wrap"><table aria-label="Current week variable summary"><thead><tr><th>Variable</th><th>Value</th><th>Unit</th><th>Statistic</th><th>Observed / expected station-days</th><th>Coverage</th></tr></thead><tbody>{overview.summaries.map(v => <tr key={v.variable_code}><td><button className="ex-variable-link" disabled={querying || !overview.completed_days} aria-label={`View ${v.variable_name} data this week`} onClick={() => ask(`Show ${v.variable_name.toLowerCase()} this week`)}>{v.variable_name}</button></td><td>{number(v.value, 2)}</td><td>{v.unit}</td><td>{{ sum: 'Total', mean: 'Mean', min: 'Minimum', max: 'Maximum' }[v.aggregation] || v.aggregation}</td><td>{v.observed_days} / {v.expected_days}</td><td>{v.coverage_percent === null ? 'Not available' : `${number(v.coverage_percent, 0)}%`}</td></tr>)}</tbody></table></div>
        <details className="ex-methods"><summary>Coverage and calculation notes</summary>{overview.notices.map(note => <p key={note}>{note}</p>)}<p>Latest stored measurement: {overview.latest_observed_at ? timestamp(overview.latest_observed_at) : 'Unavailable'}. Inventory updated: {timestamp(overview.generated_at)}.</p></details></section>
      <section className="ex-card ex-pad"><div className="ex-between"><div><h2>Monitoring stations</h2><p className="ex-muted">Select a station for your next query.</p></div><div className="ex-row"><label className="ex-map-filter"><input type="checkbox" checked={showInactive} onChange={event => setShowInactive(event.target.checked)} />Include inactive</label><button className="ex-button small" onClick={() => selectStation(null)}>Clear station scope</button></div></div><div className="ex-map-grid"><div><ExplorerMap stations={showInactive ? overview.stations : active} reporting={overview.reporting_station_codes} selected={focused} onSelect={selectStation} /><div className="ex-row ex-map-legend"><span className="ex-dot" />Active · Reporting <span className="ex-dot delayed" />Active · Not reporting this week <span className="ex-dot inactive" />Inactive</div></div><div><div className="ex-between"><h3>Station registry</h3><span className="ex-badge">{showInactive ? overview.stations.length : active.length} stations</span></div><div className="ex-station-list">{(showInactive ? [...active, ...overview.stations.filter(s => s.status !== 'active')] : active).map(s => { const status = s.status !== 'active' ? 'inactive' : overview.reporting_station_codes.includes(s.code) ? 'reporting' : 'delayed'; return <button className={`ex-station ${focused === s.code ? 'selected' : ''}`} key={s.code} onClick={() => selectStation(s.code)}><span className="ex-row"><i className={`ex-dot ${status === 'reporting' ? '' : status}`} /><span><strong>{s.name}</strong><small>{s.code}</small></span></span><span className={`ex-badge ${status === 'reporting' ? 'good' : status === 'delayed' ? 'warn' : ''}`}>{status === 'reporting' ? 'Reporting' : status === 'delayed' ? 'No data this week' : 'Inactive'}</span></button>; })}</div></div></div><p className="ex-scope-note">{selected ? `Selected station: ${selected.name}` : 'Query a station by selecting it here or naming it in your question.'}</p></section>
</>}</div></details>
    <footer className="ex-page-footer"><span>American Samoa · Database station observations</span><span>Pacific/Pago_Pago · Missing values are not estimated</span></footer>
  </main>
    {dockActive && visible && <aside ref={dock} className="ex-followup-dock" aria-label="Explorer follow-up composer"><div className="ex-dock-inner"><ExplorerComposer question={question} setQuestion={setQuestion} inputRef={dockPrompt} ask={ask} querying={querying} overview={overview} compact {...feedback} /></div></aside>}
    <a className="ex-analyst-bubble" href="#analyst" aria-label="Open AI Analyst chat"><Icon name="chat" /><span>Chat</span></a>
    <dialog className="ex-share-dialog" ref={shareDialog} aria-labelledby="ex-share-title"><h2 id="ex-share-title">Share this query</h2><p>This link restores the question and filters. Recipients run it to load fresh observations and need access to this application.</p><label>Query link<input readOnly value={shareLink} onFocus={event=>event.target.select()} /></label><div><button className="ex-button" onClick={()=>shareDialog.current.close()}>Close</button><button className="ex-button primary" onClick={copyShare}><Icon name="copy" />Copy link</button></div></dialog>
    {exportOpen && overview && <ExplorerExport overview={overview} dates={dates} onClose={()=>{setExportOpen(false);requestAnimationFrame(()=>exportButton.current?.focus());}} />}
  </div>;
}
