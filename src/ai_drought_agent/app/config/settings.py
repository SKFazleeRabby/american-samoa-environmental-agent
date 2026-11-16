from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    jetstream_api: SecretStr
    jetstream_base_url: str = "https://llm.jetstream-cloud.org/api/"
    openai_api: SecretStr
    claude_api: SecretStr
    gemini_api: SecretStr
    model_provider: str
    low_model: str
    medium_model: str
    high_model: str
    router_effort: str = "low"
    normalizer_effort: str = "low"
    planner_effort: str = "medium"
    explore_effort:str = "medium"
    analytics_effort: str = "medium"
    answer_effort: str = "medium"
    judge_effort: str = "medium"
    research_effort: str = "high"
    brave_search_api_key: SecretStr = SecretStr("")
    database_url: str
    max_agent_steps: int = 15
    max_retries: int = 2
    max_rows: int = 10000
    query_timeout_seconds: int = 30
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
