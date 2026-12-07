import React, { useEffect, useRef, useState } from 'react';
import { number } from './data.js';

export const EXPLORER_COLORS = ['#1486b1', '#159e91', '#b78a37', '#9379b7', '#607fa3', '#c16f86', '#45875d', '#827447', '#7a74bb'];
const finite = value => typeof value === 'number' && Number.isFinite(value);
const dayLabel = day => new Date(day + 'T12:00:00Z').toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });

export default function ExplorerChart({ result, type }) {
  const [width, setWidth] = useState(700), [hidden, setHidden] = useState([]), [readout, setReadout] = useState('Hover a plotted observation to inspect its value.');
  const container = useRef(null);
  useEffect(() => { const observer = new ResizeObserver(([entry]) => setWidth(Math.max(300, entry.contentRect.width))); observer.observe(container.current); return () => observer.disconnect(); }, []);
  const first = result.variables[0], second = result.variables[1];
  const eligible = result.stations.filter(station => result.summary_table.some(row => row.station_code === station.code && row.variable_code === first?.code && row.expected_days > 0));
  const selected = eligible.filter(s => !hidden.includes(s.code));
  const points = result.chart_data.filter(p => selected.some(s => s.code === p.station_code));
  const compare = type === 'compare', scatter = type === 'scatter' && second;
  const comparable = result.summary_table.filter(s => s.variable_code === first?.code && !hidden.includes(s.station_code) && finite(s.value));
  const valid = scatter ? points.filter(p => finite(p.value) && finite(p.second_value)) : points.filter(p => finite(p.value));
  const values = compare ? comparable.map(p => p.value) : valid.map(p => scatter ? p.second_value : p.value);
  const min = Math.min(0, ...values), max = Math.max(1, ...values), range = max - min || 1;
  const left = compare ? Math.min(155, width * .32) : 58, right = 22, top = 34, plotHeight = compare ? Math.max(150, comparable.length * 35) : 200;
  const height = plotHeight + 90, plotWidth = Math.max(100, width - left - right);
  const y = value => top + (max - value) / range * plotHeight;
  const dates = [...new Set(points.map(p => p.date))].sort();
  const xDay = day => left + (dates.length <= 1 ? .5 : dates.indexOf(day) / (dates.length - 1)) * plotWidth;
  const xs = valid.map(p => p.value), xMin = Math.min(...xs), xMax = Math.max(...xs), xRange = xMax - xMin || 1;
  const scatterX = value => left + (value - xMin) / xRange * plotWidth;
  const stationColor = code => EXPLORER_COLORS[Math.max(0, result.stations.findIndex(s => s.code === code)) % EXPLORER_COLORS.length];
  const hint = p => `${p.station_name} · ${p.date} · ${number(p.value, 2)} ${first.unit}${scatter ? ` / ${number(p.second_value, 2)} ${second.unit}` : ''}`;
  return <div className="ex-chart" ref={container}>
    {!values.length ? <div className="ex-empty">No usable {scatter ? 'paired ' : ''}observations for this chart. Review data coverage below.</div> : <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${first?.name} ${type} chart${scatter ? ` versus ${second.name}` : ''}; missing observations are preserved`}>
      <text x={left} y="17" className="ex-axis-title">{scatter ? second.name : first?.name} ({scatter ? second.unit : first?.unit})</text>
      {Array.from({ length: 5 }, (_, i) => { const value = min + range * i / 4; return compare ? <g key={i}><line x1={left + i / 4 * plotWidth} x2={left + i / 4 * plotWidth} y1={top} y2={top + plotHeight} /><text x={left + i / 4 * plotWidth} y={top + plotHeight + 20} textAnchor="middle">{number(value, 1)}</text></g> : <g key={i}><line x1={left} x2={left + plotWidth} y1={y(value)} y2={y(value)} /><text x={left - 9} y={y(value) + 4} textAnchor="end">{number(value, 1)}</text></g>; })}
      {compare ? comparable.map((p, i) => { const start = left + (0 - min) / range * plotWidth, end = left + (p.value - min) / range * plotWidth; return <g key={p.station_code} onMouseEnter={() => setReadout(`${result.stations.find(s => s.code === p.station_code)?.name}: ${number(p.value, 2)} ${p.unit} · ${number(p.coverage_percent, 0)}% coverage`)}><text x={left - 9} y={top + 23 + i * 35} textAnchor="end">{result.stations.find(s => s.code === p.station_code)?.name.slice(0, 19)}</text><rect x={Math.min(start, end)} y={top + 8 + i * 35} width={Math.max(1, Math.abs(end - start))} height="22" rx="3" fill={stationColor(p.station_code)}><title>{p.station_code}: {number(p.value, 2)} {p.unit}; {number(p.coverage_percent, 0)}% coverage</title></rect></g>; })
        : scatter ? valid.map((p, i) => <circle key={i} cx={scatterX(p.value)} cy={y(p.second_value)} r="4" fill={stationColor(p.station_code)} opacity=".7" onMouseEnter={() => setReadout(hint(p))}><title>{hint(p)}</title></circle>)
          : selected.map((station, index) => { const series = points.filter(p => p.station_code === station.code).sort((a, b) => a.date.localeCompare(b.date)); let path = '', connected = false; for (const p of series) { if (!finite(p.value)) { connected = false; continue; } path += `${connected ? 'L' : 'M'}${xDay(p.date)},${y(p.value)} `; connected = true; } return <g key={station.code}>{type === 'line' && <path d={path} fill="none" stroke={stationColor(station.code)} strokeWidth="2" />}{series.filter(p => finite(p.value)).map(p => type === 'bar' ? <rect key={p.date} x={left + (dates.indexOf(p.date) + .1 + index * .8 / Math.max(1, selected.length)) / dates.length * plotWidth} y={Math.min(y(0), y(p.value))} width={Math.max(.4, plotWidth / dates.length * .75 / Math.max(1, selected.length))} height={Math.max(1, Math.abs(y(p.value) - y(0)))} fill={stationColor(station.code)} onMouseEnter={() => setReadout(hint(p))}><title>{hint(p)}</title></rect> : <circle key={p.date} cx={xDay(p.date)} cy={y(p.value)} r={dates.length > 100 ? 1.8 : 3} fill={stationColor(station.code)} onMouseEnter={() => setReadout(hint(p))}><title>{hint(p)}</title></circle>)}</g>; })}
      {!compare && (scatter ? [0, .5, 1].map(r => <text key={r} x={left + r * plotWidth} y={top + plotHeight + 23} textAnchor={r === 0 ? 'start' : r === 1 ? 'end' : 'middle'}>{number(xMin + xRange * r, 1)}</text>) : [...new Set([0, Math.floor((dates.length - 1) / 2), dates.length - 1])].filter(i => i >= 0).map(i => <text key={i} x={type === 'bar' ? left + (i + .5) / dates.length * plotWidth : xDay(dates[i])} y={top + plotHeight + 23} textAnchor={i === 0 ? 'start' : i === dates.length - 1 ? 'end' : 'middle'}>{dayLabel(dates[i])}</text>))}
      {scatter && <text x={left + plotWidth / 2} y={height - 12} textAnchor="middle">{first.name} ({first.unit})</text>}
    </svg>}
    <div className="ex-chart-legend">{eligible.map(s => <button key={s.code} aria-pressed={!hidden.includes(s.code)} onClick={() => setHidden(items => items.includes(s.code) ? items.filter(code => code !== s.code) : [...items, s.code])}><i style={{ background: stationColor(s.code) }} />{s.name}</button>)}</div><p className="ex-chart-readout" role="status">{readout}</p>
  </div>;
}
