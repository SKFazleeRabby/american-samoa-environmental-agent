# RAG implementation reference

Start with [Days 15–19](rag-bootcamp.md). The [full source companion](rag-solution-source.md) includes complete files, including the integrations with your agents and graph. The executable source lives in `src/ai_drought_agent/`; edit that source rather than the documentation snapshot.

## Implementation map

| Bootcamp lesson | Executable file | What to inspect |
| --- | --- | --- |
| 15: intake and extraction | [document_ingestion_service.py](../src/ai_drought_agent/app/services/document_ingestion_service.py) | Manifest admission, checksums, LangChain PDF/HTML loaders, page conversion, recursive splitting |
| 15: contracts | [retrieval.py](../src/ai_drought_agent/app/agents/schemas/retrieval.py) | Query limits, typed passages, statuses, citation requests and verified provenance |
| 16: embeddings | [embedding_factory.py](../src/ai_drought_agent/app/config/embedding_factory.py) | LangChain `OpenAIEmbeddings`, model identity, output validation |
| 16: persistence | [document_repository.py](../src/ai_drought_agent/app/database/repositories/document_repository.py) | Atomic replacement and LangChain `PGVectorStore` configuration |
| 16: database setup | [001_rag.sql](../scripts/sql/001_rag.sql) | Explicit PostgreSQL/pgvector DDL and active-version constraint |
| 17: retrieval | [retrieval_service.py](../src/ai_drought_agent/app/services/retrieval_service.py) | Candidate selection, context limits, exact citation checks |
| 17: tools | [document_tools.py](../src/ai_drought_agent/app/tools/document_tools.py) | Shared MCP functions and invocation-scoped LangChain tools |
| 17: MCP registration | [server.py](../src/ai_drought_agent/mcp_server/server.py) | `search_documents`, `get_document_passage`, `get_document_metadata` |
| 18: routing | [router_agent.py](../src/ai_drought_agent/app/agents/routers/router_agent.py) | Local documents versus web verification versus observations |
| 18: orchestration | [nodes.py](../src/ai_drought_agent/app/graph/nodes.py) | Independent forwarding of `rag_required` and `web_required` |
| 18: document research | [research_agent.py](../src/ai_drought_agent/app/agents/research_agent.py) | Capability selection, structured output, citation verification |
| 18: hybrid research | [analytics_agent.py](../src/ai_drought_agent/app/agents/analytics_agent.py) | Conditional researcher tools and citations in analysis results |
| 18: presentation | [answer_agent.py](../src/ai_drought_agent/app/agents/answer_agent.py) | Page-aware references in chat while preserving report structure |
| 19: commands | [rag.py](../scripts/rag.py) | Setup, dry run, ingestion, search, metadata, deactivation |
| 19: evaluation | [evaluate_rag.py](../scripts/evaluate_rag.py) | Document Recall@k smoke evaluation without chat calls |
| 19: verification | [test_rag.py](../tests/test_rag.py), [test_rag_postgres.py](../tests/test_rag_postgres.py) | Offline cases and opt-in real PostgreSQL integration |

## Why these boundaries match this project

The existing application uses repository → service → tool → agent boundaries. The implementation follows the same direction. No new top-level orchestration framework or duplicate chat client is introduced.

LangChain handles the reusable machinery: loaders, Documents, splitters, embedding API calls/retries, dense/full-text search and rank fusion, tool registration, structured output, and agent execution. The existing LangGraph remains responsible for route → research/analysis → answer and conversation checkpoints.

The small amount of explicit SQL implements project-specific persistence semantics. LangChain's ordinary vector-store writes do not combine this project's source-version activation and all passage inserts into one application transaction. `DocumentRepository.replace()` supplies that atomic boundary. Search, including fusion, uses LangChain's implementation rather than a parallel search engine.

Two tool entry paths intentionally share the same service:

- External MCP clients call the three registered FastMCP tools.
- The in-process research agents use LangChain wrappers around the same service functions. These wrappers capture returned evidence in an invocation-local ledger before the model cites it.

This avoids an extra HTTP round trip for local research and gives citation validation access to the actual passages. Chat and MCP processes must use the same database, embedding configuration, and corpus/index settings. An application process that can reach MCP but cannot reach the database needs a future remote-tool wrapper with equivalent evidence capture.

## Data contracts

### Search request

```json
{
  "query": "How does the handbook describe rain gauge maintenance?",
  "top_k": 6,
  "document_ids": ["ref-09"]
}
```

`ref-NN` preserves the bibliography reference number. `document_ids` is the implemented scope filter. Geography, publication-date, event-date, and authority filters are future additions requiring curated metadata; they are not silently inferred or accepted as unsupported tool parameters.

### Search result

The following is illustrative; actual hashes, text, rank scores, and pages come from the ingested source:

```json
{
  "status": "ok",
  "mode": "hybrid_rrf",
  "index_version": "<embedding-and-chunker-configuration-hash>",
  "passages": [
    {
      "chunk_id": "<64-character-content-derived-id>",
      "document_id": "ref-09",
      "document_version": "<file-sha256>",
      "index_version": "<configuration-hash>",
      "title": "WRRC ASPA Hydrologic Monitoring Network Handbook",
      "source_url": "https://example.org/actual-source.pdf",
      "doi": null,
      "pdf_page": 14,
      "text": "<exact extracted passage>",
      "version_note": "",
      "score": 0.03
    }
  ],
  "warnings": ["Retrieval rank is not confidence. Verify that passages support each claim."],
  "truncated": false
}
```

`pdf_page` is a one-based position in the PDF, not a printed page label. An optional HTML snapshot uses page 1 with an explicit snapshot note. Page labels and richer section annotations can be added without changing the central chunk identity contract.

### Citation lifecycle

The model returns a citation request, not trusted source metadata:

```json
{
  "chunk_id": "<returned-chunk-id>",
  "finding": "<claim supported by the passage>",
  "quote": "<short exact substring of that passage>"
}
```

`EvidenceLedger.verify()` checks that the chunk was returned in this invocation and the quote occurs in it after whitespace normalization. It supplies the title, URL, document/version, PDF page, and version note from stored evidence. Research and analysis both overwrite any model-generated `verified_document_citations`. Invalid requests are excluded and the result gains a limitation.

This protects provenance. It does not prove that a finding follows from its quote, that a source is scientifically correct, or that a narrative has no other unsupported assertions. Those require claim-support review and evaluation. Web sources retain the existing web-research contract; this work does not add a full web-page fetching/verifier pipeline.

## Configuration and index lifecycle

The reference implementation defaults to `RAG_ENABLED=false`. Setup and ingestion are explicit commands. The `rag.py` CLI can inspect/prepare the index independently of enabling online retrieval.

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | Existing PostgreSQL connection; no second database required |
| `RAG_ENABLED` | Enable the local document tools for agents/MCP |
| `RAG_CORPUS_ROOT` | Approved source folder containing the manifest and downloaded files |
| `RAG_EMBEDDING_BASE_URL` | OpenAI-compatible embedding endpoint |
| `RAG_EMBEDDING_API_KEY` | Separate embedding credential |
| `RAG_EMBEDDING_MODEL` | Model supported by that endpoint |
| `RAG_EMBEDDING_DIMENSIONS` | Actual vector dimension, validated against provider output |
| `RAG_TOP_K` | CLI default result count, 1–10; agent tool default is six |
| `RAG_CONTEXT_MAX_CHARS` | Maximum excerpt characters per retrieval response, 100–40,000 |

The embedding adapter uses LangChain's request timeout, retries, and batching. Character-bounded chunks do not require a separate tokenizer and fit the supplied model's normal input size. Verify limits when selecting a different model. Do not use a model alias whose underlying embedding space changes without deliberately rebuilding the index.

The index identity includes the embedding URL/model/dimension and the extraction/chunking implementation marker. Increment the marker if you change extraction/splitting behavior. A changed identity selects a separate namespace, preventing new-model queries from accidentally searching old-model vectors. Reingest and restart processes when switching configuration.

Within an index, changed documents replace their prior active version transactionally. Unchanged active file hashes skip embedding calls. Metadata-only manifest changes require reactivation/reingestion; run `deactivate` then `ingest` to refresh them. Old versions remain stored but are excluded from normal retrieval.

The implementation keeps exact vector search for the current small corpus and a GIN index for PostgreSQL text search. HNSW/IVFFlat tuning, reranking, automatic deletion synchronization, global blue/green corpus activation, and database retention policies are separate deployment extensions.

## Corpus handling and extraction limitations

The downloaded inventory is not a guarantee of extraction quality. Complete PDFs are eligible; previews and unavailable full texts are excluded. HTML is opt-in and may retain website boilerplate. Reference 6 remains an author thesis-chapter version. Sparse/garbled extracted pages are omitted with warnings available through metadata.

PyPDFLoader uses layout extraction to help preserve columns. PyMuPDFLoader is a fallback when pypdf reaches a content-stream parsing limit. Neither establishes that equations and scientific tables were perfectly reconstructed. Sources with extraction warnings need review, and scanned pages need an OCR/preparation step before relying on their content. Rotated PDF text can degrade layout even if extraction completes.

The tools use a per-call excerpt budget, top-k cap, page deduplication, and a per-document page cap for unrestricted searches. The existing Deep Agent handles its own conversation summarization; the evidence ledger is not a replacement for chat history management. ResearchAgent also has a recursion limit tied to `MAX_AGENT_STEPS`.

## Running and troubleshooting

`docker compose up -d --build` creates the RAG schema during the initial
`ingest` table-creation step, alongside the observation tables. It then runs
`rag-init` to index complete PDFs when `RAG_ENABLED=true`. The embedding service
must be configured and reachable; use `RAG_DOCKER_EMBEDDING_BASE_URL` when its
container URL differs from the host URL. Unchanged active documents are skipped.
Inspect `docker compose logs rag-init` and `.rag/ingestion-report.json` for results.
The standalone commands below remain useful for manual operation and diagnostics.

```powershell
uv sync --locked
uv run --locked python scripts/rag.py status
uv run --locked python scripts/rag.py status --check-db
uv run --locked python scripts/rag.py ingest --dry-run
uv run --locked python scripts/rag.py setup
uv run --locked python scripts/rag.py ingest
uv run --locked python scripts/rag.py search "groundwater recharge in Tutuila" --top-k 6
uv run --locked python -m ai_drought_agent.mcp_server.server
# In another terminal:
uv run --locked python scripts/chat.py
```

| Symptom | Check |
| --- | --- |
| Extension `vector` unavailable | Install pgvector on the PostgreSQL server; installing the Python package alone is insufficient |
| Setup permission error | Use a role allowed to create the extension/tables, or have the administrator install the extension |
| `rag_chunks` does not exist | Run the explicit setup command against the same database used by the application |
| Embedding request fails | Check the separate RAG key, endpoint, supported model, `dimensions` parameter, and provider limits |
| Local tools return unavailable | Check `RAG_ENABLED`, database access, setup, index configuration, and provider credentials |
| No results after model change | Ingest into the newly selected embedding/index namespace |
| Named paper yields no evidence | Check manifest admission, preview status, extraction report, and exact `ref-NN` filter |
| HTML import/parser error | Run `uv sync --locked`; the loader explicitly uses Python's built-in HTML parser |
| PDF appears to cite wrong page | Compare the PDF position to its printed label; the implementation reports PDF positions |
| Source is retired but reappears | Reingestion of an admitted record activates it; also update your intake policy/manifest |

## Verification record

Implementation-session checks: 64 focused RAG/agent/analysis/visualization tests passed; the dedicated PostgreSQL test skipped because `RAG_TEST_DATABASE_URL` was not configured. Real-source extraction and chunking prepared all 26 complete PDFs and eight optional HTML snapshots (3,420 chunks); the three preview/unavailable references remained excluded. The run recorded extraction/layout warnings for review. No live embedding calls or database migrations were executed during these checks. The installed LangChain community loader package also emits a deprecation notice; its APIs are covered by the lock and smoke checks, and can be migrated to standalone loader integrations when selected.

Offline regression tests and a real-corpus extraction dry run can run without a live embedding service or database migration. The PostgreSQL integration test is opt-in through `RAG_TEST_DATABASE_URL`; it uses deterministic embeddings and a private temporary schema in a disposable database. A skipped integration test is not a successful live database check.

The included evaluation fixture is a seed relevance smoke set, not a validated research benchmark. Its evaluator reports document Recall@k and explicitly excludes answer correctness, support, and abstention metrics. Build and review a held-out set before making accuracy claims.

The original implementation-session readiness check ran without a live database or
embedding credential. Subsequent live validation configured local Ollama
(`nomic-embed-text`, 768 dimensions), enabled pgvector, and indexed all 26 admitted
PDFs. Compose initialization creates the RAG schema during first table creation
and skips unchanged documents on restart. The eight seed relevance cases retrieved
their expected documents at k=6; a live research answer also returned a verified
document citation. These are smoke checks, not a general answer-accuracy benchmark.
Use `scripts/rag.py status --check-db` to inspect your current deployment.
