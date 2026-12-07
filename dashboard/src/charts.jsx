import React, { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { categoryColor, dateLabel, isNumber, lineSegments, number, statusLabel } from './data.js';
import geometry from './assets/american-samoa.json';
import { stationMapGeometry } from './mapGeometry.js';
import { percentileCondition, sortedRainfallEntries, stationBaselineRows } from './dashboardPresentation.js';
import InfoTip from './InfoTip.jsx';

export function coverageLabel(row) {
  if (!row) return 'Coverage unavailable';
  return `${number(row.record_coverage_pct, 1)}% records · ${isNumber(row.sampling_completeness_pct) ? `${number(row.sampling_completeness_pct, 1)}% sampling completeness` : 'sampling completeness unknown'}`;
}

export function Empty({ children = 'No usable observations for this period.' }) {
  return <div className="empty-state" role="status"><svg><use href="#info" /></svg><span>{children}</span></div>;
}

const categoryNames = { None:'Normal / wet', D0:'Abnormally dry', D1:'Moderate', D2:'Severe', D3:'Extreme', D4:'Exceptional' };
export function SpiOverview({ results = [], loading }) {
  const categories = ['None','D0','D1','D2','D3','D4'];
  const current = results.find(result => result.timescale_months === 3);
  return <><div className="spi-tiles">{[3,6,12].map(months => {
    const result = results.find(item => item.timescale_months === months);
    return <div key={months} className="spi-tile" data-category={isNumber(result?.spi) ? result.spi_usdm_category : 'unavailable'}><h3>SPI-{months}<small>({months}-month)</small></h3><strong>{loading ? '…' : number(result?.spi,2)}</strong><span>{isNumber(result?.spi) ? categoryNames[result.spi_usdm_category] || statusLabel(result.status) : statusLabel(result?.status)}</span></div>;
  })}</div><div className="spi-category-scale" aria-label="Provisional drought category scale"><div className="spi-scale-track">{categories.map(category => <span key={category} data-category={category} />)}{!loading && isNumber(current?.spi) && categories.includes(current.spi_usdm_category) && <i style={{left:`${(categories.indexOf(current.spi_usdm_category)+.5)/categories.length*100}%`}} title={`SPI-3: ${current.spi_usdm_category === 'None' ? 'Normal / wet' : current.spi_usdm_category}`} />}</div><div className="spi-scale-labels">{categories.map(category => <span key={category}><b>{category === 'None' ? 'Normal' : category}</b><small>{categoryNames[category]}</small></span>)}</div></div></>;
}

function Grid({ width, height, max, steps = 4 }) {
  return Array.from({ length: steps + 1 }, (_, i) => <g key={i}>
    <line className="grid-line" x1="35" x2={35 + width} y1={12 + height * i / steps} y2={12 + height * i / steps} />
    <text x="25" y={16 + height * i / steps} textAnchor="end">{number(max - max * i / steps, max > 10 ? 0 : 1)}</text>
  </g>);
}

function Lines({ values, width, height, max, color, dashed = false, area = false }) {
  return lineSegments(values, width, height, max).map((points, i) => <g key={i}>
    {area && points.length > 1 && <path d={`M${points[0].x},${12 + height} ${points.map(p => `L${p.x},${p.y}`).join(' ')} L${points.at(-1).x},${12 + height}Z`} fill={color} fillOpacity=".12" stroke="none" />}
    <path d={points.map((p, j) => `${j ? 'L' : 'M'}${p.x},${p.y}`).join(' ')} fill="none" stroke={color} strokeWidth="2" strokeDasharray={dashed ? '4 4' : undefined} />
    {points.map((p, j) => <circle key={j} cx={p.x} cy={p.y} r={values.length > 90 ? 1 : 2.2} fill={color}><title>{number(p.value)} mm</title></circle>)}
  </g>);
}

function DateAxis({ points, width, y }) {
  const indices = [...new Set([0, Math.floor((points.length - 1) / 2), points.length - 1])].filter(i => i >= 0);
  return indices.map(i => <text key={i} x={35 + (points.length === 1 ? width / 2 : i / (points.length - 1) * width)} y={y}
    textAnchor={i === 0 ? 'start' : i === points.length - 1 ? 'end' : 'middle'}>{dateLabel(points[i].date)}</text>);
}

export function DailyChart({ points = [] }) {
  const container = useRef(null), [chartWidth,setChartWidth] = useState(430);
  const keys = ['rainfall_mm', 'historical_mean_mm', 'previous_period_mm'];
  const values = keys.flatMap(key => points.map(p => p[key])).filter(isNumber);
  const hasValues = values.length > 0;
  useLayoutEffect(() => {
    if (!container.current) return;
    const resize = () => setChartWidth(Math.max(260,container.current.clientWidth));
    resize(); const observer = new ResizeObserver(resize); observer.observe(container.current);
    return () => observer.disconnect();
  },[hasValues]);
  if (!values.length) return <Empty>No daily rainfall or comparison observations in this window.</Empty>;
  const max = Math.max(1, ...values) * 1.15;
  const plotWidth = chartWidth - 55;
  return <div ref={container} className="responsive-daily-chart"><svg viewBox={`0 0 ${chartWidth} 240`} role="img" aria-label="Database rainfall, historical daily mean, and previous-period rainfall; gaps are preserved">
    <Grid width={plotWidth} height={181} max={max} />
    {keys.map((key, i) => <Lines key={key} values={points.map(p => p[key])} width={plotWidth} height={181} max={max} color={['#1683e5', '#287d38', '#8491a6'][i]} dashed={i > 0} area={i === 0} />)}
    <DateAxis points={points} width={plotWidth} y={219} />
  </svg></div>;
}

export function TrendChart({ points = [] }) {
  const values = points.map(p => p.cumulative_rainfall_mm);
  if (!values.some(isNumber)) return <Empty>No recorded rainfall is available to accumulate.</Empty>;
  const max = Math.max(1, ...values.filter(isNumber)) * 1.15;
  return <svg viewBox="0 0 410 161" role="img" aria-label="Accumulated available daily rainfall; missing rainfall is not estimated">
    <Grid width={355} height={115} max={max} steps={3} /><Lines values={values} width={355} height={115} max={max} color="#008798" area />
    <DateAxis points={points} width={355} y={153} />
  </svg>;
}

export function PercentileChart({ historical }) {
  const daily = historical?.comparison.comparison_basis === 'mean_available_daily_rainfall';
  const unit = daily ? 'mm/day' : 'mm';
  const entries = sortedRainfallEntries(historical);
  const condition = percentileCondition(historical?.comparison.percentile);
  if (!entries.length) return <Empty>No current or matched historical rainfall observations.</Empty>;
  const max = Math.max(1, ...entries.map(e => e.value)) * 1.15;
  const step = 355 / entries.length, barWidth = Math.max(3, step * .65);
  return <svg viewBox="0 0 410 180" role="img" aria-label={`Rainfall sorted from lowest to highest, including the current ${daily ? 'daily mean' : 'total'}; unavailable baseline years excluded`}>
    <Grid width={355} height={110} max={max} />
    {entries.map((entry, i) => {
      const x = 35 + i * step;
      return <g key={entry.label}><title>{entry.label}: {number(entry.value)} {unit}{entry.current ? `; ${number(historical.comparison.percentile)}th percentile; ${condition?.name || 'unclassified'}` : ''}</title>
        <rect data-current={entry.current || undefined} x={x} y={122 - entry.value / max * 110} width={barWidth} height={Math.max(.7,entry.value / max * 110)} fill={entry.current ? condition?.color || '#146c68' : '#9eafb9'} rx="1" />
        {entry.current && <><line x1={x + barWidth/2} x2={x + barWidth/2} y1="125" y2="138" stroke={condition?.color || '#146c68'} /><text x={Math.max(59,Math.min(366,x+barWidth/2))} y="151" textAnchor="middle" className="current-percentile-label">Current · {number(historical.comparison.percentile,1)}%</text></>}
      </g>;
    })}
    <text x="35" y="174">Lowest rainfall</text><text x="390" y="174" textAnchor="end">Highest rainfall</text>
  </svg>;
}

export function StationBaselineTable({ report }) {
  const entries = stationBaselineRows(report);
  if (!entries.length) return <Empty>No station baseline comparisons available.</Empty>;
  return <><div className="baseline-summary"><span><i className="dot" />{entries.filter(row => row.below).length} stations below their historical baseline</span><small>Relative attention · provisional available-data comparison</small></div><div className="station-table-scroll" tabIndex="0" role="region" aria-label="Station rainfall versus historical baseline"><table className="station-data-table baseline-table"><caption>Station rainfall and historical daily means for the same SPI-3 window</caption><thead><tr><th scope="col">Station</th><th scope="col">Observed <span>mm/day</span></th><th scope="col">Baseline <span>mm/day</span></th><th scope="col">Difference</th><th scope="col">Attention</th><th scope="col">Coverage</th></tr></thead><tbody>{entries.map(row => <tr key={row.code} data-below={row.below || undefined}><th scope="row">{row.name}</th><td>{number(row.observed)}</td><td>{number(row.baseline)}</td><td className={row.below ? 'baseline-deficit' : ''}>{isNumber(row.change) ? `${row.change > 0 ? '+' : ''}${number(row.change)}%` : 'Unavailable'}</td><td><span className={`baseline-status ${row.below ? 'needs-attention' : ''}`}>{row.below === null ? 'Insufficient baseline' : row.below ? 'Below baseline' : 'At / above baseline'}</span></td><td><InfoTip label={`${row.name} baseline coverage`}><p>{row.comparison?.start_date} to {row.comparison?.end_date}</p><p>{row.comparison?.historical_windows ?? 0} matched historical windows · {number(row.comparison?.record_coverage_pct)}% current station-days · {number(row.comparison?.baseline_mean_station_coverage_pct)}% baseline station-days</p><p>{row.comparison?.note || 'No matched baseline details available.'}</p></InfoTip></td></tr>)}</tbody></table></div><p className="panel-footnote">Observed and baseline values use the same SPI-3 window and units. Coverage varies; these comparisons identify relative deficits and are not official drought warnings.</p></>;
}

export function ComparisonChart({ stations = [] }) {
  if (!stations.some(s => isNumber(s.rainfall_mm))) return <Empty>No station readings for this window.</Empty>;
  const max = Math.max(1, ...stations.map(s => s.rainfall_mm).filter(isNumber)) * 1.25;
  const step = 280 / stations.length, width = Math.max(2, Math.min(42, step * .7));
  return <svg viewBox="0 0 330 235" role="img" aria-label="Available station rainfall in millimeters; coverage varies by station">
    <Grid width={282} height={150} max={max} steps={3} />
    {stations.map((s, i) => {
      const x = 38 + step * i, h = isNumber(s.rainfall_mm) ? s.rainfall_mm / max * 150 : null;
      return <g key={s.station.code}><title>{s.station.name}: {number(s.rainfall_mm)} mm; {coverageLabel(s)}; {s.missing_days} missing days</title>
        {h !== null ? <rect x={x} y={162 - h} width={width} height={h} fill="#527d91" rx="2" /> : <text x={x} y="154">—</text>}
        {h !== null && stations.length <= 12 && <text x={x + width / 2} y={154 - h} textAnchor="middle">{number(s.rainfall_mm, 0)}</text>}
        <text x={x} y="184" transform={`rotate(35 ${x} 184)`}>{s.station.code.length > 12 ? `${s.station.code.slice(0, 10)}…` : s.station.code}</text>
      </g>;
    })}
  </svg>;
}

export function StationRows({ stations = [] }) {
  if (!stations.length) return <Empty>No station report available.</Empty>;
  return <div className="station-table-scroll" tabIndex="0" role="region" aria-label="Station rainfall and coverage comparison"><table className="station-data-table">
    <caption>Available rainfall and reporting quality by station</caption>
    <thead><tr><th scope="col">Station</th><th scope="col">Rainfall <span>mm</span></th><th scope="col">Records <span>%</span></th><th scope="col">Sampling <span>%</span></th><th scope="col">SPI-3</th><th scope="col">Coverage</th></tr></thead>
    <tbody>{stations.map(s => <tr key={s.station.code}>
      <th scope="row"><span><i className="dot" style={{ background:s.color }} />{s.station.name}</span></th>
      <td className="rainfall-value">{number(s.rainfall_mm)}</td>
      <td>{number(s.record_coverage_pct, 1)}</td>
      <td>{isNumber(s.sampling_completeness_pct) ? number(s.sampling_completeness_pct, 1) : 'Unknown'}</td>
      <td><span title={statusLabel(s.spi?.status)}>{isNumber(s.spi?.spi) ? number(s.spi.spi, 2) : '—'}</span></td>
      <td><span className={`coverage-status ${s.status === 'ok' ? 'complete' : ''}`}>{statusLabel(s.status)}</span></td>
    </tr>)}</tbody>
  </table><details className="station-record-details"><summary>Recorded days, dry runs &amp; SPI availability</summary><div className="station-record-list">{stations.map(s => <p key={s.station.code}><strong>{s.station.name}:</strong> {s.observed_days} recorded days · {s.missing_days} missing · {isNumber(s.longest_confirmed_dry_spell_days) ? `${s.longest_confirmed_dry_spell_days} confirmed dry days` : 'Dry run unavailable'} · SPI-3: {statusLabel(s.spi?.status)}</p>)}</div></details></div>;
}

export function WeeklyBars({ weeks = [] }) {
  if (!weeks.length) return <Empty>No weekly records available.</Empty>;
  return weeks.map(week => <div className="week" key={week.end_date}><small>{dateLabel(week.assessment_date || week.end_date)}</small>
    <div title={`${week.assessment_date ? `SPI-3 ${number(week.spi_3, 2)}; matched percentile ${number(week.empirical_percentile, 1)}%; analysis ${week.analysis_start_date} to ${week.analysis_end_date}; ${number(week.analysis_record_coverage_pct, 1)}% analysis station-days. ` : ''}${week.start_date} to ${week.end_date}: ${coverageLabel(week)}; ${week.missing_days} missing days`} style={week.assessment_date ? { backgroundColor: categoryColor(week.calculated_category), color: '#172b36' } : undefined} className={`week-block ${week.rainfall_mm === null || week.status !== 'ok' ? 'future' : week.below_reference ? '' : 'wet'}`}>
      <span className={`week-category ${week.calculated_category === 'None' ? 'is-normal' : ''}`}>{week.assessment_date ? (week.calculated_category === 'None' ? 'Normal' : week.calculated_category || '-') : number(week.rainfall_mm, 0)}</span><small>{week.assessment_date ? `${number(week.rainfall_mm, 0)} mm/week` : week.rainfall_mm === null ? 'gap' : 'mm'}</small>
    </div>
    <small>{number(week.record_coverage_pct, 0)}% records</small><small>{isNumber(week.sampling_completeness_pct) ? `${number(week.sampling_completeness_pct, 0)}% sampling` : 'sampling unknown'}</small>
  </div>);
}

export function StationMap({ stations = [], selected = [], rows = [], zoom = 1 }) {
  const { points, outline } = useMemo(() => stationMapGeometry(stations, geometry), [stations]);
  const lookup = new Map(rows.map(row => [row.station.code, row]));
  if (!points.length) return <Empty>Station coordinates are unavailable.</Empty>;
  return <svg className="island-map" viewBox="0 0 600 275" role="img" aria-label="American Samoa coastlines with station locations from database latitude and longitude">
    <defs>
      <linearGradient id="map-ocean" x2=".8" y2="1"><stop stopColor="#d5edf5"/><stop offset="1" stopColor="#a6cede"/></linearGradient>
      <linearGradient id="map-land" x1="0" y1="1" x2=".8" y2="0"><stop stopColor="#3e8b65"/><stop offset=".5" stopColor="#8ab46a"/><stop offset="1" stopColor="#c5ce88"/></linearGradient>
      <filter id="island-shadow" x="-20%" y="-30%" width="140%" height="170%"><feDropShadow dx="2" dy="9" stdDeviation="5" floodColor="#245065" floodOpacity=".3"/></filter>
      <filter id="illustrative-relief" x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency=".035 .065" numOctaves="4" seed="7" result="noise"/>
        <feDiffuseLighting in="noise" surfaceScale="4" diffuseConstant="1.1" lightingColor="#fff" result="lit"><feDistantLight azimuth="225" elevation="48"/></feDiffuseLighting>
        <feComposite in="lit" in2="SourceGraphic" operator="in" result="clipped"/>
        <feBlend in="SourceGraphic" in2="clipped" mode="multiply"/>
      </filter>
    </defs>
    <rect width="600" height="275" fill="url(#map-ocean)" />
    <g transform={`translate(${300 * (1 - zoom)},${135 * (1 - zoom)}) scale(${zoom})`}>
      {outline && <g filter="url(#island-shadow)"><path d={outline} transform="translate(0 7)" fill="#387b62" stroke="#2c705b" strokeWidth="1.5"/><path d={outline} fill="url(#map-land)" stroke="#d4e7b4" strokeWidth="1.5" filter="url(#illustrative-relief)" vectorEffect="non-scaling-stroke" /></g>}
      {points.map(s => { const row = lookup.get(s.code); return <g className={`map-marker ${selected.includes(s.code) ? '' : 'is-hidden'}`} key={s.code}>
        <title>{s.name}: {s.latitude}, {s.longitude}; rainfall {number(row?.rainfall_mm)} mm</title>
        <circle cx={s.x} cy={s.y} r="6" fill={categoryColor(row?.spi?.spi_usdm_category)} />
        <text x={s.x > 450 ? s.x - 10 : s.x + 10} y={s.y + 3} textAnchor={s.x > 450 ? 'end' : 'start'}>{s.code}</text>
      </g>; })}
    </g>
    <g className="map-compass" transform="translate(568 24)"><text y="-7" textAnchor="middle">N</text><path d="m0 0-6 17 6-4 6 4Z" fill="#fff" stroke="#284d61"/></g>
    <a href="https://www.geoboundaries.org/" target="_blank" rel="noreferrer"><text x="15" y="260" className="coordinate-caption">COASTLINES: GEOBOUNDARIES · CC BY 4.0</text></a>
  </svg>;
}
