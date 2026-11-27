"""LangChain embedding selection independent of the project's chat models."""
import hashlib
import math
from urllib.parse import urlsplit

from langchain_openai import OpenAIEmbeddings

from ai_drought_agent.app.config.settings import settings


class EmbeddingClient:
    def __init__(self):
        self.model = settings.rag_embedding_model
        self.dimensions = settings.rag_embedding_dimensions
        self.base_url = settings.rag_embedding_base_url.rstrip("/")
        if not 1 <= self.dimensions <= 16000:
            raise ValueError("RAG embedding dimensions must be between 1 and 16000")
        endpoint = urlsplit(self.base_url)
        local_hosts = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}
        if endpoint.scheme != "https" and not (endpoint.scheme == "http" and endpoint.hostname in local_hosts):
            raise ValueError("Embedding endpoint requires HTTPS or a local host")
        # Host and Docker clients reach the same local model via different hostnames.
        identity_url = self.base_url
        if endpoint.hostname in local_hosts:
            identity_url = f"{endpoint.scheme}://localhost:{endpoint.port or (443 if endpoint.scheme == 'https' else 80)}{endpoint.path}"
        identity = f"langchain-page-recursive-v1:2400:300|{identity_url}|{self.model}|{self.dimensions}"
        self.index_version = hashlib.sha256(identity.encode()).hexdigest()[:24]

    def langchain(self):
        key = settings.rag_embedding_api_key.get_secret_value()
        if not key:
            raise ValueError("RAG_EMBEDDING_API_KEY is not configured")
        return OpenAIEmbeddings(
            model=self.model, dimensions=self.dimensions, base_url=self.base_url,
            api_key=key, max_retries=2, request_timeout=45, chunk_size=32,
            check_embedding_ctx_length=False,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self.langchain().embed_documents(texts)
        if len(vectors) != len(texts):
            raise ValueError("Embedding response item count mismatch")
        for vector in vectors:
            if len(vector) != self.dimensions or not all(math.isfinite(x) for x in vector) or not any(vector):
                raise ValueError("Embedding response has invalid dimensions or values")
        return vectors
