from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from ai_drought_agent.app.database.configuration import connection_url


class Settings(BaseSettings):
    jetstream_api: SecretStr
    jetstream_base_url: str = "https://llm.jetstream-cloud.org/api/"
    ollama_base_url: str = "http://localhost:11434/v1"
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
    database_url: str = ''
    db_name: str = 'drought'
    db_user: str = Field(default='drought', validation_alias=AliasChoices('db_user', 'db_uuser'))
    db_password: SecretStr = SecretStr('')
    db_host: str = 'localhost'
    db_port: int = Field(default=5432, ge=1, le=65535)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    max_agent_steps: int = 15
    max_retries: int = 2
    max_rows: int = 10000
    query_timeout_seconds: int = 30
    mcp_server_url: str = 'http://localhost:8001/mcp'
    rag_enabled: bool = False
    rag_corpus_root: str = "knowledge_base/referenced_papers"
    rag_embedding_base_url: str = "https://api.openai.com/v1"
    rag_embedding_api_key: SecretStr = SecretStr("")
    rag_embedding_model: str = "text-embedding-3-small"
    rag_embedding_dimensions: int = Field(default=1536, ge=1, le=16000)
    rag_top_k: int = Field(default=6, ge=1, le=10)
    rag_context_max_chars: int = Field(default=18000, ge=100, le=40000)
    api_cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])
    api_chat_max_sessions: int = Field(default=128, ge=1, le=10000)
    api_chat_session_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    api_chat_max_turns: int = Field(default=50, ge=1, le=500)
    dashboard_cache_seconds: int = Field(default=60, ge=0, le=300)
    dashboard_cache_max_entries: int = Field(default=16, ge=1, le=128)
    analysis_excluded_stations: str = 'Gml Smo'
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8", extra="ignore"
    )

    @model_validator(mode='after')
    def resolve_database(self):
        self.database_url = connection_url(self.database_url, name=self.db_name, user=self.db_user,
            password=self.db_password.get_secret_value(), host=self.db_host,
            port=self.db_port).render_as_string(hide_password=False)
        return self


settings = Settings()
