import test from 'node:test';
import assert from 'node:assert/strict';
import {explorerErrorMessage} from '../src/explorerPresentation.js';

test('validation feedback retains the action and removes server diagnostics',()=>{
  assert.equal(explorerErrorMessage("1 validation error for ExplorerScope\nValue error, Choose an inclusive reporting period of 1–366 days. [type=value_error, input_value={'start_date': '2024-01-01'}, input_type=dict]\nFor further information visit https://errors.pydantic.dev/2.14/v/value_error"),
    'Choose an inclusive reporting period of 1–366 days.');
  assert.equal(explorerErrorMessage('2 validation errors for ExplorerScope\nstation_codes\nField required'),
    'Check your stations, variables, and dates, then try again.');
});
test('network and station guidance remain actionable',()=>{
  assert.equal(explorerErrorMessage('Station not found. Select a known station.'),'Station not found. Select a known station.');
  assert.equal(explorerErrorMessage('The Explorer request timed out. Try a shorter date range.'),'The Explorer request timed out. Try a shorter date range.');
});
