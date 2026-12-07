from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langsmith.run_helpers import get_tracing_context
from pydantic import SecretStr

from ai_drought_agent.app.config import tracing


@pytest.fixture
def trace_settings(monkeypatch):
    config = SimpleNamespace(langsmith_tracing=False, langsmith_api_key=SecretStr('fixture-secret'),
                             langsmith_endpoint='https://trace.example.test',
                             langsmith_workspace_id='workspace-fixture', langsmith_project='drought-test',
                             langsmith_hide_inputs=False, langsmith_hide_outputs=True,
                             langsmith_tracing_sampling_rate=0.5)
    monkeypatch.setattr(tracing, 'settings', config)
    tracing._client.cache_clear()
    tracing._blocked_destinations.clear()
    yield config
    tracing._client.cache_clear()
    tracing._blocked_destinations.clear()


def test_disabled_tracing_does_not_create_client(trace_settings, monkeypatch):
    factory = Mock()
    monkeypatch.setattr(tracing, 'Client', factory)
    with tracing.workflow_tracing('cli', 'session-fixture'):
        assert get_tracing_context()['enabled'] is False
    factory.assert_not_called()


def test_enabled_context_groups_turns_and_flushes_cli(trace_settings, monkeypatch):
    trace_settings.langsmith_tracing = True
    client = Mock()
    factory = Mock(return_value=client)
    monkeypatch.setattr(tracing, 'Client', factory)
    for _ in range(2):
        with tracing.workflow_tracing('cli', 'session-fixture'):
            context = get_tracing_context()
            assert context['enabled'] is True
            assert context['client'] is client
            assert context['project_name'] == 'drought-test'
            assert context['metadata'] == {'surface': 'cli', 'session_id': 'session-fixture',
                                            'thread_id': 'session-fixture'}
            assert context['tags'] == ['ai-drought-agent', 'cli']
    from unittest.mock import ANY
    factory.assert_called_once_with(api_url='https://trace.example.test', api_key='fixture-secret',
                                    workspace_id='workspace-fixture', hide_inputs=False, hide_outputs=True,
                                    tracing_sampling_rate=0.5, timeout_ms=5000, tracing_error_callback=ANY)
    assert client.flush.call_count == 2
    assert get_tracing_context()['metadata'] != {'surface': 'cli', 'session_id': 'session-fixture'}


def test_enabled_without_key_fails_with_clear_message(trace_settings, monkeypatch):
    trace_settings.langsmith_tracing = True
    trace_settings.langsmith_api_key = SecretStr('')
    factory = Mock()
    monkeypatch.setattr(tracing, 'Client', factory)
    with pytest.raises(ValueError, match='LANGSMITH_API_KEY is required'):
        with tracing.workflow_tracing('cli'):
            pass
    factory.assert_not_called()


def test_flush_failure_preserves_workflow_error(trace_settings, monkeypatch):
    trace_settings.langsmith_tracing = True
    client = Mock()
    client.flush.side_effect = RuntimeError('upload failure')
    monkeypatch.setattr(tracing, 'Client', Mock(return_value=client))
    with pytest.raises(ValueError, match='workflow failed'):
        with tracing.workflow_tracing('cli'):
            raise ValueError('workflow failed')


def test_streamed_workflow_runs_inside_trace_context(trace_settings, monkeypatch):
    from ai_drought_agent.app.graph.activity import stream_graph_activity
    trace_settings.langsmith_tracing = True
    monkeypatch.setattr(tracing, 'Client', Mock(return_value=Mock()))

    class Graph:
        def stream(self, *args, **kwargs):
            assert get_tracing_context()['metadata']['session_id'] == 'cli-fixture'
            yield (), 'custom', {'activity': 'understand'}

    events = list(stream_graph_activity(Graph(), {}, {'configurable': {'thread_id': 'cli-fixture'}}))
    assert events[0]['activity'] == 'understand'


def test_api_workflow_runs_inside_trace_context(trace_settings, monkeypatch):
    from ai_drought_agent.app.services.chat_service import ChatService
    trace_settings.langsmith_tracing = True
    monkeypatch.setattr(tracing, 'Client', Mock(return_value=Mock()))
    seen = []

    class Graph:
        def invoke(self, *args, **kwargs):
            seen.append(get_tracing_context()['metadata'])
            return {'chat_answer': {'content': 'Fixture answer.', 'visualizations': []}}

    result = ChatService(workflow_factory=Graph).send('Show Aasu rainfall')
    assert seen == [{'surface': 'api', 'session_id': str(result['conversation_id']),
                     'thread_id': str(result['conversation_id'])}]


@pytest.mark.parametrize('fail', [False, True])
def test_native_traces_include_nested_model_tool_and_errors(trace_settings, monkeypatch, fail):
    from langsmith import Client
    from langsmith.run_trees import RunTree
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.tools import tool
    from langgraph.graph import END, START, MessagesState, StateGraph

    trace_settings.langsmith_tracing = True
    client = Client(api_key='fixture-only', api_url='https://trace.example.test', info={},
                    auto_batch_tracing=False)
    monkeypatch.setattr(tracing, 'Client', Mock(return_value=client))
    starts, finishes = [], []
    monkeypatch.setattr(RunTree, 'post', lambda run, **kwargs: starts.append({
        'id': run.id, 'parent': run.parent_run_id, 'type': run.run_type, 'inputs': run.inputs,
        'metadata': dict(run.metadata)}))
    monkeypatch.setattr(RunTree, 'patch', lambda run, **kwargs: finishes.append({
        'outputs': run.outputs, 'error': run.error, 'type': run.run_type}))

    @tool
    def lookup(station_code: str) -> dict:
        """Retrieve fixture observations."""
        return {'station_code': station_code, 'row_count': 31}

    model = FakeMessagesListChatModel(responses=[AIMessage(content='31 observations available.')])

    def observations(state):
        lookup.invoke({'station_code': 'Aasu Uh'})
        result = model.invoke(state['messages'])
        if fail:
            raise RuntimeError('fixture workflow error')
        return {'messages': [result]}

    builder = StateGraph(MessagesState)
    builder.add_node('observations', observations)
    builder.add_edge(START, 'observations')
    builder.add_edge('observations', END)
    workflow = builder.compile()
    with tracing.workflow_tracing('cli', 'nested-fixture'):
        if fail:
            with pytest.raises(RuntimeError, match='fixture workflow error'):
                workflow.invoke({'messages': [('user', 'Show Aasu rainfall')]})
        else:
            workflow.invoke({'messages': [('user', 'Show Aasu rainfall')]})
    assert {'chain', 'tool', 'llm'} <= {run['type'] for run in starts}
    assert all(run['metadata'].get('thread_id') == 'nested-fixture' for run in starts)
    assert any(run['type'] == 'tool' and run['parent'] is not None and
               run['inputs'] == {'station_code': 'Aasu Uh'} for run in starts)
    assert any(run['type'] == 'tool' and run['outputs']['output']['row_count'] == 31 for run in finishes)
    if fail:
        assert any(run['error'] and 'fixture workflow error' in run['error'] for run in finishes)
    client.close()


def test_auth_failure_disables_future_turns_without_interrupting_chat(trace_settings, monkeypatch, caplog):
    from langsmith.utils import LangSmithError
    trace_settings.langsmith_tracing = True
    factory = Mock(return_value=Mock())
    monkeypatch.setattr(tracing, 'Client', factory)
    with tracing.workflow_tracing('cli'):
        callback = factory.call_args.kwargs['tracing_error_callback']
        callback(LangSmithError('HTTPError: 403 Client Error: Forbidden'))
        assert get_tracing_context()['enabled'] is True  # In-flight work is not restarted.
    with tracing.workflow_tracing('cli'):
        assert get_tracing_context()['enabled'] is False
    assert factory.call_count == 1
    assert 'suspended' in caplog.text
    assert 'fixture-secret' not in caplog.text


def test_transient_trace_failure_does_not_permanently_disable_tracing(trace_settings, monkeypatch):
    trace_settings.langsmith_tracing = True
    factory = Mock(return_value=Mock())
    monkeypatch.setattr(tracing, 'Client', factory)
    with tracing.workflow_tracing('cli'):
        factory.call_args.kwargs['tracing_error_callback'](RuntimeError('temporary connection failure'))
    with tracing.workflow_tracing('cli'):
        assert get_tracing_context()['enabled'] is True


def test_agent_quickstart_without_workspace_id(trace_settings, monkeypatch):
    trace_settings.langsmith_tracing = True
    trace_settings.langsmith_workspace_id = ''
    trace_settings.langsmith_agent_id = 'as-drought-agent'
    trace_settings.langsmith_agent_environment = 'local'
    factory = Mock(return_value=Mock())
    monkeypatch.setattr(tracing, 'Client', factory)
    with tracing.workflow_tracing('cli'):
        context = get_tracing_context()
        assert context['address'] == {'kind': 'AGENT', 'id': 'as-drought-agent', 'environment': 'LOCAL'}
        assert context['project_name'] is None
    assert factory.call_args.kwargs['workspace_id'] is None
