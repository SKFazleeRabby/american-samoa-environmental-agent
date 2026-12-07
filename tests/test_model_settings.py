from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from ai_drought_agent.app.config.settings import Settings


def config(**overrides):
    return Settings(_env_file=None, jetstream_api='fixture-only', openai_api='', claude_api='', gemini_api='',
                    db_password='fixture-only',
                    low_model='local-fixture', medium_model='cloud-fixture', high_model='cloud-fixture',
                    **overrides)


def test_per_tier_configuration_does_not_require_global_provider(monkeypatch):
    from ai_drought_agent.app.config import model_factory
    monkeypatch.delenv('MODEL_PROVIDER', raising=False)
    settings = config(low_model_provider='ollama', medium_model_provider='jetstream',
                      high_model_provider='jetstream')
    assert settings.model_provider == 'jetstream'
    monkeypatch.setattr(model_factory, 'settings', settings)
    monkeypatch.setattr(model_factory.ModelFactory, '_models', {
        'low': settings.low_model, 'medium': settings.medium_model, 'high': settings.high_model})
    initialize = Mock()
    monkeypatch.setattr(model_factory, 'init_chat_model', initialize)
    model_factory.ModelFactory.get('low')
    assert initialize.call_args.kwargs['api_key'] == 'ollama'
    assert initialize.call_args.kwargs['model'] == 'local-fixture'
    model_factory.ModelFactory.get('medium')
    assert initialize.call_args.kwargs['base_url'] == settings.jetstream_base_url
    assert initialize.call_args.kwargs['model'] == 'cloud-fixture'


@pytest.mark.parametrize('value', ['', '   ', None])
def test_blank_global_provider_uses_default(value):
    assert config(model_provider=value).model_provider == 'jetstream'


def test_explicit_legacy_provider_is_preserved():
    assert config(model_provider='ollama').model_provider == 'ollama'


def test_validation_errors_do_not_print_configuration_inputs():
    with pytest.raises(ValidationError) as exc:
        config(jetstream_rpm=-1)
    assert 'input_value' not in str(exc.value)
    assert 'fixture-only' not in str(exc.value)
