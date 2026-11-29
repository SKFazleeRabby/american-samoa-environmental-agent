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
    initialize.assert_called_once_with(model=expected, model_provider='openai', api_key='ollama',
                                       base_url='http://localhost:11434/v1')
    assert result is initialize.return_value


@pytest.mark.asyncio
async def test_ollama_async_transport_is_closed(monkeypatch):
    class Transport:
        is_closed = False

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
