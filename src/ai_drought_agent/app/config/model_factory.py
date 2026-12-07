from contextlib import asynccontextmanager
from contextvars import ContextVar
import atexit
from hashlib import sha256
from threading import Lock

from langchain.chat_models import init_chat_model
from openai import DefaultAsyncHttpxClient, DefaultHttpxClient
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.config.model_traffic import ModelTraffic


_async_clients = ContextVar("drought_model_clients", default=None)
_traffic = {}
_sync_clients = {}
_clients_lock = Lock()


def _close_clients():
    for client in _sync_clients.values():
        client.close()


atexit.register(_close_clients)


class ModelFactory:
    _models = {"low": settings.low_model, "medium": settings.medium_model, "high": settings.high_model}

    @classmethod
    def get(cls, effort: str, *, timeout: float | None = None, max_retries: int | None = None,
            max_tokens: int | None = None, reasoning_effort: str | None = None):
        effort = effort.lower()
        model_name = cls._models.get(effort, settings.medium_model)

        provider = (getattr(settings, f'{effort if effort in cls._models else "medium"}_model_provider', '')
                    or settings.model_provider).strip().lower()
        if provider == 'jetstream2':
            provider = 'jetstream'
        options = {}
        if timeout is not None:
            options["timeout"] = timeout
        options["max_retries"] = max_retries if max_retries is not None else getattr(settings, 'llm_max_retries', 3)
        if max_tokens is not None:
            options["max_tokens"] = max_tokens
        elif provider in {'jetstream', 'openai', 'ollama'}:
            options['max_tokens'] = getattr(settings, 'llm_max_output_tokens', 4096)
        if reasoning_effort is not None and provider in {"jetstream", "openai", "ollama"}:
            options["reasoning_effort"] = reasoning_effort
        if provider in {"jetstream", "openai", "ollama"}:
            endpoint = (settings.jetstream_base_url if provider == 'jetstream' else
                        settings.ollama_base_url if provider == 'ollama' else 'https://api.openai.com/v1')
            secret = settings.jetstream_api.get_secret_value() if provider == 'jetstream' else ''
            rpm = getattr(settings, f'{provider}_rpm', 0 if provider == 'ollama' else 12)
            tpm = getattr(settings, f'{provider}_tpm', 0 if provider == 'ollama' else 120000)
            policy = (provider, endpoint, sha256(secret.encode()).digest(), rpm, tpm,
                      getattr(settings, 'llm_max_queue_seconds', 180),
                      getattr(settings, 'llm_retry_initial_seconds', 2),
                      getattr(settings, 'llm_retry_max_seconds', 60))
            with _clients_lock:
                if policy not in _traffic:
                    _traffic[policy] = ModelTraffic(provider, rpm, tpm, max_queue_seconds=policy[5],
                                                   initial_backoff=policy[6], max_backoff=policy[7])
                traffic = _traffic[policy]
                if policy not in _sync_clients:
                    _sync_clients[policy] = DefaultHttpxClient(event_hooks=traffic.hooks())
                options['http_client'] = _sync_clients[policy]
            client = DefaultAsyncHttpxClient(event_hooks=traffic.hooks(asynchronous=True))
            clients = _async_clients.get()
            if clients is not None:
                clients.append(client)
            options['http_async_client'] = client

        if provider == "jetstream":
            return init_chat_model(
                model=model_name,
                model_provider="openai",
                api_key=settings.jetstream_api.get_secret_value(),
                base_url=settings.jetstream_base_url,
                **options,
            )

        if provider == "ollama":
            # Ollama exposes an OpenAI-compatible API, including tools and schemas.
            return init_chat_model(
                model=model_name,
                model_provider="openai",
                api_key="ollama",
                base_url=settings.ollama_base_url,
                **options,
            )

        return init_chat_model(model=model_name, model_provider=provider, **options)

    @staticmethod
    @asynccontextmanager
    async def async_session():
        """Own async model transports for one invocation and close them on its event loop."""
        if _async_clients.get() is not None:
            yield
            return
        clients = []
        token = _async_clients.set(clients)
        try:
            yield
        finally:
            try:
                for client in reversed(clients):
                    await client.aclose()
            finally:
                _async_clients.reset(token)
