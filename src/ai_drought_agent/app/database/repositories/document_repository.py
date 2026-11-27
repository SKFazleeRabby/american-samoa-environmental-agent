"""Parameterized PostgreSQL document storage. No schema changes at import time."""
import json
import hashlib
import asyncio
import sys
from functools import lru_cache
from threading import Thread

from sqlalchemy.engine import make_url
from langchain_postgres import PGEngine, PGVectorStore
from langchain_postgres.v2.hybrid_search_config import HybridSearchConfig, reciprocal_rank_fusion

from ai_drought_agent.app.config.embedding_factory import EmbeddingClient
from ai_drought_agent.app.config.settings import settings

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from ai_drought_agent.app.database.connection import database


def hybrid_config(query=""):
    return HybridSearchConfig(
        tsv_column="search_text", fts_query=query, primary_top_k=20, secondary_top_k=20,
        fusion_function=reciprocal_rank_fusion, fusion_function_parameters={"rrf_k": 60},
    )


@lru_cache(maxsize=1)
def _postgres_loop():
    # Psycopg cannot use Windows' default Proactor loop. Keep this choice local
    # to the database worker so subprocess-capable application loops still work.
    loop = asyncio.SelectorEventLoop()
    Thread(target=loop.run_forever, name="rag-postgres", daemon=True).start()
    return loop


def create_pg_engine(url, **kwargs):
    if sys.platform == "win32":
        return PGEngine.from_engine(create_async_engine(url, **kwargs), loop=_postgres_loop())
    return PGEngine.from_connection_string(url, **kwargs)


@lru_cache(maxsize=4)
def vector_store(index_version):
    # PGEngine owns its background loop, so sync chat turns do not reuse a closed event loop.
    client = EmbeddingClient()
    if client.index_version != index_version:
        raise ValueError("Configured embedding index changed during this request")
    engine = create_pg_engine(
        make_url(settings.database_url).set(drivername="postgresql+psycopg"),
        pool_pre_ping=True, connect_args={
            "connect_timeout": settings.database_connect_timeout_seconds,
            "options": "-c statement_timeout=10000",
        },
    )
    return PGVectorStore.create_sync(
        engine=engine, embedding_service=client.langchain(), table_name="rag_chunks",
        id_column="store_id", content_column="body", metadata_json_column="metadata",
        metadata_columns=["chunk_id", "document_id", "document_version", "index_version", "pdf_page", "active"],
        hybrid_search_config=hybrid_config(),
    )


class DocumentRepository:
    def __init__(self, engine=None):
        self.engine = engine or database.engine

    def has_version(self, document_id, version, index_version):
        with self.engine.connect() as connection:
            return bool(connection.execute(text("""
                SELECT 1 FROM rag_documents WHERE document_id=:id
                AND document_version=:version AND index_version=:index AND active
            """), {"id": document_id, "version": version, "index": index_version}).scalar())

    def replace(self, metadata, chunks, vectors, index_version):
        # Embeddings are prepared before this transaction. Failed updates leave old evidence active.
        with self.engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext(:id))"),
                               {"id": metadata["document_id"]})
            connection.execute(text("""UPDATE rag_documents SET active=false
                WHERE document_id=:id AND index_version=:index"""),
                {"id": metadata["document_id"], "index": index_version})
            connection.execute(text("""UPDATE rag_chunks SET active=false
                WHERE document_id=:id AND index_version=:index"""),
                {"id": metadata["document_id"], "index": index_version})
            params = {**metadata, "index": index_version, "metadata": json.dumps(metadata)}
            connection.execute(text("""
                INSERT INTO rag_documents(document_id, document_version, index_version, metadata, active)
                VALUES (:document_id, :document_version, :index, CAST(:metadata AS jsonb), true)
                ON CONFLICT (document_id, document_version, index_version)
                DO UPDATE SET active=true, metadata=EXCLUDED.metadata
            """), params)
            connection.execute(text("""DELETE FROM rag_chunks WHERE document_id=:document_id
                AND document_version=:document_version AND index_version=:index"""), params)
            for chunk, vector in zip(chunks, vectors, strict=True):
                connection.execute(text("""
                    INSERT INTO rag_chunks(store_id, chunk_id, document_id, document_version, index_version,
                                           pdf_page, body, embedding, search_text, metadata, active)
                    VALUES (:store_id, :chunk_id, :document_id, :document_version, :index, :pdf_page, :text,
                            CAST(:vector AS vector), to_tsvector('english', :search), CAST(:metadata AS jsonb), true)
                """), {**params, **chunk, "vector": json.dumps(vector),
                        "search": metadata["title"] + " " + chunk["text"],
                        "store_id": hashlib.sha256((chunk["chunk_id"] + index_version).encode()).hexdigest()})

    def deactivate(self, document_id, index_version):
        with self.engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext(:id))"),
                               {"id": document_id})
            connection.execute(text("""UPDATE rag_chunks SET active=false
                WHERE document_id=:id AND index_version=:index"""),
                {"id": document_id, "index": index_version})
            connection.execute(text("""UPDATE rag_documents SET active=false
                WHERE document_id=:id AND index_version=:index"""),
                {"id": document_id, "index": index_version})

    def candidates(self, query, vector, index_version, document_ids):
        filters = {"active": True, "index_version": index_version}
        if document_ids:
            filters["document_id"] = {"$in": document_ids}
        # LangChain performs both searches, applies filters to both branches, and fuses ranks.
        hits = vector_store(index_version).similarity_search_with_score_by_vector(
            vector, k=40, filter=filters, hybrid_search_config=hybrid_config(query),
        )
        return [({**doc.metadata, "text": doc.page_content, "metadata": doc.metadata}, score)
                for doc, score in hits]

    def passage(self, chunk_id, index_version):
        with self.engine.connect() as connection:
            return connection.execute(text("""
                SELECT c.chunk_id, c.document_id, c.document_version, c.index_version,
                       c.pdf_page, c.body AS text, d.metadata
                FROM rag_chunks c JOIN rag_documents d USING(document_id, document_version, index_version)
                WHERE c.chunk_id=:chunk AND c.index_version=:index AND d.active
            """), {"chunk": chunk_id, "index": index_version}).mappings().first()

    def metadata(self, document_id, index_version):
        with self.engine.connect() as connection:
            return connection.execute(text("""SELECT metadata FROM rag_documents
                WHERE document_id=:id AND index_version=:index AND active"""),
                {"id": document_id, "index": index_version}).scalar()
