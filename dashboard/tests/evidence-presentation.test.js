import test from 'node:test';
import assert from 'node:assert/strict';
import {evidenceFacts,evidenceStatus} from '../src/evidencePresentation.js';

test('evidence summaries distinguish preview size from record counts and retain exact dates',()=>{
  assert.deepEqual(evidenceFacts({selection:{start_date:'2026-11-01',end_date:'2026-11-30',station_codes:['Aasu Uh','Afono Uh']},preview:{rows:[{rainfall:0},{rainfall:null}],total:1000}}),[
    '2026-11-01 → 2026-11-30','Aasu Uh, Afono Uh','2 preview rows']);
  assert.deepEqual(evidenceFacts({pdf_page:16}),['PDF page 16']);
});
test('retrieved sources and tool results are never labeled as verified citations',()=>{
  assert.equal(evidenceStatus({kind:'data'}),'Data tool result');
  assert.equal(evidenceStatus({kind:'web',verification:'retrieved'}),'Retrieved only');
  assert.equal(evidenceStatus({kind:'web',cited:true}),'Cited source');
  assert.equal(evidenceStatus({verification:'citation_verified'}),'Quote verified');
});
