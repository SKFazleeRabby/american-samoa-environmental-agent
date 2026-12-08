import test from 'node:test';
import assert from 'node:assert/strict';
import { explorerChartView } from '../src/explorerPresentation.js';

test('chart selection preserves each variable values, units, gaps and the full download scope', () => {
  const result = {
    variables: [{code:'precipitation', name:'Rainfall', unit:'mm'}, {code:'air_temp', name:'Temperature', unit:'C'}],
    scope: {variable_codes:['precipitation','air_temp']},
    chart_data: [
      {date:'2026-01-01', variable_code:'precipitation', value:0, second_value:25},
      {date:'2026-01-01', variable_code:'air_temp', value:25},
      {date:'2026-01-02', variable_code:'precipitation', value:null},
      {date:'2026-01-02', variable_code:'air_temp', value:26},
    ],
  };
  const rainfall = explorerChartView(result, 'precipitation');
  assert.deepEqual(rainfall.chart_data.map(p=>p.value), [0,null]);
  assert.equal(rainfall.variables[0].unit, 'mm');
  const temperature = explorerChartView(result, 'air_temp');
  assert.deepEqual(temperature.chart_data.map(p=>p.value), [25,26]);
  assert.equal(temperature.variables[0].unit, 'C');
  assert.deepEqual(temperature.scope.variable_codes, ['precipitation','air_temp']);
  assert.equal(result.chart_data.length, 4);
  assert.equal(result.variables[0].code, 'precipitation');
});

test('legacy chart points are never relabeled as a different variable', () => {
  const result = {variables:[{code:'rain',unit:'mm'},{code:'temp',unit:'C'}], chart_data:[{value:15}]};
  assert.deepEqual(explorerChartView(result,'temp').chart_data, []);
  assert.deepEqual(explorerChartView(result,'rain').chart_data, [{value:15}]);
});
