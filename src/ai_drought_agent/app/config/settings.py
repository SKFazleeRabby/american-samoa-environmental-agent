from pydantic import Field, SecretStr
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
    rag_enabled: bool = False
    rag_corpus_root: str = "knowledge_base/referenced_papers"
    rag_embedding_base_url: str = "https://api.openai.com/v1"
    rag_embedding_api_key: SecretStr = SecretStr("")
    rag_embedding_model: str = "text-embedding-3-small"
    rag_embedding_dimensions: int = Field(default=1536, ge=1, le=16000)
    rag_top_k: int = Field(default=6, ge=1, le=10)
    rag_context_max_chars: int = Field(default=18000, ge=100, le=40000)
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8", extra="ignore"
    )


settings = Settings()
