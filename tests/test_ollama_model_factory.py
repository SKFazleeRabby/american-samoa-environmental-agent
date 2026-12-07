from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_drought_agent.app.config import model_factory


@pytest.mark.parametrize('effort,expected', [('low', 'local-low'), ('medium', 'local-medium'),
                                           ('high', 'local-high'), ('unknown', 'local-medium')])
def test_ollama_preserves_effort_models_and_uses_local_endpoint(monkeypatch, effort, expected):
    monkeypatch.setattr(model_factory, 'settings', SimpleNamespace(
        model_provider='ollama', medium_model='local-medium', ollama_base_url='http://localhost:11434/v1'))
    monkeypatch.setattr(model_factory.ModelFactory, '_models',
                        {'low': 'local-low', 'medium': 'local-medium', 'high': 'local-high'})
    initialize = Mock()
    monkeypatch.setattr(model_factory, 'init_chat_model', initialize)
    result = model_factory.ModelFactory.get(effort)
    options = initialize.call_args.kwargs
    assert options['model'] == expected
    assert options['model_provider'] == 'openai'
    assert options['api_key'] == 'ollama'
    assert options['base_url'] == 'http://localhost:11434/v1'
    assert options['max_retries'] == 3
    assert options['max_tokens'] == 4096
    assert options['http_client'].event_hooks['request']
    assert options['http_async_client'].event_hooks['request']
    assert result is initialize.return_value


@pytest.mark.asyncio
async def test_ollama_async_transport_is_closed(monkeypatch):
    class Transport:
        is_closed = False

        def __init__(self, **kwargs):
            pass

        async def aclose(self):
            self.is_closed = True

    monkeypatch.setattr(model_factory, 'DefaultAsyncHttpxClient', Transport)
    monkeypatch.setattr(model_factory, 'settings', SimpleNamespace(
        model_provider='ollama', medium_model='gpt-oss:20b', ollama_base_url='http://localhost:11434/v1'))
    monkeypatch.setattr(model_factory, 'init_chat_model', Mock())
    async with model_factory.ModelFactory.async_session():
        model_factory.ModelFactory.get('medium')
        client = model_factory.init_chat_model.call_args.kwargs['http_async_client']
        assert not client.is_closed
    assert client.is_closed


@pytest.mark.parametrize('provider', ['ollama', 'jetstream', 'openai'])
def test_optional_planner_limits_reach_model_transport(monkeypatch, provider):
    secret = Mock()
    secret.get_secret_value.return_value = 'test-only'
    monkeypatch.setattr(model_factory, 'settings', SimpleNamespace(
        model_provider=provider, medium_model='test-model', ollama_base_url='http://localhost:11434/v1',
        jetstream_base_url='https://example.test', jetstream_api=secret))
    initialize = Mock()
    monkeypatch.setattr(model_factory, 'init_chat_model', initialize)
    model_factory.ModelFactory.get('medium', timeout=20, max_retries=0)
    assert initialize.call_args.kwargs['timeout'] == 20
    assert initialize.call_args.kwargs['max_retries'] == 0


@pytest.mark.parametrize('effort,provider,model', [
    ('low', 'ollama', 'gpt-oss:20b'), ('medium', 'jetstream', 'gpt-oss-120b'),
    ('high', 'jetstream', 'gpt-oss-120b'), ('unknown', 'jetstream', 'gpt-oss-120b'),
])
def test_mixed_providers_per_effort(monkeypatch, effort, provider, model):
    secret = Mock()
    secret.get_secret_value.return_value = 'fixture-key'
    monkeypatch.setattr(model_factory, 'settings', SimpleNamespace(
        model_provider='openai', low_model_provider='ollama', medium_model_provider='jetstream2',
        high_model_provider='jetstream', medium_model='gpt-oss-120b',
        ollama_base_url='http://localhost:11434/v1', jetstream_base_url='https://example.test',
        jetstream_api=secret))
    monkeypatch.setattr(model_factory.ModelFactory, '_models', {
        'low': 'gpt-oss:20b', 'medium': 'gpt-oss-120b', 'high': 'gpt-oss-120b'})
    initialize = Mock()
    monkeypatch.setattr(model_factory, 'init_chat_model', initialize)
    model_factory.ModelFactory.get(effort)
    options = initialize.call_args.kwargs
    assert options['model'] == model
    assert options['base_url'] == ('http://localhost:11434/v1' if provider == 'ollama' else 'https://example.test')
    assert options['api_key'] == ('ollama' if provider == 'ollama' else 'fixture-key')
