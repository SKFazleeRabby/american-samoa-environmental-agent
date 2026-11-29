import React from 'react';
import { categoryColor, dateLabel, isNumber, lineSegments, mapCoordinates, number, statusLabel } from './data.js';

export function coverageLabel(row) {
  if (!row) return 'Coverage unavailable';
  return `${number(row.record_coverage_pct, 1)}% records · ${isNumber(row.sampling_completeness_pct) ? `${number(row.sampling_completeness_pct, 1)}% sampling completeness` : 'sampling completeness unknown'}`;
}

export function Empty({ children = 'No usable observations for this period.' }) {
  return <div className="empty-state" role="status"><svg><use href="#info" /></svg><span>{children}</span></div>;
}

function Grid({ width, height, max, steps = 4 }) {
  return Array.from({ length: steps + 1 }, (_, i) => <g key={i}>
    <line className="grid-line" x1="35" x2={35 + width} y1={12 + height * i / steps} y2={12 + height * i / steps} />
    <text x="25" y={16 + height * i / steps} textAnchor="end">{number(max - max * i / steps, max > 10 ? 0 : 1)}</text>
  </g>);
}

function Lines({ values, width, height, max, color, dashed = false }) {
  return lineSegments(values, width, height, max).map((points, i) => <g key={i}>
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
  const keys = ['rainfall_mm', 'historical_mean_mm', 'previous_period_mm'];
  const values = keys.flatMap(key => points.map(p => p[key])).filter(isNumber);
  if (!values.length) return <Empty>No daily rainfall or comparison observations in this window.</Empty>;
  const max = Math.max(1, ...values) * 1.15;
  return <svg viewBox="0 0 720 240" role="img" aria-label="Database rainfall, historical daily mean, and previous-period rainfall; gaps are preserved">
    <Grid width={665} height={181} max={max} />
    {keys.map((key, i) => <Lines key={key} values={points.map(p => p[key])} width={665} height={181} max={max} color={['#4d94fc', '#88bdbc', '#b9b9d5'][i]} dashed={i > 0} />)}
    <DateAxis points={points} width={665} y={219} />
  </svg>;
}

export function TrendChart({ points = [] }) {
  const values = points.map(p => p.cumulative_rainfall_mm);
  if (!values.some(isNumber)) return <Empty>No recorded rainfall is available to accumulate.</Empty>;
  const max = Math.max(1, ...values.filter(isNumber)) * 1.15;
  return <svg viewBox="0 0 410 161" role="img" aria-label="Accumulated available daily rainfall; missing rainfall is not estimated">
    <Grid width={355} height={115} max={max} steps={3} /><Lines values={values} width={355} height={115} max={max} color="#3e9fb6" />
    <DateAxis points={points} width={355} y={153} />
  </svg>;
}

export function PercentileChart({ historical }) {
  const daily = historical?.comparison.comparison_basis === 'mean_available_daily_rainfall';
  const unit = daily ? 'mm/day' : 'mm';
  const entries = [...(historical?.windows || []).map(w => ({ label: String(w.year), value: daily ? w.analysis_mean_mm_per_day : w.rainfall_mm })), { label: 'Current', value: daily ? historical?.comparison.analysis_mean_mm_per_day : historical?.comparison.observed_rainfall_mm }];
  if (!entries.some(p => isNumber(p.value))) return <Empty>No current or matched historical rainfall observations.</Empty>;
  const max = Math.max(1, ...entries.map(e => e.value).filter(isNumber)) * 1.15;
  const step = 355 / entries.length, barWidth = Math.max(3, step * .65);
  return <svg viewBox="0 0 410 160" role="img" aria-label={`Matched baseline rainfall and current available-data ${daily ? 'daily mean' : 'total'}; missing years are gaps`}>
    <Grid width={355} height={110} max={max} />
    {entries.map((entry, i) => {
      const x = 35 + i * step;
      return <g key={entry.label}><title>{entry.label}: {isNumber(entry.value) ? `${number(entry.value)} ${unit}` : 'missing data'}</title>
        {isNumber(entry.value) ? <rect x={x} y={122 - entry.value / max * 110} width={barWidth} height={entry.value / max * 110} fill={i === entries.length - 1 ? '#2698aa' : '#bbccd2'} rx="1" />
          : <line x1={x} x2={x + barWidth} y1="123" y2="123" stroke="#d2dbe3" strokeWidth="2" />}
        {(i % 5 === 0 || i === entries.length - 1) && <text x={x} y="145" textAnchor={i === entries.length - 1 ? 'end' : 'start'}>{entry.label}</text>}
      </g>;
    })}
  </svg>;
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
        {h !== null ? <rect x={x} y={162 - h} width={width} height={h} fill="#92a4b9" rx="2" /> : <text x={x} y="154">—</text>}
        {h !== null && stations.length <= 12 && <text x={x + width / 2} y={154 - h} textAnchor="middle">{number(s.rainfall_mm, 0)}</text>}
        <text x={x} y="184" transform={`rotate(35 ${x} 184)`}>{s.station.code.length > 12 ? `${s.station.code.slice(0, 10)}…` : s.station.code}</text>
      </g>;
    })}
  </svg>;
}

export function StationRows({ stations = [] }) {
  if (!stations.length) return <Empty>No station report available.</Empty>;
  return stations.map(s => <div className="attention-row" key={s.station.code}>
    <span className="station-name"><i className="dot" style={{ background: s.color }} />{s.station.name}</span>
    <span className="station-reading" style={{ color: s.color }}>{number(s.rainfall_mm)}<small>mm</small></span>
    <span className="station-description">{s.observed_days} recorded days · {s.missing_days} missing · {statusLabel(s.status)}</span>
    <span className="station-description">{coverageLabel(s)}</span>
    <span className="station-description station-detail">{isNumber(s.longest_confirmed_dry_spell_days) ? `${s.longest_confirmed_dry_spell_days} confirmed dry days` : 'Dry run unavailable'}</span>
    <span className="station-description">SPI-3: {isNumber(s.spi?.spi) ? number(s.spi.spi, 2) : statusLabel(s.spi?.status)}</span>
  </div>);
}

export function WeeklyBars({ weeks = [] }) {
  if (!weeks.length) return <Empty>No weekly records available.</Empty>;
  return weeks.map(week => <div className="week" key={week.end_date}><small>{dateLabel(week.assessment_date || week.end_date)}</small>
    <div title={`${week.assessment_date ? `SPI-3 ${number(week.spi_3, 2)}; matched percentile ${number(week.empirical_percentile, 1)}%; analysis ${week.analysis_start_date} to ${week.analysis_end_date}; ${number(week.analysis_record_coverage_pct, 1)}% analysis station-days. ` : ''}${week.start_date} to ${week.end_date}: ${coverageLabel(week)}; ${week.missing_days} missing days`} style={week.assessment_date ? { backgroundColor: categoryColor(week.calculated_category), color: '#172b36' } : undefined} className={`week-block ${week.rainfall_mm === null || week.status !== 'ok' ? 'future' : week.below_reference ? '' : 'wet'}`}>
      {week.assessment_date ? (week.calculated_category === 'None' ? 'Normal' : week.calculated_category || '-') : number(week.rainfall_mm, 0)}<small>{week.assessment_date ? `${number(week.rainfall_mm, 0)} mm/week` : week.rainfall_mm === null ? 'gap' : 'mm'}</small>
    </div>
    <small>{number(week.record_coverage_pct, 0)}% records</small><small>{isNumber(week.sampling_completeness_pct) ? `${number(week.sampling_completeness_pct, 0)}% sampling` : 'sampling unknown'}</small>
  </div>);
}

export function StationMap({ stations = [], selected = [], rows = [], zoom }) {
  const points = mapCoordinates(stations);
  const lookup = new Map(rows.map(row => [row.station.code, row]));
  if (!points.length) return <Empty>Station coordinates are unavailable.</Empty>;
  return <svg className="island-map" viewBox="0 0 600 275" role="img" aria-label="Station locations plotted from database latitude and longitude">
    <defs><pattern id="coordinate-grid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#c4d7da" strokeWidth=".7" /></pattern></defs>
    <rect width="600" height="275" fill="#e7eff0" /><rect width="600" height="275" fill="url(#coordinate-grid)" />
    <g transform={`translate(${300 * (1 - zoom)},${135 * (1 - zoom)}) scale(${zoom})`}>
      {points.map(s => { const row = lookup.get(s.code); return <g className={`map-marker ${selected.includes(s.code) ? '' : 'is-hidden'}`} key={s.code}>
        <title>{s.name}: {s.latitude}, {s.longitude}; rainfall {number(row?.rainfall_mm)} mm</title>
        <circle cx={s.x} cy={s.y} r="6" fill={categoryColor(row?.spi?.spi_usdm_category)} />
        <text x={s.x > 450 ? s.x - 10 : s.x + 10} y={s.y + 3} textAnchor={s.x > 450 ? 'end' : 'start'}>{s.code}</text>
      </g>; })}
    </g>
    <text x="15" y="260" className="coordinate-caption">LATITUDE / LONGITUDE · STATION METADATA</text>
  </svg>;
}
