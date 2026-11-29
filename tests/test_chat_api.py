"""Exercise HTTP chat, history isolation and failure behavior without live providers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
import pytest

from api.main import create_app
from ai_drought_agent.app.graph.state import AppState
from ai_drought_agent.app.services.chat_service import ChatService, chat_workflow


@pytest.fixture
def chat_api():
    calls = []
    started, release = Event(), Event()

    def answer(state):
        messages = state['messages']
        calls.append(messages)
        text = messages[-1].text
        if text == 'fail':
            raise ValueError('private-provider-key postgres://private-password')
        if text == 'rate-limit':
            import httpx
            from openai import RateLimitError
            raise RateLimitError('private-provider-response', response=httpx.Response(429,
                headers={'Retry-After': '7'}, request=httpx.Request('POST', 'https://private.example/')),
                body={'secret': 'private-provider-key'})
        if text == 'block':
            started.set()
            assert release.wait(10)
        result = {'content': f'Answer to: {text}', 'visualizations': []}
        if text == 'chart':
            result['visualizations'] = [{'title': 'Observed rainfall', 'figure': {'data': [{'x': [1], 'y': [2]}], 'layout': {}}}]
        return {'chat_answer': result, 'route': {'route': 'research'},
                'messages': [AIMessage(content=result['content'])]}

    builder = StateGraph(AppState)
    builder.add_node('reply', answer)
    builder.add_edge(START, 'reply')
    builder.add_edge('reply', END)
    service = ChatService(workflow_factory=lambda: builder.compile())
    app = create_app()
    app.state.chat_service = service
    with TestClient(app) as client:
        yield client, service, calls, started, release
    release.set()


def test_new_conversation_followups_and_isolation(chat_api):
    client, _, calls, _, _ = chat_api
    first = client.post('/api/v1/chat', json={'message': '  rainfall at NSTU  '})
    assert first.status_code == 200
    result = first.json()
    UUID(result['conversation_id'])
    assert result['answer'] == {'content': 'Answer to: rainfall at NSTU', 'visualizations': []}
    assert result['route'] == 'research'
    follow = client.post('/api/v1/chat', json={'message': 'same station yesterday', 'conversation_id': result['conversation_id']})
    assert follow.status_code == 200
    assert [m.text for m in calls[-1]] == ['rainfall at NSTU', 'Answer to: rainfall at NSTU', 'same station yesterday']
    other = client.post('/api/v1/chat', json={'message': 'new conversation'})
    assert other.json()['conversation_id'] != result['conversation_id']
    assert len(calls[-1]) == 1


def test_visualizations_preserve_plotly_spec(chat_api):
    response = chat_api[0].post('/api/v1/chat', json={'message': 'chart'})
    assert response.status_code == 200
    assert response.json()['answer']['visualizations'][0]['figure']['data'][0]['y'] == [2]


@pytest.mark.parametrize('body', [{}, {'message': ''}, {'message': '   '}, {'message': 'x' * 4001},
    {'message': 'hello', 'conversation_id': 'not-a-uuid'}, {'message': 'hello', 'role': 'system'},
    {'message': ['hello']}])
def test_request_bounds_and_no_client_supplied_roles(chat_api, body):
    client, _, calls, _, _ = chat_api
    assert client.post('/api/v1/chat', json=body).status_code == 422
    assert not calls


def test_unknown_session_and_delete(chat_api):
    client = chat_api[0]
    assert client.post('/api/v1/chat', json={'message': 'hello', 'conversation_id': str(uuid4())}).status_code == 404
    identifier = client.post('/api/v1/chat', json={'message': 'hello'}).json()['conversation_id']
    assert client.delete(f'/api/v1/chat/{identifier}').status_code == 204
    assert client.post('/api/v1/chat', json={'message': 'again', 'conversation_id': identifier}).status_code == 404


def test_failure_is_safe_and_does_not_commit_history(chat_api, caplog):
    client, service, calls, _, _ = chat_api
    identifier = client.post('/api/v1/chat', json={'message': 'hello'}).json()['conversation_id']
    response = client.post('/api/v1/chat', json={'message': 'fail', 'conversation_id': identifier})
    assert response.status_code == 503
    assert 'private' not in response.text + caplog.text
    assert client.post('/api/v1/chat', json={'message': 'retry', 'conversation_id': identifier}).status_code == 200
    assert [m.text for m in calls[-1]] == ['hello', 'Answer to: hello', 'retry']
    count = len(service._sessions)
    assert client.post('/api/v1/chat', json={'message': 'fail'}).status_code == 503
    assert len(service._sessions) == count


def test_model_rate_limit_is_specific_safe_and_preserves_successful_history(chat_api, caplog):
    client, service, calls, _, _ = chat_api
    identifier = client.post('/api/v1/chat', json={'message': 'hello'}).json()['conversation_id']
    response = client.post('/api/v1/chat', json={'message': 'rate-limit', 'conversation_id': identifier})
    assert response.status_code == 429
    assert response.headers['retry-after'] == '7'
    assert response.headers['cache-control'] == 'no-store'
    assert 'model service is busy' in response.json()['detail']
    assert 'private' not in response.text + caplog.text
    assert client.post('/api/v1/chat', json={'message': 'retry', 'conversation_id': identifier}).status_code == 200
    assert [m.text for m in calls[-1]] == ['hello', 'Answer to: hello', 'retry']
    count = len(service._sessions)
    assert client.post('/api/v1/chat', json={'message': 'rate-limit'}).status_code == 429
    assert len(service._sessions) == count


@pytest.mark.parametrize('raw,expected', [('0', '1'), ('999999', '300'), ('invalid', '10'), ('', '10')])
def test_retry_delay_is_bounded(raw, expected):
    import httpx
    from openai import RateLimitError
    from ai_drought_agent.app.services.chat_service import model_rate_limit
    exc = RateLimitError('not public', response=httpx.Response(429, headers={'Retry-After': raw},
        request=httpx.Request('POST', 'https://example.com/')), body=None)
    assert model_rate_limit(exc).headers['Retry-After'] == expected


def test_langchain_rate_limit_wrapper_is_recognized():
    import httpx
    from langchain_openai.chat_models.base import OpenAIRateLimitError
    from ai_drought_agent.app.services.chat_service import model_rate_limit
    exc = OpenAIRateLimitError('provider body must stay private', response=httpx.Response(429,
        request=httpx.Request('POST', 'https://example.com/')), body=None)
    assert model_rate_limit(exc).status_code == 429


def test_explorer_retry_exhaustion_raises_instead_of_returning_a_fake_answer(monkeypatch):
    import httpx
    from openai import RateLimitError
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain.agents.middleware import ModelRetryMiddleware
    from ai_drought_agent.app.agents import explore_agent
    from ai_drought_agent.app.config.model_factory import ModelFactory

    attempts = []
    class FailingModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self
        def _generate(self, *args, **kwargs):
            attempts.append(1)
            raise RateLimitError('private model error', response=httpx.Response(429,
                request=httpx.Request('POST', 'https://example.com/')), body=None)
    monkeypatch.setattr(ModelFactory, 'get', lambda effort: FailingModel(responses=[AIMessage(content='unused')]))
    monkeypatch.setattr(explore_agent, 'ModelRetryMiddleware', lambda **kwargs:
        ModelRetryMiddleware(**kwargs, initial_delay=0, jitter=False))
    with pytest.raises(RateLimitError):
        explore_agent.ExploreAgent().invoke('List stations')
    assert len(attempts) == 3


def test_overlapping_turns_rejected_without_blocking_other_sessions(chat_api):
    client, _, _, started, release = chat_api
    identifier = client.post('/api/v1/chat', json={'message': 'hello'}).json()['conversation_id']
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(client.post, '/api/v1/chat', json={'message': 'block', 'conversation_id': identifier})
        try:
            assert started.wait(5)
            assert client.post('/api/v1/chat', json={'message': 'overlap', 'conversation_id': identifier}).status_code == 409
            assert client.delete(f'/api/v1/chat/{identifier}').status_code == 409
            assert client.post('/api/v1/chat', json={'message': 'independent'}).status_code == 200
        finally:
            release.set()
        assert future.result(timeout=5).status_code == 200


def test_capacity_expiry_and_turn_limit(chat_api):
    client, service, _, _, _ = chat_api
    now = [0]
    service.clock = lambda: now[0]
    service.max_sessions = 1
    service.max_turns = 1
    identifier = client.post('/api/v1/chat', json={'message': 'hello'}).json()['conversation_id']
    assert client.post('/api/v1/chat', json={'message': 'new'}).status_code == 503
    assert client.post('/api/v1/chat', json={'message': 'follow', 'conversation_id': identifier}).status_code == 409
    now[0] = service.ttl_seconds + 1
    assert client.post('/api/v1/chat', json={'message': 'expired', 'conversation_id': identifier}).status_code == 404
    assert client.post('/api/v1/chat', json={'message': 'replacement'}).status_code == 200


def test_real_agent_graph_conversation_route_and_lazy_startup(monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.agents.routers.schemas import RouteDecision
    from unittest.mock import Mock

    route = RouteDecision(route='conversation', intent='CONVERSATIONAL', rationale='Greeting')
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: route))
    model = Mock()
    model.invoke.return_value = AIMessage(content='Hello from the existing agent.')
    monkeypatch.setattr(nodes.ModelFactory, 'get', Mock(return_value=model))
    app = create_app()
    assert app.state.chat_service._workflow is None
    with TestClient(app) as client:
        assert client.get('/health').status_code == 200
        assert app.state.chat_service._workflow is None
        result = client.post('/api/v1/chat', json={'message': 'Hello'})
    assert result.status_code == 200
    assert result.json()['answer']['content'] == 'Hello from the existing agent.'
    assert result.json()['route'] == 'conversation'
    assert isinstance(model.invoke.call_args.args[0][-1], HumanMessage)


def test_chat_cors_and_openapi(chat_api):
    client = chat_api[0]
    for method in ['POST', 'DELETE']:
        response = client.options('/api/v1/chat', headers={'Origin': 'http://localhost:5173',
            'Access-Control-Request-Method': method, 'Access-Control-Request-Headers': 'content-type'})
        assert response.status_code == 200
        assert response.headers['access-control-allow-origin'] == 'http://localhost:5173'
    schema = client.get('/openapi.json').json()
    assert schema['paths']['/api/v1/chat']['post']['responses']['200']
