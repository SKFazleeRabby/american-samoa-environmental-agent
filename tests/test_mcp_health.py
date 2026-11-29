from types import SimpleNamespace
import pytest

from ai_drought_agent.mcp_server.health import REQUIRED_TOOLS, registry_status


def tool(name, description='metadata'):
    class FakeTool(SimpleNamespace):
        def model_dump(self, **kwargs):
            return {'name': self.name, 'description': description, 'inputSchema': {'type': 'object'}}
    return FakeTool(name=name)


def test_open_but_stale_server_fails_readiness():
    with pytest.raises(RuntimeError, match='search_documents'):
        registry_status([tool('list_stations'), tool('list_variables')])


def test_registry_fingerprint_is_order_independent_and_detects_contract_changes():
    current = [tool(name) for name in REQUIRED_TOOLS]
    status = registry_status(current)
    assert status['tool_count'] == len(REQUIRED_TOOLS)
    assert registry_status(list(reversed(current))) == status
    changed = [tool(item.name, 'changed') for item in current]
    assert registry_status(changed)['schema_sha256'] != status['schema_sha256']
