from contextlib import asynccontextmanager
from contextvars import ContextVar

from langchain.chat_models import init_chat_model
from openai import DefaultAsyncHttpxClient
from ai_drought_agent.app.config.settings import settings


_async_clients = ContextVar("drought_model_clients", default=None)


class ModelFactory:
    _models = {"low": settings.low_model, "medium": settings.medium_model, "high": settings.high_model}

    @classmethod
    def get(cls, effort: str):
        effort = effort.lower()
        model_name = cls._models.get(effort, settings.medium_model)

        provider = settings.model_provider.lower()
        options = {}
        clients = _async_clients.get()
        if clients is not None and provider in {"jetstream", "openai", "ollama"}:
            client = DefaultAsyncHttpxClient()
            clients.append(client)
            options["http_async_client"] = client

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

        return init_chat_model(model=model_name, model_provider=settings.model_provider, **options)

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
