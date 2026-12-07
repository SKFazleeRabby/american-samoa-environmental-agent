from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import SecretStr

from scripts import check_langsmith


@pytest.fixture
def check(monkeypatch):
    config = SimpleNamespace(langsmith_api_key=SecretStr('fixture-secret'),
                             langsmith_endpoint='https://trace.example.test',
                             langsmith_project='unused-project', langsmith_agent_id='as-drought-agent',
                             langsmith_agent_environment='local', langsmith_workspace_id='')
    client = Mock()
    client.request_with_retries.return_value.json.return_value = {'session_id': 'fixture-session'}
    monkeypatch.setattr(check_langsmith, 'settings', config)
    monkeypatch.setattr(check_langsmith, 'Client', Mock(return_value=client))
    return config, client


def test_checks_selected_agent_instead_of_legacy_project(check, capsys):
    _, client = check
    assert check_langsmith.main() == 0
    client.request_with_retries.assert_called_once_with('GET', '/api/v1/sessions/resolutions', params={
        'kind': 'AGENT', 'id': 'as-drought-agent', 'environment': 'LOCAL'})
    client.list_projects.assert_not_called()
    assert 'fixture-secret' not in capsys.readouterr().out


def test_project_mode_still_checks_project(check):
    config, client = check
    config.langsmith_agent_id = ''
    client.list_projects.return_value = [object()]
    assert check_langsmith.main() == 0
    client.request_with_retries.assert_not_called()


@pytest.mark.parametrize('status,expected', [(403, 'rejected read authorization'), (404, 'not found or not readable')])
def test_errors_do_not_claim_missing_workspace_is_the_cause(check, capsys, status, expected):
    _, client = check
    client.request_with_retries.side_effect = RuntimeError(f'{status} Client Error: fixture-secret')
    assert check_langsmith.main() == 1
    out = capsys.readouterr().out
    assert expected in out
    assert 'fixture-secret' not in out
    client.close.assert_called_once()
