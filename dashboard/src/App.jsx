import React, { useEffect, useRef, useState } from 'react';
import { DailyChart, TrendChart, PercentileChart, ComparisonChart, StationRows, WeeklyBars, StationMap, SpiOverview, StationBaselineTable, Empty, coverageLabel } from './charts.jsx';
import { rangeDates, localToday, assessmentInRange, dateLabel, timestamp, number, isNumber, statusLabel, categoryColor, stationRows, updatesByVariable } from './data.js';
import DateRangePicker from './DateRangePicker.jsx';
import InfoTip, { DroughtReferenceTip } from './InfoTip.jsx';
import { assessmentStationOptions, percentileCondition } from './dashboardPresentation.js';
import { useDashboard } from './useDashboard.js';

function Icon({ name }) { return <svg aria-hidden="true"><use href={`#${name}`} /></svg>; }
const droughtDescriptions = { D0: 'Abnormally dry', D1: 'Moderate drought', D2: 'Severe drought', D3: 'Extreme drought', D4: 'Exceptional drought', None: 'Normal or wet' };
const panelIcons = { 'map-panel': 'pin', 'rainfall-panel': 'drop', 'spi-panel': 'activity', 'trend-panel': 'trend', 'outlook-panel': 'calendar', 'percentile-panel': 'chart', 'attention-panel': 'stations', 'comparison-panel': 'chart', 'baseline-panel': 'rain' };
function Panel({ className, title, subtitle, badge, children, id, tip, condition }) {
  return <article className={`panel ${className}`} id={id} data-condition={condition}><div className="panel-heading"><div><h2><Icon name={panelIcons[className] || 'info'} />{title}{tip}</h2><p>{subtitle}</p></div>{badge && <span className="badge neutral">{badge}</span>}</div>{children}</article>;
}
function MetricCard({ icon, color, label, metric, children, integer = false, loading }) {
  return <article className="metric"><span className={`metric-icon ${color}`}><Icon name={icon} /></span><div>
    <p>{label}{metric && <InfoTip label={`${label} coverage`}><p>{coverageLabel(metric)}</p><p>{metric.observed_days ?? '—'} / {metric.expected_days ?? '—'} observed days · {metric.contributing_stations ?? '—'} / {metric.expected_stations ?? '—'} contributing stations</p><p>{metric.note}</p></InfoTip>}</p><strong>{loading ? '…' : number(metric?.value, integer ? 0 : 1)} <em>{metric?.unit || ''}</em></strong>
    <small title={metric?.note}>{children || (metric ? `${statusLabel(metric.status)}${metric.expected_days ? ` · ${metric.observed_days}/${metric.expected_days} days` : ''}${metric.expected_stations && metric.contributing_stations !== metric.expected_stations ? ` · ${metric.contributing_stations}/${metric.expected_stations} stations` : ''}` : 'Not available')}</small>
  </div></article>;
}

export default function App() {
  const [dates, setDates] = useState(() => rangeDates(10, localToday()));
  const [selected, setSelected] = useState(null);
  const [revision, setRevision] = useState(0);
  const [stationMenu, setStationMenu] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [toast, setToast] = useState('');
  const toastTimer = useRef(null);
  const { report, preview, catalog, assessmentCodes, loading, error, catalogError } = useDashboard({ dates, selected, revision });
  const rows = stationRows(report);
  const options = assessmentStationOptions(catalog.length ? catalog : rows.map(row => row.station), assessmentCodes);
  const historicalCondition = percentileCondition(report?.historical.comparison?.percentile);
  const effectiveSelection = selected ?? report?.metadata.station_codes ?? preview?.metadata.station_codes ?? [];
  const metrics = Object.fromEntries((report?.overview.metrics || preview?.metrics || []).map(metric => [metric.code, metric]));
  const assessmentDay = report ? report.metadata.assessment_date : assessmentInRange(dates);
  const comparison = report?.historical.comparison;
  const range = Math.round((new Date(dates.end) - new Date(dates.start)) / 86400000) + 1;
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
    return () => { document.removeEventListener('click', close); document.removeEventListener('keydown', escape); clearTimeout(toastTimer.current); };
  }, []);

  function notify(message) { setToast(message); clearTimeout(toastTimer.current); toastTimer.current = setTimeout(() => setToast(''), 4000); }
  function toggleStation(code) {
    if (effectiveSelection.includes(code) && effectiveSelection.length === 1) return notify('Keep at least one station selected.');
    setSelected(effectiveSelection.includes(code) ? effectiveSelection.filter(c => c !== code) : [...effectiveSelection, code]);
  }
  function chooseRange(days) { setDates(rangeDates(days, dates.end)); }
  return <div className="dashboard-view">
    <main className="dashboard" aria-busy={loading}>
      <header className="monitor-heading"><div><h1>Drought Monitoring &amp; Analysis</h1><p>American Samoa <span>•</span> Rainfall <span>•</span> Drought indices <span>•</span> Station observations</p></div><div className="monitor-heading-actions">
        <DateRangePicker value={dates} onChange={setDates} />
        <div className="filter-wrap"><button className="control" id="station-button" onClick={() => setStationMenu(!stationMenu)} aria-expanded={stationMenu} aria-controls="station-menu"><Icon name="filter" /><span>{selected === null ? `Assessment stations${report ? ` (${effectiveSelection.length})` : ''}` : `${selected.length} selected ${selected.length === 1 ? 'station' : 'stations'}`}</span><Icon name="chevron" /></button>
          <div className="station-menu" id="station-menu" hidden={!stationMenu}><strong>Drought assessment stations</strong><p>Only stations in the assessment network are listed.</p>
            <button className="text-button" onClick={() => { setSelected(null); setStationMenu(false); }}>Use all assessment stations</button>
            {!options.length && <p>{catalogError || 'Loading station catalog…'}</p>}
            {options.map(station => <label key={station.code}><input type="checkbox" checked={effectiveSelection.includes(station.code)} disabled={loading && selected === null} onChange={() => toggleStation(station.code)} /><span>{station.name}<small>{station.code}</small></span></label>)}
          </div>
        </div>
        <div className="segmented" aria-label="Reporting period">{[10,30,90,365].map(days => <button key={days} className={range === days ? 'selected' : ''} aria-pressed={range === days} onClick={() => chooseRange(days)}>{days === 365 ? '1Y' : days + 'D'}</button>)}</div>
        <button className="control refresh-control" aria-label="Refresh dashboard" onClick={() => setRevision(n => n + 1)}><Icon name="refresh" /></button>
      </div></header>
      {error && <div className="connection-error" role="alert"><Icon name="warning" /><div><strong>Unable to load this report</strong><p>{error}</p></div><button className="control" onClick={() => setRevision(n => n + 1)}>Retry</button></div>}
      {catalogError && <div className="notice" role="status">Station catalog: {catalogError} {report ? 'The map and filters use the current report stations.' : ''}</div>}

      <section className="metrics" aria-label="Key conditions">
        <article className="metric drought-metric"><span className="metric-icon amber"><Icon name="activity" /></span><div><p>Drought Status <span className="metric-label-note">(SPI-3)</span><InfoTip label="Drought assessment coverage"><p>Provisional SPI equivalent, assessed {assessmentDay || 'when a Tuesday is selected'}. This is not an official USDM declaration.</p><p>{coverageLabel(report?.drought.area.spi.results.find(result => result.timescale_months === 3))}</p></InfoTip></p><strong className="classification"><i style={{ background: categoryColor(metrics.drought_classification?.value) }} />{loading ? '…' : metrics.drought_classification?.value === 'None' ? 'Normal / wet' : metrics.drought_classification?.value || '—'}</strong>{!loading && droughtDescriptions[metrics.drought_classification?.value] && <span className="drought-description">{droughtDescriptions[metrics.drought_classification.value]}</span>}<small>{assessmentDay ? `Assessed ${dateLabel(assessmentDay)} · Provisional SPI-3` : 'No Tuesday assessment in this range'}</small></div></article>
        <MetricCard label={`Total Rainfall (${range}-day)`} icon="rain" color="blue" metric={metrics.rainfall} loading={loading && !preview}>{metrics.rainfall ? `${number(metrics.rainfall.record_coverage_pct)}% records` : 'Coverage unavailable'}</MetricCard>
        <MetricCard label="Temperature" icon="thermometer" color="coral" metric={metrics.air_temperature} loading={loading && !preview} />
        <MetricCard label="Relative humidity" icon="humidity" color="blue" metric={metrics.relative_humidity} loading={loading && !preview} />
        <MetricCard label="Soil moisture" icon="soil" color="yellow" metric={metrics.soil_moisture} loading={loading && !preview} />
        <MetricCard label="Active Stations" icon="layers" color="purple" metric={metrics.active_stations} loading={loading && !preview} integer>{report ? `${report.rainfall.partial_days} days with partial coverage` : preview ? 'Current conditions loaded' : 'Waiting for report'}</MetricCard>
      </section>

      <section className="panel-grid reference-grid" aria-label="Drought monitoring dashboard">
        <Panel className="map-panel" id="station-network" title="Station Network — American Samoa" subtitle="Stations used by the selected drought assessment" tip={<InfoTip label="About the relief map"><p>Coastlines and station coordinates retain their geographic positions. Shaded relief is illustrative styling, not measured terrain elevation.</p></InfoTip>}>
          <div className="map-canvas"><div className="map-pill"><span className="pulse" /><span>Rainfall network<strong>{report ? `${effectiveSelection.length} included stations` : 'Loading station locations'}</strong></span></div><div className="map-zoom"><button onClick={() => setZoom(z => Math.min(z + .15, 1.6))} aria-label="Zoom in on station map">+</button><button onClick={() => setZoom(z => Math.max(z - .15, .85))} aria-label="Zoom out on station map">−</button></div><StationMap stations={options.filter(station => effectiveSelection.includes(station.code))} selected={effectiveSelection} rows={rows} zoom={zoom} /></div>
          <p className="panel-footnote">Marker color shows provisional SPI-3 status; gray means unclassified.</p>
        </Panel>
        <Panel className="spi-panel" title="SPI · Precipitation Index" subtitle="Meteorological drought at multiple timescales" tip={<DroughtReferenceTip method="spi" />}>
          <SpiOverview results={report?.drought.area.spi.results || []} loading={loading} />
          <details className="chart-methods"><summary>Assessment details &amp; coverage</summary><p>{assessmentDay ? 'Assessed ' + assessmentDay + '. ' : 'No Tuesday assessment in this range. '}Provisional SPI equivalents are not official drought designations. Thirty baseline years are recommended.</p>{(report?.drought.area.spi.results || []).map(spi => <p key={spi.timescale_months}><strong>SPI-{spi.timescale_months}:</strong> {spi.start_date} to {spi.end_date} · {spi.historical_windows} baseline windows · {number(spi.record_coverage_pct)}% station-days · baseline {number(spi.baseline_mean_station_coverage_pct)}% station-days · {statusLabel(spi.status)}</p>)}</details>
        </Panel>
        <Panel className="rainfall-panel" title="Daily rainfall" subtitle="Observed daily mean against historical and previous periods." badge="mm / day"><div className="chart" id="daily-chart">{report ? <DailyChart points={report.rainfall.points} /> : fallback}</div><div className="chart-legend"><span><i className="line-key blue-line" />Observed average</span><span><i className="line-key teal-line dashed" />Historical daily mean</span><span><i className="line-key purple-line dashed" />Previous period</span></div><details className="chart-methods"><summary>How to read this chart</summary><p>Daily mean of available stations; contributors may vary. Partial sensor accumulations are included. Historical lines use available eligible stations; station membership may differ across years.</p></details></Panel>
        <Panel className="attention-panel" id="station-rainfall" title="Rainfall at Each Station" subtitle="Available totals, data coverage, and provisional drought indices"><div className="attention-table">{report ? <StationRows stations={rows} /> : fallback}</div><div className="attention-footnote">Relative priorities: <strong>{priorities.length ? priorities.map(code => stationNames[code] || code).join(', ') : 'Unavailable for this window'}</strong><span className="subtle">Backend rankings use complete comparable totals and dry-run coverage.</span></div></Panel>
        <Panel className="outlook-panel" title="Previous Weeks Drought Status" subtitle="SPI-3 based classification · provisional weekly assessments"><div className="weeks">{report ? <WeeklyBars weeks={report.weekly.weeks} /> : fallback}</div><p className="weekly-caveat">Weekly rainfall and coverage accompany each assessment. Categories are provisional SPI equivalents.</p></Panel>
        <Panel className="percentile-panel" condition={historicalCondition?.code} tip={<DroughtReferenceTip method="percentile" />} title="Historical Rainfall Percentile" subtitle={assessmentDay ? `SPI-3 window: ${comparison?.start_date || '-'} to ${comparison?.end_date || '-'} | baseline 1991-2020` : 'No Tuesday assessment in this range'} badge={isNumber(comparison?.percentile) ? `${number(comparison.percentile, 0)}th percentile` : 'Percentile unavailable'}><div className="percentile-condition"><strong>{historicalCondition ? `${historicalCondition.code === 'None' ? '' : historicalCondition.code + ' · '}${historicalCondition.name}` : 'Percentile unavailable'}</strong><span>Percentile method · provisional</span></div><div className="percentile-summary"><strong>{number(comparison?.analysis_mean_mm_per_day)} <em>mm/day</em></strong></div><div className="chart">{report ? <PercentileChart historical={report.historical} /> : fallback}</div><div className="chart-legend"><span><i className="square-key teal-fill" />Current period (colored by condition)</span><span><i className="square-key gray-fill" />Historical windows · sorted by rainfall</span></div><p className="panel-footnote">{comparison ? `${comparison.historical_windows} baseline windows · ${number(comparison.day_coverage_pct, 1)}% observed days · ${number(comparison.record_coverage_pct, 1)}% station-days · baseline ${number(comparison.baseline_mean_station_coverage_pct, 1)}% station-days · Provisional percentile compares daily means. ${deficitText}` : 'Waiting for matched baseline data.'}</p></Panel>
        <Panel className="trend-panel" title="Total Rainfall Trend" subtitle="Accumulated available daily means over the reporting window." badge="Cumulative"><div className="trend-summary"><strong>{number(report?.rainfall.total_rainfall_mm)} <em>mm</em></strong></div><div className="chart">{report ? <TrendChart points={report.rainfall.points} /> : fallback}</div><p className="panel-footnote">{coverageLabel(report?.rainfall)} · Accumulates available daily means; missing rainfall is not estimated.</p></Panel>
        <article className="panel alerts-panel" id="alerts"><div className="panel-heading"><div><h2><Icon name="sun" />Key Insights</h2><p>Coverage and relative station priorities from the analysis.</p></div><span className="badge neutral">{report?.alerts.insights.length ?? '—'} insights</span></div>{!report ? fallback : report.alerts.insights.length ? report.alerts.insights.map(insight => <details className="alert-item" key={insight.code}><summary><span className={`small-icon ${insight.severity === 'info' ? 'blue' : 'amber'}`}><Icon name={insight.severity === 'info' ? 'info' : 'warning'} /></span><strong>{insight.title}{isNumber(insight.value) ? ` · ${number(insight.value)}${insight.metric === 'record_coverage_pct' || insight.metric === 'rainfall_percentile' ? '%' : insight.metric === 'rainfall_mm' ? ' mm' : insight.metric === 'longest_confirmed_dry_spell_days' ? ' days' : ''}` : ''}</strong><Icon name="chevron" /></summary><div className="alert-description"><p>{insight.message}</p>{insight.station_codes.length > 0 && <p>{insight.station_codes.map(code => stationNames[code] || code).join(', ')}</p>}</div></details>) : <Empty>No additional rule-based insights for this period.</Empty>}</article>
        <Panel className="baseline-panel" title="Station Rainfall vs Historical Baseline" subtitle={comparison ? `SPI-3 assessment window: ${comparison.start_date} to ${comparison.end_date} · available daily means` : 'Matched assessment-window comparisons'} badge="mm / day">{report ? <StationBaselineTable report={report} /> : fallback}</Panel>
      </section>
      <details className="report-additional" id="report-tools"><summary><Icon name="file" />Report tools &amp; latest observations</summary><div className="additional-grid">
        <Panel className="comparison-panel" title="Station comparison" subtitle="Available accumulations; compare coverage before interpreting totals." badge="mm"><div className="chart">{report ? <ComparisonChart stations={rows} /> : fallback}</div></Panel>
        <article className="panel updates-panel"><div className="panel-heading"><div><h2><Icon name="clock" />Latest observations</h2><p>Latest measurement times · Pacific/Pago_Pago</p></div></div><div className="update-grid">{updates.map(row => <React.Fragment key={row.variable_code}><span>{row.variable_code.replaceAll('_', ' ')}</span><time dateTime={row.latest_observed_at}>{timestamp(row.latest_observed_at)}</time></React.Fragment>)}</div>{report && !updates.length && <Empty>No usable observation timestamps found.</Empty>}<p className="panel-footnote">Observation times may fall outside the selected period; they are not ingestion timestamps.</p><div className="update-footer"><Icon name="clock" />Report generated: {timestamp(report?.metadata.generated_at)}</div></article>
      </div></details>
      {report && <details className="report-notices"><summary>Scope, methods & data limitations</summary>{report.metadata.notices.map(notice => <p key={notice}>{notice}</p>)}{report.overview.metrics.filter(m => m.observed_days !== null).map(m => <p key={m.code}><strong>{m.label}:</strong> {m.note} {m.expected_stations !== null ? `${m.contributing_stations}/${m.expected_stations} stations.` : ''}</p>)}</details>}
      <footer className="page-footer"><span><span className="footer-mark">◈</span> American Samoa · Station observations</span><span>Database-backed observations</span></footer>
    </main>
    <div className={`toast ${toast ? 'visible' : ''}`} role="status" aria-live="polite">{toast}</div>
  </div>;
}
