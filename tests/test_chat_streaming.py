import json
from threading import Event
from uuid import UUID, uuid4

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langgraph.graph import START, END, StateGraph
from langgraph.config import get_stream_writer

from test_chat_api import chat_api
from ai_drought_agent.app.graph.state import AppState
from ai_drought_agent.app.services.chat_service import ChatService, ChatError
from ai_drought_agent.app.services.chat_streaming import AnswerPreview, public_activity
from ai_drought_agent.app.services.chat_evidence import EvidenceCollector, capture_tool_evidence


def frames(response):
    return [json.loads(frame[6:]) for frame in response.text.split('\n\n') if frame.startswith('data: ')]


def test_stream_endpoint_final_response_and_followup_history_match_legacy(chat_api):
    client, _, calls, _, _ = chat_api
    response = client.post('/api/v1/chat/stream', json={'message':'chart'})
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/event-stream')
    assert response.headers['x-accel-buffering'] == 'no'
    events = frames(response)
    assert events[0]['type'] == 'started'
    final = events[-1]
    assert final['type'] == 'complete' and final['route'] == 'research'
    assert final['answer']['visualizations'][0]['figure']['data'][0]['y'] == [2]
    follow = client.post('/api/v1/chat', json={'message':'follow', 'conversation_id':final['conversation_id']})
    assert follow.status_code == 200
    assert [m.text for m in calls[-1]] == ['chart','Answer to: chart','follow']


def test_stream_preflight_errors_are_http_errors_and_runtime_errors_are_safe_events(chat_api):
    client, service, _, _, _ = chat_api
    assert client.post('/api/v1/chat/stream',json={'message':'hello','conversation_id':str(uuid4())}).status_code == 404
    original_count = len(service._sessions)
    for message, status in [('fail',503),('rate-limit',429)]:
        response = client.post('/api/v1/chat/stream',json={'message':message})
        events = frames(response)
        assert events[-1]['type'] == 'error' and events[-1]['status'] == status
        assert 'private' not in response.text
        assert len(service._sessions) == original_count


def test_cancellation_does_not_commit_drafts_or_unlock_an_inflight_turn(chat_api):
    _, service, _, started, release = chat_api
    first = service.send('hello')
    identifier = first['conversation_id']
    stream = service.stream('block', identifier)
    assert next(stream)['type'] == 'started'
    assert started.wait(5)
    stream.close()
    with pytest.raises(ChatError) as error:
        service.send('overlap', identifier)
    assert error.value.status_code == 409
    release.set()
    session = service._sessions[identifier]
    assert session.lock.acquire(timeout=10)
    session.lock.release()
    assert session.turns == 1 and [m.text for m in session.messages] == ['hello','Answer to: hello']


def test_public_activity_and_real_tool_evidence_arrive_before_completion():
    blocked, release = Event(), Event()
    def node(state):
        get_stream_writer()({'activity':'analyze', 'private':'hidden'})
        capture_tool_evidence('compare_station_rainfall', {'station_codes':['A','B'], 'api_key':'hidden'},
            {'rows':[{'station_code':'A','rainfall_mm':0}], 'password':'hidden'}, 'data1')
        blocked.set()
        assert release.wait(10)
        return {'chat_answer':{'content':'Complete result','visualizations':[]}, 'messages':[AIMessage(content='Complete result')]}
    builder = StateGraph(AppState)
    builder.add_node('answer',node); builder.add_edge(START,'answer'); builder.add_edge('answer',END)
    service = ChatService(workflow_factory=builder.compile)
    stream = service.stream('Compare')
    try:
        assert next(stream)['type'] == 'started'
        progress, evidence = next(stream), next(stream)
        assert progress['type'] == 'progress' and evidence['type'] == 'evidence'
        assert blocked.wait(5)
        assert 'hidden' not in json.dumps([progress,evidence])
    finally:
        release.set()
    final = list(stream)[-1]
    assert final['type'] == 'complete'
    assert final['answer']['evidence'][0]['preview']['rows'][0]['rainfall_mm'] == 0


def test_answer_preview_only_exposes_registered_output_fields_not_reasoning_or_other_arguments():
    preview = AnswerPreview()
    metadata = {'langgraph_node':'model'}
    hidden = AIMessageChunk(id='hidden', content='Private chain of thought',
        tool_call_chunks=[{'index':0,'id':'a','name':'station_resolver','args':'{"station_code":"secret"}'}])
    assert preview.feed(hidden,metadata) is None
    first = AIMessageChunk(id='report',content='',tool_call_chunks=[
        {'index':0,'id':'b','name':'AnalysisDraft','args':'{"summary":"Rainfall was'}])
    assert preview.feed(first,metadata)['content'] == 'Rainfall was'
    second = AIMessageChunk(id='report',content='ignored',tool_call_chunks=[
        {'index':0,'id':None,'name':None,'args':' higher","private":"hidden","detail_analysis":"Coverage supports'}])
    result = preview.feed(second,metadata)
    assert 'Rainfall was higher' in result['content'] and 'Coverage supports' in result['content']
    assert 'hidden' not in result['content'] and result['provisional']
    reasoning_block = AIMessageChunk(content=[{'type':'reasoning','reasoning':'hidden'}])
    assert preview.feed(reasoning_block,{'langgraph_node':'conversation'}) is None
    inline = AnswerPreview()
    assert inline.feed(AIMessageChunk(content='<thi'), {'langgraph_node':'conversation'}) is None
    assert inline.feed(AIMessageChunk(content='nk>private reasoning'), {'langgraph_node':'conversation'}) is None
    assert inline.feed(AIMessageChunk(content='</think>Hello.'), {'langgraph_node':'conversation'})['content'] == 'Hello.'


def test_activity_payloads_never_forward_arguments_or_unknown_internal_stages():
    assert public_activity({'activity':'secret','private':'token'}) is None
    result = public_activity({'activity':'tool','tool':'compare_station_rainfall','args':{'password':'hidden'}})
    assert result['label'] == 'Comparing rainfall totals and coverage' and 'hidden' not in json.dumps(result)


def test_evidence_previews_are_bounded_and_do_not_capture_failed_tools():
    collector = EvidenceCollector()
    collector.capture('read_file',{}, {'secret':'hidden'})
    collector.capture('get_observations',{},ToolMessage(content='private error',tool_call_id='1',status='error'))
    collector.capture('get_observations',{}, {'error':'private provider body'})
    assert collector.items == {}
    collector.capture('get_observations',{}, [{'value':0}]*100)
    item = next(iter(collector.items.values()))
    assert len(item.preview) == 50 and item.truncated


def test_document_pages_and_quotes_come_from_verified_metadata_not_generated_links():
    from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
    collector = EvidenceCollector()
    answer = collector.attach(ChatAnswer(content='Finding'), {'research_answer':{'verified_document_citations':[
        dict(chunk_id='chunk1',document_id='ref-01',document_version='v1',title='Reference paper',
             source_url='https://example.org/paper.pdf',pdf_page=7,quote='Exact retrieved quotation.',finding='Supported finding',version_note=''),
    ]}})
    citation = answer.evidence[0]
    assert citation.pdf_page == 7 and citation.verification == 'citation_verified'
    assert citation.quote == 'Exact retrieved quotation.'
    collector.capture('web_search_tool',{}, [{'title':'Bad','url':'javascript:alert(1)'},
                                           {'title':'Search result','url':'https://example.org','snippet':'Public excerpt'}])
    assert len(collector.items) == 2
    assert next(item for item in collector.items.values() if item.kind=='web').pdf_page is None
