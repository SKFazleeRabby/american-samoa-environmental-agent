"""Opt-in LangSmith tracing configured from the application's .env or shell."""
from contextlib import contextmanager
from functools import lru_cache
import logging
from threading import Lock

from langsmith.utils import LangSmithAuthError

from langsmith import Client, agent_address, tracing_context

from ai_drought_agent.app.config.settings import settings


_blocked_destinations = set()
_failure_lock = Lock()


def _trace_failed(destination, error):
    """Suspend future turns after rejected authorization; never raise in the agent."""
    response = getattr(error, 'response', None)
    status = getattr(response, 'status_code', None)
    # The SDK can wrap HTTP failures into a plain LangSmithError or a group.
    authorization_failed = (isinstance(error, LangSmithAuthError) or status in (401, 403)
                            or '401 Client Error' in str(error) or '403 Client Error' in str(error))
    if not authorization_failed:
        return
    with _failure_lock:
        if destination in _blocked_destinations:
            return
        _blocked_destinations.add(destination)
    logging.getLogger(__name__).warning(
        'LangSmith authorization failed (401/403). Tracing is suspended for subsequent turns '
        'in this process; chat remains available. Check endpoint region and API-key permissions. '
        'Set LANGSMITH_WORKSPACE_ID only if the key requires it, then restart.')


@lru_cache(maxsize=4)
def _client(endpoint, api_key, workspace_id, hide_inputs, hide_outputs, sampling_rate):
    destination = (endpoint, api_key, workspace_id)
    return Client(api_url=endpoint, api_key=api_key, workspace_id=workspace_id or None,
                  hide_inputs=hide_inputs, hide_outputs=hide_outputs,
                  tracing_sampling_rate=sampling_rate, timeout_ms=5000,
                  tracing_error_callback=lambda error: _trace_failed(destination, error))


@contextmanager
def workflow_tracing(surface, session_id=None):
    """Keep graph, model, nested agent and tool runs in the same trace context.

    Passing the client explicitly makes .env work without exporting credentials
    to process-wide environment variables. Disabled tracing creates no client.
    """
    if not settings.langsmith_tracing:
        with tracing_context(enabled=False):
            yield
        return
    key = settings.langsmith_api_key.get_secret_value()
    if not key:
        raise ValueError('LANGSMITH_API_KEY is required when LANGSMITH_TRACING=true.')
    destination = (settings.langsmith_endpoint, key, settings.langsmith_workspace_id)
    with _failure_lock:
        blocked = destination in _blocked_destinations
    if blocked:
        with tracing_context(enabled=False):
            yield
        return
    client = _client(settings.langsmith_endpoint, key, settings.langsmith_workspace_id,
                     settings.langsmith_hide_inputs, settings.langsmith_hide_outputs,
                     settings.langsmith_tracing_sampling_rate)
    metadata = {'surface': surface}
    if session_id is not None:
        metadata['session_id'] = str(session_id)
        metadata['thread_id'] = str(session_id)
    # Agent addressing and project addressing are mutually exclusive in the SDK.
    # Read from Settings so values in .env work without shell exports.
    agent_id = getattr(settings, 'langsmith_agent_id', '').strip()
    destination_config = (
        {'address': agent_address(agent_id, settings.langsmith_agent_environment)} if agent_id else
        {'project_name': settings.langsmith_project}
    )
    with tracing_context(enabled=True, client=client, **destination_config,
                         tags=['ai-drought-agent', surface], metadata=metadata):
        try:
            yield
        finally:
            # CLI runs can exit immediately; ensure buffered traces get a chance
            # to leave. API requests batch in the client's background worker.
            if surface == 'cli':
                try:
                    client.flush(timeout=5)
                except Exception as exc:
                    logging.getLogger(__name__).warning('LangSmith trace flush failed: %s', type(exc).__name__)
