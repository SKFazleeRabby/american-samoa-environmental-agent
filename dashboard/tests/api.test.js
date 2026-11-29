import test from 'node:test';
import assert from 'node:assert/strict';
import { loadCatalog, loadCurrentConditions, loadReport, loadStationCsv, reportQuery } from '../src/api.js';

const filters = { dates: { start: '2025-09-01', end: '2025-09-30' }, selected: null };
const payload = () => ({ metadata: { station_codes: ['A'] }, overview: { metrics: [] }, rainfall: { points: [] },
  drought: { area: { spi: { results: [] } } }, stations: { stations: [] }, historical: { windows: [] },
  weekly: { weeks: [] }, alerts: { insights: [] }, data_status: { updates: [] } });

test('filters encode canonical station codes independently and retain exact dates', () => {
  const params = new URLSearchParams(reportQuery({ ...filters, selected: ['Toa Ridge & North', 'B'] }));
  assert.deepEqual(params.getAll('station_codes'), ['Toa Ridge & North', 'B']);
  assert.equal(params.get('start_date'), '2025-09-01');
  assert.equal(new URLSearchParams(reportQuery(filters)).has('station_codes'), false);
  assert.throws(() => reportQuery({ ...filters, selected: [] }), /at least one/);
});

test('successful report keeps the server payload, without mock fallback values', async () => {
  const fixture = payload();
  fixture.rainfall.points = [{ date: '2025-09-01', rainfall_mm: null }];
  const report = await loadReport(filters, { fetchImpl: async url => {
    assert.match(url, /^\/api\/v1\/dashboard\?/);
    return Response.json(fixture);
  } });
  assert.deepEqual(report, fixture);
  assert.equal(report.rainfall.points[0].rainfall_mm, null);
});

test('invalid JSON or API shape raises a useful connection error', async () => {
  await assert.rejects(loadReport(filters, { fetchImpl: async () => new Response('<html>not the API</html>') }), /invalid response/);
  await assert.rejects(loadReport(filters, { fetchImpl: async () => Response.json({}) }), /API contract/);
});

test('HTTP validation and database errors are visible instead of becoming empty charts', async () => {
  await assert.rejects(loadReport(filters, { fetchImpl: async () => Response.json({ detail: 'Database is temporarily unavailable.' }, { status: 503 }) }), /Database is temporarily unavailable/);
  await assert.rejects(loadReport(filters, { fetchImpl: async () => Response.json({ detail: [{ msg: 'Invalid date range' }] }, { status: 422 }) }), /Invalid date range/);
});

test('network failure never substitutes sample observations', async () => {
  await assert.rejects(loadReport(filters, { fetchImpl: async () => { throw new TypeError('fetch failed'); } }), /Cannot reach/);
});

test('cancellation propagates, and a timeout explains how to retry', async () => {
  const abortingFetch = (url, { signal }) => new Promise((resolve, reject) => {
    if (signal.aborted) reject(new DOMException('Cancelled', 'AbortError'));
    signal.addEventListener('abort', () => reject(new DOMException('Cancelled', 'AbortError')), { once: true });
  });
  const controller = new AbortController();
  const task = loadReport(filters, { signal: controller.signal, fetchImpl: abortingFetch });
  controller.abort();
  await assert.rejects(task, { name: 'AbortError' });
  await assert.rejects(loadReport(filters, { timeoutMs: 5, fetchImpl: abortingFetch }), /timed out/);
});

test('CSV export requests the backend using the same selected stations and dates', async () => {
  const blob = await loadStationCsv({ ...filters, selected: ['A'] }, { fetchImpl: async (url, options) => {
    assert.match(url, /stations\.csv\?/);
    assert.equal(new URLSearchParams(url.split('?')[1]).get('station_codes'), 'A');
    assert.equal(options.headers.Accept, 'text/csv');
    return new Response('station_code,rainfall_mm\nA,0\n', { headers: { 'content-type': 'text/csv' } });
  } });
  assert.match(await blob.text(), /A,0/);
});

test('catalog failure is distinguishable from an empty catalog', async () => {
  assert.deepEqual(await loadCatalog({ fetchImpl: async () => Response.json([]) }), []);
  await assert.rejects(loadCatalog({ fetchImpl: async () => Response.json({ error: true }) }), /unexpected format/);
});

test('current conditions load independently with exact scope and preserve gaps and zero', async () => {
  const fixture = { metadata: { station_codes: ['A'] }, metrics: [
    { code: 'rainfall', value: null }, { code: 'air_temperature', value: 0 },
  ] };
  const result = await loadCurrentConditions({ ...filters, selected: ['A'] }, { fetchImpl: async url => {
    assert.match(url, /^\/api\/v1\/dashboard\/current\?/);
    const query = new URLSearchParams(url.split('?')[1]);
    assert.equal(query.get('start_date'), filters.dates.start);
    assert.deepEqual(query.getAll('station_codes'), ['A']);
    return Response.json(fixture);
  } });
  assert.deepEqual(result, fixture);
  await assert.rejects(loadCurrentConditions(filters, { fetchImpl: async () => Response.json({}) }), /API contract/);
});


test('weekly requests send the assessment date without conflicting custom dates', () => {
  const params = new URLSearchParams(reportQuery({ dates: { start: '2026-11-17', end: '2026-11-23', assessment_date: '2026-11-24' }, selected: null }));
  assert.equal(params.get('assessment_date'), '2026-11-24');
  assert.equal(params.has('start_date'), false);
  assert.equal(params.has('end_date'), false);
});
