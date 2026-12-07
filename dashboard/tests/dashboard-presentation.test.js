import test from 'node:test';
import assert from 'node:assert/strict';
import { percentileCondition, sortedRainfallEntries, stationBaselineRows, assessmentStationOptions, dateRangeError, monthDays, shiftMonth } from '../src/dashboardPresentation.js';

test('percentile classification follows USDM boundaries, including fractional percentiles', () => {
  for (const [value,code] of [[0,'D4'],[2,'D4'],[2.001,'D3'],[5,'D3'],[5.001,'D2'],[10,'D2'],[10.001,'D1'],[20,'D1'],[20.001,'D0'],[30,'D0'],[30.001,'None'],[100,'None']]) assert.equal(percentileCondition(value).code,code);
  for (const value of [null,undefined,-1,101,NaN]) assert.equal(percentileCondition(value),null);
});

test('ranked rainfall includes current value at its true position, preserves zero, and excludes missing years', () => {
  const rows = sortedRainfallEntries({comparison:{comparison_basis:'mean_available_daily_rainfall',analysis_mean_mm_per_day:2},windows:[{year:2000,analysis_mean_mm_per_day:10},{year:2001,analysis_mean_mm_per_day:null},{year:2002,analysis_mean_mm_per_day:0},{year:2003,analysis_mean_mm_per_day:5}]});
  assert.deepEqual(rows.map(row=>row.value),[0,2,5,10]);
  assert.equal(rows[1].current,true);
  assert.equal(rows[0].label,'2002');
});

test('station baselines compare matched daily means, never the selected-period total', () => {
  const rows = stationBaselineRows({stations:{stations:[{station:{code:'A',name:'Alpha'},rainfall_mm:9999}]},drought:{stations:[{station_code:'A',historical_comparison:{analysis_mean_mm_per_day:5,historical_mean_mm_per_day:10,historical_windows:30}},{station_code:'B',historical_comparison:{analysis_mean_mm_per_day:0,historical_mean_mm_per_day:0}},{station_code:'C',historical_comparison:{analysis_mean_mm_per_day:null,historical_mean_mm_per_day:2}}]}});
  assert.equal(rows[0].name,'Alpha'); assert.equal(rows[0].change,-50); assert.equal(rows[0].below,true);
  assert.equal(rows[1].change,null); assert.equal(rows[2].below,null);
});

test('station filter allows only the server assessment network and preserves excluded-station policy', () => {
  const catalog = [{code:'rain'},{code:'stream'},{code:'excluded',analysis_excluded:true},{code:'unused'}];
  assert.deepEqual(assessmentStationOptions(catalog,['rain','excluded']).map(row=>row.code),['rain']);
  assert.deepEqual(assessmentStationOptions(catalog,[]),[]);
});

test('calendar handles leap days, Monday-first weeks and year transitions', () => {
  assert.equal(monthDays('2024-02').days.length,29);
  assert.equal(monthDays('2023-02').days.length,28);
  assert.equal(monthDays('2026-11').offset,6);
  assert.equal(shiftMonth('2026-12',1),'2027-01');
  assert.equal(shiftMonth('2026-01',-1),'2025-12');
});

test('a single baseline window does not produce an attention ranking', () => {
  const [row] = stationBaselineRows({drought:{stations:[{station_code:'A',historical_comparison:{analysis_mean_mm_per_day:1,historical_mean_mm_per_day:10,historical_windows:1}}]}});
  assert.equal(row.below,null); assert.equal(row.change,null);
});

test('date ranges accept 366 inclusive days, reject inverted or future windows, and require both endpoints', () => {
  const today = '2026-11-29';
  assert.equal(dateRangeError({start:'2024-01-01',end:'2024-12-31'},today),'');
  assert.match(dateRangeError({start:'2024-01-01',end:'2025-01-01'},today),/366/);
  assert.match(dateRangeError({start:'2026-11-29',end:'2026-11-28'},today),/on or after/);
  assert.match(dateRangeError({start:'2026-11-29',end:'2026-11-30'},today),/today/);
  assert.match(dateRangeError({start:'2026-11-29',end:''},today),/both/);
});
