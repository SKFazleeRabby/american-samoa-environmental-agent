import test from 'node:test';
import assert from 'node:assert/strict';
import { explorerQueryContext, queryShareUrl, readSavedQueries, readSharedQuery, saveQuery, SAVED_QUERY_KEY, rainfallAnswer } from '../src/explorerPresentation.js';

const scope = {start_date:'2026-11-23',end_date:'2026-11-28',station_codes:['Aasu Uh'],variable_codes:['precipitation'],resolution:'daily',chart_type:'line',statistic:'metadata'};

test('rainfall answer sums only observed station totals and preserves measured zero', () => {
  const result = {variables:[{code:'precipitation'}],summary_table:[{variable_code:'precipitation',value:10,unit:'mm',aggregation:'sum'},{variable_code:'precipitation',value:0,unit:'mm',aggregation:'sum'},{variable_code:'precipitation',value:null,unit:'mm',aggregation:'sum'}]};
  assert.deepEqual(rainfallAnswer(result),{value:10,unit:'mm',stations:2});
  result.summary_table[0].aggregation='mean'; assert.equal(rainfallAnswer(result),null);
  assert.equal(rainfallAnswer({variables:[{code:'air_temp'}],summary_table:[]}),null);
});

test('saved queries retain canonical scopes, deduplicate and restore from device storage', () => {
  const data = new Map(), storage = {getItem:key=>data.get(key),setItem:(key,value)=>data.set(key,value)};
  const item = {question:'Compare rainfall & coverage',scope};
  let saved = saveQuery(storage,[],item); saved = saveQuery(storage,saved,item);
  assert.equal(saved.length,1);
  assert.deepEqual(readSavedQueries(storage),[item]);
  data.set(SAVED_QUERY_KEY,JSON.stringify([{question:'Invalid',scope:{...scope,start_date:'not a date'}},item]));
  assert.deepEqual(readSavedQueries(storage),[item]);
  assert.throws(()=>saveQuery({setItem:()=>{throw new Error('Storage unavailable');}},[],item),/Storage unavailable/);
});

test('share links restore question and scope without losing punctuation or station codes', () => {
  const question = 'Compare Aasu & Afono: rainfall + coverage?';
  const link = new URL(queryShareUrl('http://localhost:8080/#dashboard',question,scope));
  assert.equal(link.hash,'#explorer');
  assert.deepEqual(readSharedQuery(link.search),{question,scope});
  assert.equal(readSharedQuery('?explorerQuery=x&explorerScope=bad-json'),null);
  assert.equal(readSharedQuery(new URLSearchParams({explorerQuery:'x',explorerScope:JSON.stringify({...scope,end_date:'2026-02-30'})}).toString()),null);
});

test('chat context comes only from previous chat, independently of overview dates', () => {
  assert.equal(explorerQueryContext(scope),scope);
  assert.equal(explorerQueryContext(null),null);
  assert.equal(explorerQueryContext(undefined),null);
  // Passing legacy overview arguments cannot inject or replace chat dates.
  const dates = {start:'2025-12-01',end:'2025-12-31'};
  assert.equal(explorerQueryContext(scope,dates,true,{}),scope);
  assert.equal(explorerQueryContext(null,dates,true,{}),null);
});
