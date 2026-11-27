import React, { useMemo } from 'react';
import { geoArea, geoMercator, geoPath } from 'd3-geo';
import geometry from './assets/american-samoa.json';

export default function ExplorerMap({ stations, reporting, selected, onSelect }) {
  const mapped = stations.filter(s => Number.isFinite(s.latitude) && Number.isFinite(s.longitude) && Math.abs(s.latitude) <= 90 && Math.abs(s.longitude) <= 180);
  const { projection, outline } = useMemo(() => {
    if (!mapped.length) return {};
    const west = Math.min(...mapped.map(s => s.longitude)) - .15, east = Math.max(...mapped.map(s => s.longitude)) + .15;
    const south = Math.min(...mapped.map(s => s.latitude)) - .15, north = Math.max(...mapped.map(s => s.latitude)) + .15;
    const features = geometry.features.flatMap(feature => feature.geometry.coordinates.filter(poly => poly[0].some(([lon, lat]) => lon >= west && lon <= east && lat >= south && lat <= north)).map(coordinates => {
      const island = { type: 'Feature', geometry: { type: 'Polygon', coordinates } };
      if (geoArea(island) > 2 * Math.PI) island.geometry.coordinates = coordinates.map(ring => [...ring].reverse());
      return island;
    }));
    const points = mapped.map(s => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [s.longitude, s.latitude] } }));
    const projection = geoMercator().fitExtent([[35, 30], [625, 245]], { type: 'FeatureCollection', features: [...features, ...points] });
    return { projection, outline: geoPath(projection)({ type: 'FeatureCollection', features }) };
  }, [stations]);
  return <div className="ex-map"><svg viewBox="0 0 660 275" role="group" aria-label="Published American Samoa coastlines with selectable station coordinates from the database">
    <defs><pattern id="explorer-map-grid" width="30" height="30" patternUnits="userSpaceOnUse"><path d="M30 0H0V30" fill="none" stroke="#b6d2de" strokeWidth=".5" /></pattern></defs><rect width="660" height="275" fill="url(#explorer-map-grid)" />
    {outline && <path d={outline} fill="#bed9ca" stroke="#91b8a6" strokeWidth="1" />}
    {projection && mapped.map(s => { const [x, y] = projection([s.longitude, s.latitude]); const status = s.status !== 'active' ? 'inactive' : reporting.includes(s.code) ? 'reporting' : 'delayed'; return <g key={s.code} className={`ex-map-marker ${status}`} role="button" tabIndex={0} aria-label={`Select ${s.name}: ${status === 'delayed' ? 'not reporting this week' : status}`} onClick={() => onSelect(s.code)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(s.code); } }}><circle cx={x} cy={y} r={s.code === selected ? 10 : 7} fill={s.code === selected ? '#0878af' : status === 'inactive' ? '#9daebd' : status === 'reporting' ? '#14a681' : '#dfa342'}><title>{s.name} · {s.code} · {s.latitude}, {s.longitude}</title></circle></g>; })}
    {!mapped.length && <text x="330" y="135" textAnchor="middle">No valid station coordinates available.</text>}
  </svg><p className="ex-map-credit"><a href="https://www.geoboundaries.org/" target="_blank" rel="noreferrer">geoBoundaries · CC BY 4.0</a><span>{stations.length - mapped.length > 0 ? `${stations.length - mapped.length} stations have no valid coordinates` : 'Database station coordinates'}</span></p></div>;
}
