import test from 'node:test';
import assert from 'node:assert/strict';
import { completedLocalDate, rangeDates, assessmentDates, assessmentInRange, localToday, number, lineSegments, mapCoordinates, stationRows, updatesByVariable } from '../src/data.js';

test('report dates use the last completed Samoa day, not UTC or the browser timezone', () => {
  assert.equal(completedLocalDate(new Date('2026-11-20T08:00:00Z')), '2026-11-18');
  assert.equal(completedLocalDate(new Date('2026-11-20T12:00:00Z')), '2026-11-19');
  assert.deepEqual(rangeDates(10, '2024-03-01'), { start: '2024-02-21', end: '2024-03-01' });
});

test('measured zero remains visible; null and nonfinite values are unavailable', () => {
  assert.equal(number(0), '0.0');
  for (const value of [null, undefined, NaN, Infinity, '95.8']) assert.equal(number(value), '—');
  assert.equal(number(-1.35, 2), '-1.35');
});

test('missing chart days split paths without changing the date positions', () => {
  const segments = lineSegments([0, null, 2], 100, 50, 2);
  assert.equal(segments.length, 2);
  assert.deepEqual(segments[0], [{ x: 35, y: 62, value: 0 }]);
  assert.deepEqual(segments[1], [{ x: 135, y: 12, value: 2 }]);
  assert.equal(lineSegments([null, undefined], 100, 50, 1).length, 0);
  assert.ok(Number.isFinite(lineSegments([0], 100, 50, 1)[0][0].x));
});

test('map uses only real valid coordinates and does not invent missing locations', () => {
  const points = mapCoordinates([{ code: 'A', latitude: -14.3, longitude: -170.7 },
    { code: 'missing', latitude: null, longitude: null }, { code: 'invalid', latitude: 100, longitude: -170 }]);
  assert.equal(points.length, 1);
  assert.equal(points[0].code, 'A');
  assert.equal(points[0].x, 300);
  assert.ok(Number.isFinite(points[0].y));
  assert.deepEqual(mapCoordinates([]), []);
});

test('station rows preserve unavailable SPI and complete zero-rainfall totals', () => {
  const rows = stationRows({ stations: { stations: [{ station: { code: 'A' }, rainfall_mm: 0 }] },
    drought: { stations: [{ station_code: 'A', spi: { results: [{ timescale_months: 3, spi: null, spi_usdm_category: null }] } }] } });
  assert.equal(rows[0].rainfall_mm, 0);
  assert.equal(rows[0].spi.spi, null);
  assert.equal(rows[0].color, '#91a6b8');
});

test('latest timestamps compare actual instants across offsets', () => {
  const updates = updatesByVariable([
    { variable_code: 'rain', latest_observed_at: '2026-11-20T09:00:00+02:00' },
    { variable_code: 'rain', latest_observed_at: '2026-11-20T08:00:00Z' },
  ]);
  assert.equal(updates.length, 1);
  assert.equal(updates[0].latest_observed_at, '2026-11-20T08:00:00Z');
});


test('weekly assessment rolls over at Tuesday 12 UTC and ends Monday', () => {
  assert.equal(assessmentDates(undefined, new Date('2026-11-24T11:59:59Z')).assessment_date, '2026-11-17');
  assert.deepEqual(assessmentDates(undefined, new Date('2026-11-24T12:00:00Z')), { start: '2026-11-17', end: '2026-11-23', assessment_date: '2026-11-24' });
  assert.throws(() => assessmentDates('2026-11-23'), /Tuesday/);
  assert.throws(() => assessmentDates('2026-12-01', new Date('2026-11-28T12:00:00Z')), /cutoff/);
});


test('arbitrary observation ranges select their last Tuesday assessment', () => {
  const now = new Date('2026-11-29T03:00:00Z');
  for (const [start, end, expected] of [
    ['2026-11-21', '2026-11-28', '2026-11-24'],
    ['2026-11-19', '2026-11-26', '2026-11-24'],
    ['2026-11-10', '2026-11-26', '2026-11-24'],
    ['2026-11-10', '2026-11-20', '2026-11-17'],
    ['2026-11-25', '2026-11-28', null],
  ]) assert.equal(assessmentInRange({ start, end }, now), expected);
  assert.equal(localToday(now), '2026-11-28');
});
