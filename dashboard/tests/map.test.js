import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { stationMapGeometry } from '../src/mapGeometry.js';

const coastline = JSON.parse(readFileSync(new URL('../src/assets/american-samoa.json', import.meta.url)));

test('dashboard includes published coastlines with projected station coordinates', () => {
  const result = stationMapGeometry([
    { code: 'Poloa Uh', longitude: -170.831, latitude: -14.323 },
    { code: 'Afono Uh', longitude: -170.65, latitude: -14.26 },
    { code: 'missing', longitude: null, latitude: null },
  ], coastline);
  assert.ok(result.outline?.startsWith('M'), 'The map must include coastline geometry, not only markers');
  assert.ok(!/NaN|Infinity/.test(result.outline));
  assert.equal(result.points.length, 2);
  assert.ok(result.points[0].x < result.points[1].x, 'Western stations stay west of eastern stations');
  assert.ok(result.points[0].y > result.points[1].y, 'Southern stations stay south of northern stations');
  for (const point of result.points) {
    assert.ok(point.x >= 30 && point.x <= 570);
    assert.ok(point.y >= 25 && point.y <= 225);
  }
});

test('map does not fabricate stations when coordinates are missing', () => {
  assert.deepEqual(stationMapGeometry([{ code: 'unknown', latitude: null, longitude: null }], coastline), {
    points: [], outline: null,
  });
});
