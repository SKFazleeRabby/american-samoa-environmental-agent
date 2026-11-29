import React, { useEffect, useRef, useState } from 'react';
import { DailyChart, TrendChart, PercentileChart, ComparisonChart, StationRows, WeeklyBars, StationMap, Empty, coverageLabel } from './charts.jsx';
import { rangeDates, localToday, assessmentInRange, dateLabel, timestamp, number, isNumber, statusLabel, categoryColor, stationRows, updatesByVariable } from './data.js';
import { loadStationCsv } from './api.js';
import { useDashboard } from './useDashboard.js';

function Icon({ name }) { return <svg aria-hidden="true"><use href={`#${name}`} /></svg>; }
function Panel({ className, title, subtitle, badge, children, id }) {
  return <article className={`panel ${className}`} id={id}><div className="panel-heading"><div><h2>{title}</h2><p>{subtitle}</p></div>{badge && <span className="badge neutral">{badge}</span>}</div>{children}</article>;
}
function MetricCard({ icon, color, label, metric, children, integer = false, loading }) {
  return <article className="metric"><span className={`metric-icon ${color}`}><Icon name={icon} /></span><div>
    <p>{label}</p><strong>{loading ? '…' : number(metric?.value, integer ? 0 : 1)} <em>{metric?.unit || ''}</em></strong>
    <small title={metric?.note}>{children || (metric ? `${statusLabel(metric.status)}${metric.expected_days ? ` · ${metric.observed_days}/${metric.expected_days} days` : ''}${metric.expected_stations && metric.contributing_stations !== metric.expected_stations ? ` · ${metric.contributing_stations}/${metric.expected_stations} stations` : ''}` : 'Not available')}</small>
    {!children && metric?.expected_station_days > 0 && <small>{coverageLabel(metric)}</small>}
  </div></article>;
}

export default function App() {
  const [dates, setDates] = useState(() => rangeDates(10, localToday()));
  const [selected, setSelected] = useState(null);
  const [revision, setRevision] = useState(0);
  const [stationMenu, setStationMenu] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [dateError, setDateError] = useState('');
  const [toast, setToast] = useState('');
  const [exporting, setExporting] = useState(false);
  const [alertHighlight, setAlertHighlight] = useState(false);
  const dateDialog = useRef(null), toastTimer = useRef(null), alertTimer = useRef(null);
  const { report, preview, catalog, loading, error, catalogError } = useDashboard({ dates, selected, revision });
  const rows = stationRows(report);
  const options = (catalog.length ? catalog : rows.map(row => row.station)).filter(station => !station.analysis_excluded);
  const effectiveSelection = selected ?? report?.metadata.station_codes ?? preview?.metadata.station_codes ?? [];
  const metrics = Object.fromEntries((report?.overview.metrics || preview?.metrics || []).map(metric => [metric.code, metric]));
  const assessmentDay = report ? report.metadata.assessment_date : assessmentInRange(dates);
  const comparison = report?.historical.comparison;
  const range = Math.round((new Date(dates.end) - new Date(dates.start)) / 86400000) + 1;
  const rangeLabel = `${dateLabel(dates.start)} – ${dateLabel(dates.end)}, ${dates.end.slice(0, 4)}`;
  const scopeLabel = report?.metadata.scope === 'selected_stations' ? 'Selected station group' : 'Active station network';
  const deficit = isNumber(comparison?.percent_of_normal) ? comparison.percent_of_normal - 100 : null;
  const deficitText = deficit === null ? 'Comparable baseline unavailable' : `${number(Math.abs(deficit))}% ${deficit < 0 ? 'below' : 'above'} historical mean`;
  const priorities = [...new Set([...(report?.stations.least_rainfall_station_codes || []), ...(report?.stations.longest_dry_spell_station_codes || [])])];
  const stationNames = Object.fromEntries(rows.map(row => [row.station.code, row.station.name]));
  const updates = updatesByVariable(report?.data_status.updates);
  const fallback = <Empty>{loading ? 'Loading database report…' : 'Report unavailable. Check the connection and retry.'}</Empty>;

  useEffect(() => {
    const close = e => { if (!e.target.closest('.filter-wrap')) setStationMenu(false); };
    const escape = e => { if (e.key === 'Escape') setStationMenu(false); };
    document.addEventListener('click', close); document.addEventListener('keydown', escape);
    return () => { document.removeEventListener('click', close); document.removeEventListener('keydown', escape); clearTimeout(toastTimer.current); clearTimeout(alertTimer.current); };
  }, []);

  function notify(message) { setToast(message); clearTimeout(toastTimer.current); toastTimer.current = setTimeout(() => setToast(''), 4000); }
  function toggleStation(code) {
    if (effectiveSelection.includes(code) && effectiveSelection.length === 1) return notify('Keep at least one station selected.');
    setSelected(effectiveSelection.includes(code) ? effectiveSelection.filter(c => c !== code) : [...effectiveSelection, code]);
  }
  function chooseRange(days) { setDates(rangeDates(days, dates.end)); }
  function reset() { setDates(rangeDates(10, localToday())); setSelected(null); setZoom(1); setStationMenu(false); setRevision(n => n + 1); }
  function applyDates(e) {
    e.preventDefault();
    if (e.nativeEvent.submitter?.value === 'cancel') { dateDialog.current.close(); return; }
    const values = new FormData(e.currentTarget);
    try {
      const next = { start: values.get('start'), end: values.get('end') };
      if (!next.start || !next.end || next.start > next.end) throw new Error('Choose an end date on or after the start date.');
      if ((new Date(next.end) - new Date(next.start)) / 86400000 >= 366) throw new Error('Choose a window of 366 days or less.');
      if (next.end > localToday() || next.start < '1900-01-01') throw new Error('Choose dates between January 1, 1900 and today in Samoa.');
      setDateError(''); setDates(next); dateDialog.current.close();
    } catch (error) { setDateError(error.message); }
  }

  async function exportData() {
    setExporting(true);
    try {
      // Use the exact successful report scope, not a later or partially applied selection.
      const filters = { dates: { start: report.metadata.start_date, end: report.metadata.end_date }, selected: report.metadata.station_codes };
      const blob = await loadStationCsv(filters);
      const url = URL.createObjectURL(blob), link = document.createElement('a');
      link.href = url; link.download = `station-rainfall_${filters.dates.start}_${filters.dates.end}.csv`;
      document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      notify(`Station rainfall exported for ${filters.dates.start} to ${filters.dates.end}.`);
    } catch (e) { notify(e.message); } finally { setExporting(false); }
  }

  return <>
    <div className="dashboard-toolbar">
      <span className="toolbar-caption"><Icon name="filter" /> Explore your monitoring network</span>
      <div className="header-actions">
        <button className="control" id="date-button" onClick={() => { setDateError(''); dateDialog.current.showModal(); }}><Icon name="calendar" /><span id="date-label">{rangeLabel}</span><Icon name="chevron" /></button>
        <div className="filter-wrap"><button className="control" id="station-button" onClick={() => setStationMenu(!stationMenu)} aria-expanded={stationMenu} aria-controls="station-menu"><Icon name="filter" /><span>{selected === null ? `All rainfall stations${report ? ` (${effectiveSelection.length})` : ''}` : `${selected.length} selected ${selected.length === 1 ? 'station' : 'stations'}`}</span><Icon name="chevron" /></button>
          <div className="station-menu" id="station-menu" hidden={!stationMenu}><strong>Active station selection</strong><p>Choose stations to compare over the same dates.</p>
            <button className="text-button" onClick={() => { setSelected(null); setStationMenu(false); }}>Use the active rainfall network</button>
            {!options.length && <p>{catalogError || 'Loading station catalog…'}</p>}
            {options.map(station => <label key={station.code}><input type="checkbox" checked={effectiveSelection.includes(station.code)} disabled={loading && selected === null} onChange={() => toggleStation(station.code)} /><span>{station.name}<small>{station.code}</small></span></label>)}
          </div>
        </div>
        <span className="header-divider" />
        <button className="icon-button notification" aria-label="View alerts" onClick={() => { document.getElementById('alerts').scrollIntoView({ behavior: 'smooth', block: 'center' }); setAlertHighlight(true); clearTimeout(alertTimer.current); alertTimer.current = setTimeout(() => setAlertHighlight(false), 1600); }}><Icon name="bell" />{report?.alerts.insights.length > 0 && <span />}</button>
        <button className="icon-button" aria-label="Dashboard information" onClick={() => notify('Database observations · Pacific/Pago_Pago local dates · SPI equivalents are not official drought declarations.')}><Icon name="info" /></button>
        <span className="avatar" aria-label="American Samoa workspace">AS</span>
      </div>
    </div>

    <main className="dashboard" aria-busy={loading}>
      <section className="page-heading"><div><h1>Station overview <span className={`badge ${report ? 'connected-badge' : 'neutral'}`}>{loading ? 'Updating…' : error ? 'Connection issue' : 'Database connected'}</span></h1><p>{scopeLabel} · {range} selected local days · Pacific/Pago_Pago</p></div>
        <div className="view-controls"><div className="segmented" aria-label="Reporting period">{[10, 30, 90].map(days => <button key={days} className={range === days ? 'selected' : ''} aria-pressed={range === days} onClick={() => chooseRange(days)}>{days} days</button>)}</div><button className="text-button" onClick={() => setRevision(n => n + 1)}><Icon name="refresh" />Refresh</button><button className="text-button" id="reset-button" onClick={reset}>Reset</button></div>
      </section>
      {error && <div className="connection-error" role="alert"><Icon name="warning" /><div><strong>Unable to load this report</strong><p>{error}</p></div><button className="control" onClick={() => setRevision(n => n + 1)}>Retry</button></div>}
      {catalogError && <div className="notice" role="status">Station catalog: {catalogError} {report ? 'The map and filters use the current report stations.' : ''}</div>}
      <div className="notice"><Icon name="info" /><span>Available rainfall is reported with coverage. Partial totals do not estimate missing rainfall. Active rainfall stations are selected by default.</span></div>

      <section className="metrics" aria-label="Key conditions">
        <article className="metric"><span className="metric-icon amber"><Icon name="warning" /></span><div><p>Calculated weekly drought status</p><strong className="classification" style={{ color: categoryColor(metrics.drought_classification?.value) }}>{loading ? '…' : metrics.drought_classification?.value === 'None' ? 'Normal / wet' : metrics.drought_classification?.value || '—'}</strong><small>{assessmentDay ? `${assessmentDay} Drought Cond | SPI-3 equivalent | provisional` : 'No Tuesday assessment in this range'}</small></div></article>
        <MetricCard label={`${range}-day available rainfall`} icon="drop" color="blue" metric={metrics.rainfall} loading={loading && !preview}>{coverageLabel(metrics.rainfall)}</MetricCard>
        <MetricCard label="Soil moisture" icon="sun" color="yellow" metric={metrics.soil_moisture} loading={loading && !preview} />
        <MetricCard label="Temperature" icon="thermometer" color="coral" metric={metrics.air_temperature} loading={loading && !preview} />
        <MetricCard label="Relative humidity" icon="humidity" color="blue" metric={metrics.relative_humidity} loading={loading && !preview} />
        <MetricCard label="Included active stations" icon="pin" color="purple" metric={metrics.active_stations} loading={loading && !preview} integer>{report ? `${report.rainfall.partial_days} days with incomplete station coverage` : preview ? 'Current conditions loaded' : 'Waiting for report'}</MetricCard>
      </section>

      <section className="panel-grid">
        <Panel className="map-panel" title="Station locations — American Samoa" subtitle="Coordinates from the station catalog, without inferred island boundaries." badge={scopeLabel}>
          <div className="map-canvas"><div className="map-pill"><span className="pulse" /><span>Rainfall network<strong>{report ? `${effectiveSelection.length} included stations` : 'Loading station locations'}</strong></span></div><div className="map-zoom"><button onClick={() => setZoom(z => Math.min(z + .15, 1.6))} aria-label="Zoom in on station map">+</button><button onClick={() => setZoom(z => Math.max(z - .15, .85))} aria-label="Zoom out on station map">−</button></div><StationMap stations={options} selected={effectiveSelection} rows={rows} zoom={zoom} /></div>
          <p className="panel-footnote">Marker color: SPI-3 equivalent when available; gray means unclassified. Missing coordinates are not invented.</p>
        </Panel>
        <Panel className="rainfall-panel" title="Reporting-station daily rainfall" subtitle="Observed rainfall and comparable seasonal observations." badge="mm / day"><div className="chart" id="daily-chart">{report ? <DailyChart points={report.rainfall.points} /> : fallback}</div><div className="chart-legend"><span><i className="line-key blue-line" />Observed average</span><span><i className="line-key teal-line dashed" />Historical daily mean</span><span><i className="line-key purple-line dashed" />Previous period</span></div><p className="panel-footnote">Daily mean of available stations; contributors may vary. Partial sensor accumulations are included. Historical lines use available eligible stations; station membership may differ across years.</p></Panel>
        <Panel className="spi-panel" title="SPI precipitation anomalies" subtitle={assessmentDay ? `${assessmentDay} Drought Cond | week ${report?.metadata.drought_week_start || '-'} to ${report?.metadata.drought_week_end || '-'}` : 'No Tuesday assessment in this range'}>
          <div className="spi-rows">{[3, 6, 12].map(scale => { const spi = report?.drought.area.spi.results.find(r => r.timescale_months === scale); return <div className="spi-row" key={scale}><span><small>SPI-{scale} · {scale === 3 ? 'SHORT' : scale === 6 ? 'MEDIUM' : 'LONG'} TERM</small><strong style={{ color: categoryColor(spi?.spi_usdm_category) }}>{loading ? '…' : number(spi?.spi, 2)}</strong></span><div><b>{isNumber(spi?.spi) ? `${statusLabel(spi.status)} · ${spi.spi_usdm_description}` : statusLabel(spi?.status)}</b><p>{spi ? `${spi.start_date}  |  ${spi.end_date}  |  Matched percentile ${number(spi.empirical_percentile, 1)}% (${spi.percentile_usdm_category || 'unavailable'})  |  ${spi.historical_windows} baseline windows (${report.drought.area.spi.recommended_historical_windows} recommended) · ${number(spi.day_coverage_pct, 1)}% days · ${number(spi.record_coverage_pct, 1)}% station-days · baseline ${number(spi.baseline_mean_station_coverage_pct, 1)}% station-days` : 'Awaiting database report'}</p></div>{isNumber(spi?.spi) && <span className="severity amber-severity">{spi.spi_usdm_category === 'None' ? 'OK' : spi.spi_usdm_category}</span>}</div>; })}</div>
          <p className="method-note"><Icon name="info" />Provisional SPI uses available daily means and at least two distinct positive historical samples. Thirty baseline years are recommended. Partial records and changing station membership affect results; these are not official drought designations. Daily data end Monday at midnight Samoa, one hour before Tuesday's 12:00 UTC USDM cutoff.</p>
        </Panel>
        <Panel className="trend-panel" title="Total rainfall trend" subtitle="Accumulated available daily means over the reporting window." badge="Cumulative"><div className="trend-summary"><strong>{number(report?.rainfall.total_rainfall_mm)} <em>mm</em></strong></div><div className="chart">{report ? <TrendChart points={report.rainfall.points} /> : fallback}</div><p className="panel-footnote">{coverageLabel(report?.rainfall)} · Accumulates available daily means; missing rainfall is not estimated.</p></Panel>
        <Panel className="outlook-panel" title="Weekly calculated drought status" subtitle="Tuesday assessments  |  provisional SPI-3 equivalents"><div className="weeks">{report ? <WeeklyBars weeks={report.weekly.weeks} /> : fallback}</div><div className="outlook-note"><span className="small-icon amber"><Icon name="sun" /></span><div><b>Coverage before interpretation</b><p>Each status uses a rolling 3-month window ending Monday. Rainfall and coverage below each status describe its seven-day reporting week; hover for analysis coverage.</p></div></div></Panel>
        <Panel className="percentile-panel" title="Historical rainfall percentile" subtitle={assessmentDay ? `SPI-3 window: ${comparison?.start_date || '-'} to ${comparison?.end_date || '-'} | baseline 1991-2020` : 'No Tuesday assessment in this range'} badge={isNumber(comparison?.percentile) ? `${number(comparison.percentile, 0)}th percentile` : 'Percentile unavailable'}><div className="percentile-summary"><strong>{number(comparison?.analysis_mean_mm_per_day)} <em>mm/day</em></strong></div><div className="chart">{report ? <PercentileChart historical={report.historical} /> : fallback}</div><div className="chart-legend"><span><i className="square-key teal-fill" />Current period</span><span><i className="square-key gray-fill" />Historical windows</span></div><p className="panel-footnote">{comparison ? `${comparison.historical_windows} baseline windows · ${number(comparison.day_coverage_pct, 1)}% observed days · ${number(comparison.record_coverage_pct, 1)}% station-days · baseline ${number(comparison.baseline_mean_station_coverage_pct, 1)}% station-days · Provisional percentile compares daily means. ${deficitText}` : 'Waiting for matched baseline data.'}</p></Panel>
        <Panel className="attention-panel" title="Rainfall at each station" subtitle="Measured totals, confirmed dry runs, and data coverage." badge="Selected stations"><div className="attention-table">{report ? <StationRows stations={rows} /> : fallback}</div><div className="attention-footnote">Relative priorities: <strong>{priorities.length ? priorities.map(code => stationNames[code] || code).join(', ') : 'Unavailable for this window'}</strong><span className="subtle">Backend rankings use complete comparable totals and dry-run coverage.</span></div></Panel>
        <Panel className="comparison-panel" title="Station comparison" subtitle="Available reporting-period accumulations; coverage varies." badge="mm"><div className="chart">{report ? <ComparisonChart stations={rows} /> : fallback}</div><p className="panel-footnote">Totals include partial observations. Compare record coverage and sampling completeness before comparing stations.</p></Panel>
        <article className={`panel alerts-panel ${alertHighlight ? 'highlight' : ''}`} id="alerts"><div className="panel-heading"><div><h2>Alerts & insights</h2><p>Coverage and relative station priorities from the analysis.</p></div><span className="badge neutral">{report?.alerts.insights.length ?? '—'} insights</span></div>{!report ? fallback : report.alerts.insights.length ? report.alerts.insights.map(insight => <div className="alert-item" key={insight.code}><span className={`small-icon ${insight.severity === 'info' ? 'blue' : 'amber'}`}><Icon name={insight.severity === 'info' ? 'info' : 'warning'} /></span><div><strong>{insight.title}{isNumber(insight.value) ? ` · ${number(insight.value)}` : ''}</strong><p>{insight.message}</p>{insight.station_codes.length > 0 && <p>{insight.station_codes.map(code => stationNames[code] || code).join(', ')}</p>}</div></div>) : <Empty>No additional rule-based insights for this period.</Empty>}</article>
        <article className="panel updates-panel"><div className="panel-heading"><div><h2>Latest observations</h2><p>Latest measurement times, in Pacific/Pago_Pago.</p></div><button className="icon-button compact" id="export-button" onClick={exportData} disabled={!report || loading || exporting} aria-label="Download station rainfall CSV"><Icon name="download" /></button></div><div className="update-grid">{updates.map(row => <React.Fragment key={row.variable_code}><span>{row.variable_code.replaceAll('_', ' ')}</span><time dateTime={row.latest_observed_at}>{timestamp(row.latest_observed_at)}</time></React.Fragment>)}</div>{report && !updates.length && <Empty>No usable observation timestamps found.</Empty>}<p className="panel-footnote">These are observation times, not ingestion timestamps. They may fall outside the selected period.</p><div className="update-footer"><Icon name="clock" />Report generated: {timestamp(report?.metadata.generated_at)}</div></article>
      </section>
      {report && <details className="report-notices"><summary>Scope, methods & data limitations</summary>{report.metadata.notices.map(notice => <p key={notice}>{notice}</p>)}{report.overview.metrics.filter(m => m.observed_days !== null).map(m => <p key={m.code}><strong>{m.label}:</strong> {m.note} {m.expected_stations !== null ? `${m.contributing_stations}/${m.expected_stations} stations.` : ''}</p>)}</details>}
      <footer className="page-footer"><span><span className="footer-mark">◈</span> American Samoa · Station observations</span><span>Database-backed observations</span></footer>
    </main>
    <dialog id="date-dialog" ref={dateDialog} aria-labelledby="date-dialog-title"><form method="dialog" key={`${dates.start}/${dates.end}`} onSubmit={applyDates}><div className="dialog-heading"><span className="small-icon blue"><Icon name="calendar" /></span><h2 id="date-dialog-title">Reporting window</h2><button className="icon-button" value="cancel" aria-label="Close dialog">×</button></div><p>Choose any date range. Observations follow these dates; drought indicators use the last Tuesday within the range and data through the preceding Monday. Today may be incomplete.</p><label>Start date<input type="date" name="start" defaultValue={dates.start} min="1900-01-01" max={localToday()} required /></label><label>End date<input type="date" name="end" defaultValue={dates.end} min="1900-01-01" max={localToday()} required /></label><p className="date-error" role="alert">{dateError}</p><div className="dialog-actions"><button className="control" value="cancel">Cancel</button><button className="primary-button" id="apply-dates" value="apply">Load report</button></div></form></dialog>
    <div className={`toast ${toast ? 'visible' : ''}`} role="status" aria-live="polite">{toast}</div>
  </>;
}
