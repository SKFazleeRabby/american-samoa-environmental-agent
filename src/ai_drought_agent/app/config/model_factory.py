from langchain.chat_models import init_chat_model
from ai_drought_agent.app.config.settings import settings


class ModelFactory:
    _models = {"low": settings.low_model, "medium": settings.medium_model, "high": settings.high_model}

    @classmethod
    def get(cls, effort: str):
        effort = effort.lower()
        model_name = cls._models.get(effort, settings.medium_model)

        if settings.model_provider.lower() == "jetstream":
            return init_chat_model(
                model=model_name,
                model_provider="openai",
                api_key=settings.jetstream_api.get_secret_value(),
                base_url=settings.jetstream_base_url
            )

        return init_chat_model(model=model_name, model_provider=settings.model_provider)