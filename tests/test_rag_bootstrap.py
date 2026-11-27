"""Startup failure propagation and disabled behavior for the Compose RAG job."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import SecretStr


spec = importlib.util.spec_from_file_location('bootstrap_rag', Path(__file__).resolve().parents[1] / 'scripts/bootstrap_rag.py')
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


def test_disabled_bootstrap_does_not_contact_services(monkeypatch):
    monkeypatch.setattr(bootstrap.settings, 'rag_enabled', False)
    factory = Mock()
    monkeypatch.setattr(bootstrap, 'DocumentIngestionService', factory)
    assert bootstrap.main() == 0
    factory.assert_not_called()


@pytest.mark.parametrize('status,exit_code', [('unchanged', 0), ('indexed', 0), ('failed', 1)])
def test_bootstrap_persists_report_and_propagates_failure(tmp_path, monkeypatch, status, exit_code):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bootstrap.settings, 'rag_enabled', True)
    monkeypatch.setattr(bootstrap.settings, 'rag_embedding_api_key', SecretStr('local-placeholder'))
    report = [{'reference': 9, 'status': status}]
    service = Mock()
    service.ingest.return_value = report
    monkeypatch.setattr(bootstrap, 'DocumentIngestionService', Mock(return_value=service))
    assert bootstrap.main() == exit_code
    assert json.loads(Path('.rag/ingestion-report.json').read_text()) == report
