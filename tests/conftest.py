"""Never upload test conversations using credentials from a developer's .env."""
import pytest


@pytest.fixture(autouse=True)
def disable_external_tracing(monkeypatch):
    from ai_drought_agent.app.config.settings import settings

    monkeypatch.setenv('LANGSMITH_TRACING', 'false')
    monkeypatch.setenv('LANGCHAIN_TRACING_V2', 'false')
    monkeypatch.setattr(settings, 'langsmith_tracing', False)
