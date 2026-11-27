"""Opt-in tests against a dedicated PostgreSQL database with pgvector installed.

Set RAG_TEST_DATABASE_URL to a disposable test database. Each test uses a private schema.
"""
import os
from pathlib import Path
from uuid import uuid4

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_postgres import PGVectorStore
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url

from ai_drought_agent.app.database.repositories import document_repository as repository_module
from ai_drought_agent.app.database.repositories.document_repository import DocumentRepository, create_pg_engine, hybrid_config


@pytest.fixture
def isolated_postgres():
    url = os.getenv("RAG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set RAG_TEST_DATABASE_URL to a disposable pgvector test database")
    schema = "rag_test_" + uuid4().hex
    engine = create_engine(make_url(url).set(drivername="postgresql+psycopg"),
                           connect_args={"connect_timeout": 5})
    with engine.begin() as connection:
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    def path(dbapi, _):
        with dbapi.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}", public')
        dbapi.commit()
    event.listen(engine, "connect", path)
    engine.dispose()
    try:
        # The extension must already exist; no extension permissions needed for the test role.
        sql = Path("scripts/sql/001_rag.sql").read_text().replace("CREATE EXTENSION IF NOT EXISTS vector;", "")
        with engine.begin() as connection:
            for statement in sql.split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)
        yield engine, schema, url
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


def test_atomic_update_and_langchain_hybrid_filters(isolated_postgres, monkeypatch):
    engine, schema, url = isolated_postgres
    repository = DocumentRepository(engine)
    embedder = DeterministicFakeEmbedding(size=3)
    def insert(document_id, version, chunk_id, body):
        metadata = {"document_id": document_id, "document_version": version,
                    "title": document_id, "source_url": "https://example.org/paper"}
        repository.replace(metadata, [{"chunk_id": chunk_id, "pdf_page": 1, "text": body}],
                           embedder.embed_documents([body]), "fixture")
    insert("ref-09", "old", "a" * 64, "Rain gauge maintenance and inspection")
    insert("ref-08", "other", "b" * 64, "Rain gauge groundwater recharge")
    with pytest.raises(Exception):
        repository.replace({"document_id": "ref-09", "document_version": "bad", "title": "Bad"},
                           [{"chunk_id": "c" * 64, "pdf_page": -1, "text": "broken"}], [[1., 0., 0.]], "fixture")
    assert repository.has_version("ref-09", "old", "fixture")
    pg = create_pg_engine(make_url(url).set(drivername="postgresql+psycopg"),
                          connect_args={"connect_timeout": 5})
    try:
        store = PGVectorStore.create_sync(
            engine=pg, embedding_service=embedder, table_name="rag_chunks", schema_name=schema,
            id_column="store_id", content_column="body", metadata_json_column="metadata",
            metadata_columns=["chunk_id", "document_id", "document_version", "index_version", "pdf_page", "active"],
            hybrid_search_config=hybrid_config(),
        )
        monkeypatch.setattr(repository_module, "vector_store", lambda _: store)
        rows = repository.candidates("rain gauge", embedder.embed_query("rain gauge"), "fixture", ["ref-09"])
        assert rows and {r[0]["document_id"] for r in rows} == {"ref-09"}
        insert("ref-09", "new", "d" * 64, "New rain gauge instructions")
        rows = repository.candidates("rain gauge", embedder.embed_query("rain gauge"), "fixture", ["ref-09"])
        assert {r[0]["document_version"] for r in rows} == {"new"}
        repository.deactivate("ref-09", "fixture")
        assert repository.candidates("rain gauge", embedder.embed_query("rain gauge"), "fixture", ["ref-09"]) == []
    finally:
        import asyncio
        asyncio.run(pg.close())
