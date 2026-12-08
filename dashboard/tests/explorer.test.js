import test from 'node:test';
import assert from 'node:assert/strict';
import { downloadExplorerData, exploreData, loadExplorerOverview, loadExplorerPage, previewExplorerExport } from '../src/explorerApi.js';

const scope = { start_date: '2025-01-01', end_date: '2025-01-03', station_codes: ['aasu_uh'], variable_codes: ['precipitation'], resolution: 'daily', chart_type: 'line' };
const jsonResponse = body => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } });

test('overview period loads summary data while fresh chat sends no date context', async () => {
  const dates = {start:'2025-12-01',end:'2025-12-31'};
  await loadExplorerOverview({dates,fetchImpl:async url=>{
    const query = new URL(url,'http://localhost').searchParams;
    assert.equal(query.get('start_date'),dates.start);
    assert.equal(query.get('end_date'),dates.end);
    return jsonResponse({stations:[],variables:[],summaries:[],reporting_station_codes:[]});
  }});
  await exploreData('show rainfall',null,null,{fetchImpl:async (url,init)=>{
    assert.equal(JSON.parse(init.body).context,null);
    return jsonResponse({scope,summary_table:[],chart_data:[],data:{rows:[]},variables:[],stations:[]});
  }});
});

test('monthly mean pagination and CSV preserve the requested statistic',async()=>{
  const monthly={...scope,resolution:'monthly',statistic:'mean'};
  const bodies=[];
  const fetchImpl=async(url,init)=>{bodies.push(JSON.parse(init.body));return url.endsWith('.csv') ? new Response('period,value\n2025-01-01,5',{headers:{'Content-Type':'text/csv'}}) : jsonResponse({rows:[],total_rows:1});};
  await loadExplorerPage(monthly,1,8,{fetchImpl});
  await downloadExplorerData(monthly,{fetchImpl});
  assert.equal(bodies[0].statistic,'mean');
  assert.equal(bodies[1].statistic,'mean');
  assert.equal(bodies[1].resolution,'monthly');
});

test('Explorer timeouts identify the Explorer instead of blaming dashboard station count', async () => {
  const fetchImpl = (url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('Cancelled', 'AbortError')), { once: true });
  });
  await assert.rejects(exploreData('rainfall in December 2025', scope, null, { fetchImpl, timeoutMs: 5 }), error => {
    assert.match(error.message, /Data Explorer request timed out/);
    assert.doesNotMatch(error.message, /fewer stations/);
    return true;
  });
});

test('follow-ups send the successful scope and an independently selected station to the server', async () => {
  const report = { scope, summary_table: [], chart_data: [], data: { rows: [] }, stations: [], variables: [] };
  let captured;
  const result = await exploreData('Now include Afono', scope, 'afono_uh', { fetchImpl: async (url, init) => { captured = { url, ...init }; return jsonResponse(report); } });
  assert.equal(result.scope.start_date, scope.start_date);
  assert.equal(captured.method, 'POST');
  assert.deepEqual(JSON.parse(captured.body), { question: 'Now include Afono', context: scope, selected_station: 'afono_uh' });
});

test('pagination and exports use the same frozen scope without chart settings or pagination leaking into CSV', async () => {
  const captured = [];
  const fetchImpl = async (url, init) => {
    captured.push({ url, body: JSON.parse(init.body) });
    return url.endsWith('.csv') ? new Response('period,value\n2025-01-01,0', { headers: { 'Content-Type': 'text/csv' } }) : jsonResponse({ rows: [], total_rows: 3 });
  };
  await loadExplorerPage(scope, 2, 8, { fetchImpl });
  await previewExplorerExport(scope, { fetchImpl });
  const blob = await downloadExplorerData(scope, { fetchImpl });
  assert.match(await blob.text(), /2025-01-01,0/);
  assert.deepEqual(captured[0].body, { ...captured[1].body, page: 2, page_size: 8 });
  assert.deepEqual(captured[1].body, captured[2].body);
  assert.equal('chart_type' in captured[2].body, false);
});

test('query and export validation failures remain visible instead of fabricating results or CSV', async () => {
  const fetchImpl = async () => new Response(JSON.stringify({ detail: 'Selection exceeds 50,000 expected daily records.' }), { status: 422 });
  await assert.rejects(exploreData('all data', scope, null, { fetchImpl }), /50,000/);
  await assert.rejects(downloadExplorerData(scope, { fetchImpl }), /50,000/);
  await assert.rejects(downloadExplorerData(scope, { fetchImpl: async () => jsonResponse({ detail: 'not csv' }) }), /CSV/);
});

test('malformed exploration responses are rejected', async () => {
  await assert.rejects(exploreData('rainfall', null, null, { fetchImpl: async () => jsonResponse({ scope }) }), /unexpected format/);
});

test('an older server gives restart guidance without masking unknown-station errors', async () => {
  await assert.rejects(exploreData('rainfall', null, null, { fetchImpl: async () => new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 }) }), /Restart the backend/);
  await assert.rejects(exploreData('rainfall', null, null, { fetchImpl: async () => new Response(JSON.stringify({ detail: 'Unknown station code: missing' }), { status: 404 }) }), /Unknown station code: missing/);
});
