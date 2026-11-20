-- Run explicitly against PostgreSQL. The executing role needs extension/table privileges.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS rag_documents (
    document_id text NOT NULL,
    document_version text NOT NULL,
    index_version text NOT NULL,
    metadata jsonb NOT NULL,
    active boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, document_version, index_version)
);
CREATE UNIQUE INDEX IF NOT EXISTS rag_one_active_version
    ON rag_documents(document_id, index_version) WHERE active;
CREATE TABLE IF NOT EXISTS rag_chunks (
    store_id text PRIMARY KEY,
    chunk_id text NOT NULL,
    document_id text NOT NULL,
    document_version text NOT NULL,
    index_version text NOT NULL,
    pdf_page integer NOT NULL CHECK (pdf_page > 0),
    body text NOT NULL,
    embedding vector NOT NULL,
    search_text tsvector NOT NULL,
    metadata jsonb NOT NULL,
    active boolean NOT NULL DEFAULT false,
    UNIQUE (chunk_id, index_version),
    FOREIGN KEY (document_id, document_version, index_version)
        REFERENCES rag_documents(document_id, document_version, index_version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS rag_text_search ON rag_chunks USING gin(search_text);
CREATE INDEX IF NOT EXISTS rag_chunk_document ON rag_chunks(document_id, index_version);
