import test from 'node:test';
import assert from 'node:assert/strict';
import {streamChatMessage} from '../src/chatApi.js';
import {applyChatEvent,initialProgress,sourceHref,groupEvidence,pendingAnswer,progressDuration} from '../src/chatProgress.js';

const id='3952d0fa-76c0-4cd8-91b5-e8d66755969d';
const final={type:'complete',conversation_id:id,route:'analytic',answer:{content:'Reviewed answer',visualizations:[],evidence:[]}};
const frame=event=>'data: '+JSON.stringify(event)+'\n\n';
function response(parts) {
  const encoder=new TextEncoder();
  return new Response(new ReadableStream({start(controller){for(const part of parts) controller.enqueue(typeof part==='string'?encoder.encode(part):part);controller.close();}}),
    {headers:{'Content-Type':'text/event-stream'}});
}

test('SSE handles arbitrary UTF-8 and frame boundaries, progress and authoritative final replacement',async()=>{
  const raw=new TextEncoder().encode(frame({type:'progress',stage:'analyze',label:'Analyzing',status:'running'})+
    frame({type:'draft',content:'Rainfall at Aasu — checking'})+frame(final));
  const parts=Array.from(raw,byte=>new Uint8Array([byte]));
  const events=[];
  const result=await streamChatMessage('Compare',null,{fetchImpl:async(url,options)=>{
    assert.equal(url,'/api/v1/chat/stream');assert.equal(JSON.parse(options.body).conversation_id,null);return response(parts);
  },onEvent:event=>events.push(event)});
  assert.deepEqual(events.map(e=>e.type),['progress','draft','complete']);
  assert.match(events[1].content,/—/);
  assert.equal(result.answer.content,'Reviewed answer');
});

test('a midstream rate limit retains its status and never completes an answer',async()=>{
  await assert.rejects(streamChatMessage('Compare',id,{fetchImpl:async()=>response([
    frame({type:'draft',content:'Incomplete'}),frame({type:'error',status:429,detail:'Try again in 7 seconds',retry_after:'7'})]),
  }),error=>error.status===429 && error.retryAfter==='7');
});

test('truncated streams, invalid finals and malformed events fail rather than saving draft text',async()=>{
  for(const parts of [[frame({type:'draft',content:'Incomplete'})], ['data: bad json\n\n'],[frame({...final,answer:{content:'',visualizations:[]}})]]){
    await assert.rejects(streamChatMessage('Compare',null,{fetchImpl:async()=>response(parts)}));
  }
});

test('stream body can be cancelled and network timeouts remain actionable',async()=>{
  const controller=new AbortController();let bodyCancelled=false;
  const pending=streamChatMessage('Compare',null,{signal:controller.signal,fetchImpl:async()=>new Response(new ReadableStream({cancel(){bodyCancelled=true;}}),{headers:{'Content-Type':'text/event-stream'}})});
  await new Promise(resolve=>setTimeout(resolve,0));controller.abort();
  await assert.rejects(pending,{name:'AbortError'});assert.equal(bodyCancelled,true);
  await assert.rejects(streamChatMessage('Compare',null,{timeoutMs:5,fetchImpl:async()=>new Response(new ReadableStream(),{headers:{'Content-Type':'text/event-stream'}})}),/timed out/);
});

test('progress, evidence and charts update without changing persisted final answers',()=>{
  let live=initialProgress();
  live=applyChatEvent(live,{type:'progress',stage:'query',label:'Querying',status:'running'});
  live=applyChatEvent(live,{type:'progress',stage:'query',label:'Querying',status:'complete'});
  assert.equal(live.activity.length,1);
  live=applyChatEvent(live,{type:'evidence',evidence:{id:'doc1',pdf_page:3}});
  live=applyChatEvent(live,{type:'evidence',evidence:{id:'doc1',pdf_page:7}});
  assert.equal(live.evidence.length,1);assert.equal(live.evidence[0].pdf_page,7);
  assert.equal(sourceHref({url:'javascript:alert(1)'}),null);
  assert.equal(sourceHref({url:'https://example.org/paper.pdf',pdf_page:7}),'https://example.org/paper.pdf#page=7');
  assert.equal(sourceHref({url:'https://example.org/article',pdf_page:7}),'https://example.org/article');
});

test('cited evidence stays separate from uncited retrieved passages and search snippets',()=>{
  const items=[{id:'data',kind:'data'},{id:'doc',kind:'document',verification:'citation_verified'},
    {id:'other',kind:'document',verification:'retrieved'},{id:'web',kind:'web',cited:true}];
  const grouped=groupEvidence(items);
  assert.deepEqual(grouped.primary.map(item=>item.id),['data','doc','web']);
  assert.deepEqual(grouped.retrieved.map(item=>item.id),['other']);
});

test('streaming answer view never exposes early evidence, including before the first draft',()=>{
  let progress=initialProgress();
  progress=applyChatEvent(progress,{type:'evidence',evidence:{id:'doc',title:'Early retrieved document',url:'https://example.org',quote:'Retrieved text'}});
  assert.deepEqual(pendingAnswer(progress),{content:'',visualizations:[]});
  progress=applyChatEvent(progress,{type:'draft',content:'Answer still being checked'});
  assert.equal(pendingAnswer(progress).content,'Answer still being checked');
  assert.equal('evidence' in pendingAnswer(progress),false);
  assert.equal(progress.evidence.length,1); // Retained for provenance, hidden from the live reply.
});

test('activity timing uses measured elapsed time and handles old saved replies safely',()=>{
  assert.equal(progressDuration(77000),'1m 17s');
  assert.equal(progressDuration(8200),'8s');
  assert.equal(progressDuration(-1),'0s');
  assert.equal(progressDuration(undefined),'0s');
});
