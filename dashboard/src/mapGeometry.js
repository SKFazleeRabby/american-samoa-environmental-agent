import { geoArea, geoMercator, geoPath } from 'd3-geo';

export function stationMapGeometry(stations, geometry) {
  const usable = stations.filter(s => Number.isFinite(s.latitude) && Number.isFinite(s.longitude)
    && Math.abs(s.latitude) <= 90 && Math.abs(s.longitude) <= 180);
  if (!usable.length) return { points: [], outline: null };
  const west = Math.min(...usable.map(s => s.longitude)) - .15;
  const east = Math.max(...usable.map(s => s.longitude)) + .15;
  const south = Math.min(...usable.map(s => s.latitude)) - .15;
  const north = Math.max(...usable.map(s => s.latitude)) + .15;
  const islands = geometry.features.flatMap(feature => {
    const polygons = feature.geometry.type === 'Polygon'
      ? [feature.geometry.coordinates] : feature.geometry.coordinates;
    return polygons.filter(poly => poly[0].some(([lon, lat]) => lon >= west && lon <= east && lat >= south && lat <= north))
      .map(coordinates => {
        const island = { type: 'Feature', geometry: { type: 'Polygon', coordinates } };
        // GeoJSON sources may use the opposite winding to D3's spherical convention.
        if (geoArea(island) > 2 * Math.PI) island.geometry.coordinates = coordinates.map(ring => [...ring].reverse());
        return island;
      });
  });
  const positions = usable.map(s => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [s.longitude, s.latitude] } }));
  const projection = geoMercator().fitExtent([[30, 25], [570, 225]], { type: 'FeatureCollection', features: [...islands, ...positions] });
  return {
    outline: geoPath(projection)({ type: 'FeatureCollection', features: islands }),
    points: usable.map(s => {
      const [x, y] = projection([s.longitude, s.latitude]);
      return { ...s, x, y };
    }),
  };
}
