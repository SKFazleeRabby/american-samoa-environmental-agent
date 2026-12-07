"""Read-only LangSmith authorization check; never prints keys or sends traces."""
from langsmith import Client, agent_address

from ai_drought_agent.app.config.settings import settings


def main():
    key = settings.langsmith_api_key.get_secret_value()
    if not key:
        print('Missing LANGSMITH_API_KEY. Add it to local .env.')
        return 2
    print('Endpoint:', settings.langsmith_endpoint)
    if settings.langsmith_agent_id:
        print('Agent destination:', settings.langsmith_agent_id, settings.langsmith_agent_environment)
    else:
        print('Project:', settings.langsmith_project)
    print('Workspace ID configured:', bool(settings.langsmith_workspace_id))
    client = Client(api_url=settings.langsmith_endpoint, api_key=key,
                    workspace_id=settings.langsmith_workspace_id or None,
                    auto_batch_tracing=False, timeout_ms=5000)
    try:
        if settings.langsmith_agent_id:
            address = agent_address(settings.langsmith_agent_id, settings.langsmith_agent_environment)
            response = client.request_with_retries('GET', '/api/v1/sessions/resolutions', params=address)
            resolved = response.json()
            if not resolved.get('session_id'):
                print('Agent resolution returned no session ID; destination was not verified.')
                return 1
            print('Agent environment resolved successfully; read authorization succeeded.')
        else:
            found = list(client.list_projects(name=settings.langsmith_project, limit=1))
            print('Project read access succeeded. Configured project found:', bool(found))
            if not found:
                return 1
        print('This read-only check does not verify trace-write permissions.')
        return 0
    except Exception as exc:
        if '403' in str(exc) or '401' in str(exc):
            print('LangSmith rejected read authorization (401/403). Check endpoint region and '
                  'key permissions. Workspace ID is required only for keys needing explicit scope.')
        elif '404' in str(exc):
            print('Destination not found or not readable with this key. Verify the registered '
                  'agent ID/environment and its workspace; use the ID, not the display name.')
        else:
            print('LangSmith check failed:', type(exc).__name__)
        return 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
