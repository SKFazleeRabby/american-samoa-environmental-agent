"""Validate deployment wiring without requiring a running Docker engine."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('pgadmin_entrypoint', ROOT / 'docker/pgadmin_entrypoint.py')
pgadmin_entrypoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pgadmin_entrypoint)


def test_pgadmin_registration_round_trips_names_without_passwords():
    values = {'DB_NAME': 'rain"fall', 'DB_USER': 'reader\\admin', 'DB_PASSWORD': 'private-password'}
    serialized = json.dumps(pgadmin_entrypoint.server_definitions(values))
    server = json.loads(serialized)['Servers']['1']
    assert server['MaintenanceDB'] == values['DB_NAME']
    assert server['Username'] == values['DB_USER']
    assert server['Host'] == 'db' and server['Port'] == 5432
    assert 'private-password' not in serialized


def test_pgadmin_bootstrap_hands_control_to_upstream_entrypoint(tmp_path, monkeypatch):
    destination = tmp_path / 'servers.json'
    monkeypatch.setenv('PGADMIN_SERVER_JSON_FILE', str(destination))
    monkeypatch.setenv('DB_NAME', 'historical')
    monkeypatch.setattr(sys, 'argv', ['pgadmin_entrypoint.py'])
    executions = []
    monkeypatch.setattr(pgadmin_entrypoint.os, 'execv', lambda *args: executions.append(args))
    pgadmin_entrypoint.main()
    assert json.loads(destination.read_text())['Servers']['1']['MaintenanceDB'] == 'historical'
    assert executions == [('/entrypoint.sh', ['/entrypoint.sh'])]


def test_compose_resolves_independent_admin_and_ordered_import_jobs(tmp_path):
    executable = shutil.which('docker')
    if executable is None:
        pytest.skip('Docker CLI is required to validate Compose configuration (no daemon needed)')
    env_file = tmp_path / 'compose.env'
    env_file.write_text('db_name=historical\ndb_user=loader\ndb_password=test-database-password\n'
                        'PGADMIN_DEFAULT_PASSWORD=test-admin-password\nHCDP_API=test-api-token\n')
    environ = os.environ.copy()
    for key in ('db_name', 'db_user', 'db_password', 'PGADMIN_DEFAULT_PASSWORD', 'HCDP_API'):
        environ.pop(key, None)
    result = subprocess.run([executable, 'compose', '--env-file', str(env_file),
                             '-f', str(ROOT / 'compose.yaml'), 'config', '--format', 'json'],
                            capture_output=True, text=True, env=environ, cwd=ROOT, timeout=30)
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    services = config['services']
    assert set(services) == {'db', 'ingest', 'gap-fill', 'pgadmin', 'rag-init', 'mcp', 'api', 'frontend'}
    assert 'build' not in services['db'] and 'build' not in services['pgadmin']
    assert services['pgadmin']['image'] == 'dpage/pgadmin4:9.19.0'
    assert set(services['pgadmin']['depends_on']) == {'db'}
    assert services['gap-fill']['depends_on']['ingest']['condition'] == 'service_completed_successfully'
    assert services['ingest']['command'][-1] == '--skip-gap-download'
    rag = services['rag-init']
    assert rag['depends_on']['ingest']['condition'] == 'service_completed_successfully'
    assert rag['environment']['DB_HOST'] == 'db'
    assert rag['environment']['DB_PORT'] == '5432'
    assert rag['environment']['DATABASE_URL'] == ''
    assert rag['environment']['RAG_CORPUS_ROOT'] == '/app/knowledge_base/referenced_papers'
    assert any(v['target'] == '/app/knowledge_base/referenced_papers' and v['read_only'] for v in rag['volumes'])
    assert services['mcp']['depends_on']['rag-init']['condition'] == 'service_completed_successfully'
    assert services['mcp']['ports'][0]['host_ip'] == '127.0.0.1'
    assert services['mcp']['ports'][0]['target'] == 8001
    assert services['mcp']['healthcheck']['test'][-1] == 'ai_drought_agent.mcp_server.health'
    assert services['api']['depends_on']['mcp']['condition'] == 'service_healthy'
    assert services['api']['environment']['MCP_SERVER_URL'] == 'http://mcp:8001/mcp'
    assert services['api']['environment']['DB_HOST'] == 'db'
    assert services['api']['command'][-2:] == ['--workers', '1']
    frontend = services['frontend']
    assert frontend['depends_on']['api']['condition'] == 'service_healthy'
    assert frontend['build']['dockerfile'] == 'docker/frontend.Dockerfile'
    assert frontend['ports'][0]['target'] == 80
    assert frontend['healthcheck']
    assert 'environment' not in frontend  # No database/provider credentials in the UI container.
    assert 'HCDP_API' not in services['ingest']['environment']
    assert services['gap-fill']['environment']['HCDP_API'] == 'test-api-token'
    assert services['pgadmin']['environment']['DB_NAME'] == 'historical'
    assert services['pgadmin']['environment']['DB_USER'] == 'loader'
    assert 'DB_PASSWORD' not in services['pgadmin']['environment']
    for name in ('db', 'pgadmin'):
        assert services[name]['ports'][0]['host_ip'] == '127.0.0.1'
        assert services[name]['healthcheck']
    assert config['volumes']['postgres_data']['name'] == 'drought-database_postgres_data'
    assert config['volumes']['pgadmin_data']['name'] == 'drought-database_pgadmin_data'
