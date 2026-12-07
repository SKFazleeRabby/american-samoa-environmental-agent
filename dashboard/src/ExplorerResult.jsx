import React, { useEffect, useRef, useState } from 'react';
import { number, dateLabel } from './data.js';
import { loadExplorerPage } from './explorerApi.js';
import ExplorerChart from './ExplorerChart.jsx';
import { rainfallAnswer } from './explorerPresentation.js';
const Icon = ({ name }) => <svg aria-hidden="true"><use href={`#${name}`} /></svg>;

export default function ExplorationResult({ item, onExport, onSave, onShare, saved }) {
  const result = item.result;
  const [type, setType] = useState(result.scope.chart_type), [data, setData] = useState(result.data), [loading, setLoading] = useState(false), [error, setError] = useState('');
  const request = useRef(null), article = useRef(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { article.current?.scrollIntoView({block:'start'}); }, []);
  async function page(next, size = data.page_size) {
    request.current?.abort(); const controller = new AbortController(); request.current = controller; setLoading(true); setError('');
    try { const value = await loadExplorerPage(result.scope, next, size, { signal: controller.signal }); if (!controller.signal.aborted) setData(value); }
    catch (e) { if (e.name !== 'AbortError') setError(e.message); }
    finally { if (request.current === controller) setLoading(false); }
  }
  const names = Object.fromEntries(result.stations.map(s => [s.code, s.name]));
  const rainfall = rainfallAnswer(result);
  return <article className="ex-reference-result" ref={article} aria-label={`Results for ${item.question}`}>
    <header className="ex-result-heading"><div className="ex-section-title"><Icon name="chart" /><div><h2>Results</h2><p>Answer, visualizations, and data for your query.</p></div></div><div className="ex-result-actions"><button className="ex-button primary" onClick={() => onExport(result.scope)}><Icon name="download" />Download data (CSV)</button><button className="ex-button" onClick={() => onSave(item)} disabled={saved} aria-pressed={saved}><Icon name="bookmark" />{saved ? 'Saved' : 'Save query'}</button><button className="ex-button" onClick={() => onShare(item)}><Icon name="share" />Share</button></div></header>
    <div className="ex-query-banner"><Icon name="chat" /><strong>{item.question}</strong></div>
    <div className="ex-query-scope"><span>{result.variables.map(variable => variable.name).join(' · ')}</span><span>{dateLabel(result.scope.start_date)} – {dateLabel(result.scope.end_date)}, {result.scope.end_date.slice(0,4)} · {result.stations.length} stations · Pacific/Pago_Pago</span></div>
    <div className="ex-result-grid"><section className="ex-answer-prose"><h3><Icon name="sparkles" />Answer</h3>{rainfall && <p className="ex-answer-highlight">Recorded station rainfall totals <strong>{number(rainfall.value,1)} {rainfall.unit}</strong> across <strong>{rainfall.stations} reporting stations</strong>. This sums station totals; it is not island-average rainfall.</p>}<p>{result.summary.replace('1 variables','1 variable')}</p><p className="ex-answer-note">Values use available observations. Compare reporting coverage before interpreting station differences.</p></section>
      <section className="ex-result-chart"><div className="ex-between"><h3><Icon name="chart" />{result.variables[0]?.name || 'Observations'}</h3><label className="ex-chart-select">Chart type<select aria-label="Chart type" value={type} onChange={e => setType(e.target.value)}><option value="bar">Daily bars</option><option value="line">Time-series line</option><option value="compare">Station comparison</option>{result.variables.length > 1 && <option value="scatter">Scatterplot</option>}</select></label></div><ExplorerChart result={result} type={type} /><p className="ex-muted">Chart visibility does not change the records or download.</p></section>
      <section className="ex-result-stations"><h3><Icon name="pin" />Results by station</h3><p className="ex-table-caption">Observed statistics and reporting coverage</p><div className="ex-summary-scroll" tabIndex={0} role="region" aria-label="Station results"><div className="ex-table-wrap"><table><thead><tr><th scope="col">Station</th>{result.variables.length > 1 && <th scope="col">Variable</th>}<th scope="col">Statistic</th><th scope="col">Value</th><th scope="col">Coverage</th><th scope="col">Observed / expected</th></tr></thead><tbody>{result.summary_table.filter(row=>row.status !== 'unsupported').map(row => <tr key={`${row.station_code}/${row.variable_code}`}><th scope="row"><span className="ex-station-cell"><Icon name="pin" />{names[row.station_code]}</span></th>{result.variables.length > 1 && <td>{row.variable_name}</td>}<td>{{sum:'Total',mean:'Average',min:'Minimum',max:'Maximum'}[row.aggregation] || row.aggregation}</td><td>{number(row.value, 2)} {row.unit}</td><td>{row.coverage_percent == null ? 'Unavailable' : `${number(row.coverage_percent,0)}%`}</td><td>{row.observed_days} / {row.expected_days}{row.status !== 'ok' && <span className={`ex-coverage-pill ${row.status}`}>{row.status}</span>}</td></tr>)}</tbody></table></div></div></section>
    </div>
    <details className="ex-result-records"><summary>Data <small>({data.total_rows.toLocaleString()} records)</small></summary><div className="ex-records-body" aria-busy={loading}><div className="ex-between"><h3>Observations</h3><label className="ex-chart-select">Rows per page<select aria-label="Rows per page" value={data.page_size} disabled={loading} onChange={e => page(1, Number(e.target.value))}>{[8, 25, 50, 100].map(n => <option key={n}>{n}</option>)}</select></label></div>{error && <div className="ex-notice error" role="alert">{error}</div>}
      <div className="ex-table-wrap"><table><thead><tr><th scope="col">Date (SST)</th><th scope="col">Station</th><th scope="col">Variable</th><th scope="col">Value</th><th scope="col">Unit</th><th scope="col">Availability</th><th scope="col">Completeness</th></tr></thead><tbody>{data.rows.map(row => <tr key={`${row.period}/${row.station_code}/${row.variable_code}`}><td>{row.period}</td><td>{row.station_name}</td><td>{row.variable_name}</td><td>{number(row.value, 2)}</td><td>{row.unit}</td><td>{row.status}</td><td>{row.completeness_pct == null ? '—' : `${number(row.completeness_pct, 2)}%`}</td></tr>)}</tbody></table>{!data.rows.length && <div className="ex-empty">No observations for this selection. Try another period or station.</div>}</div>
      <div className="ex-between ex-pagination"><span>{loading ? 'Loading page…' : `Page ${data.page} of ${data.total_pages} · ${data.total_rows.toLocaleString()} matching rows`}</span><div className="ex-row"><button className="ex-button small" disabled={loading || data.page <= 1} onClick={() => page(data.page - 1)}>Previous</button><button className="ex-button small" disabled={loading || data.page >= data.total_pages} onClick={() => page(data.page + 1)}>Next</button></div></div>
    </div></details>
    <details className="ex-result-methods"><summary>Calculation notes and data limitations</summary>{result.detailed_analysis.map((text,index) => <p key={index}>{text}</p>)}</details>
  </article>;
}
