# RAG bootcamp — complete project implementation

This bootcamp now includes working code in this repository, not only a list of suggested tasks. Follow Days 15–19 to understand and run the implementation. The [implementation reference](rag-implementation.md) explains the file boundaries, data flow, configuration, and limitations. The [complete source companion](rag-solution-source.md) contains the implementation and integration files in full.

## What you will build and run

A local-document research path for the existing American Samoa Drought Agent:

```text
Downloaded-reference manifest
  → LangChain PDF/HTML loaders
  → LangChain Documents and RecursiveCharacterTextSplitter
  → LangChain OpenAIEmbeddings
  → PostgreSQL + pgvector
  → LangChain PGVectorStore hybrid retrieval + built-in reciprocal rank fusion
  → project RetrievalService and read-only MCP tools
  → ResearchAgent / Analytics researcher in the existing LangGraph
  → typed evidence and verified page citations
  → AnswerAgent / scripts/chat.py
```

Use the packages already suited to each task. The implementation uses LangChain loaders, splitting, embedding integration, vector-store search/fusion, tools, structured output, and agent creation. Your existing LangGraph routes and checkpoints remain the orchestrator. Project code handles corpus admission, atomic document-version replacement, response bounds, and citation provenance.

### Required setup

Use the existing populated PostgreSQL database or a separate development copy with the same observation schema. PostgreSQL must have pgvector available; the setup command creates the extension if your database role has permission. Docker is optional, not a project dependency. Do not start a new empty database and expect station analysis to work.

From the project root:

```powershell
uv sync --locked
uv run --locked python scripts/rag.py --help
uv run --locked python scripts/rag.py status
```

Keep the existing model and database settings in your local `.env`. Add the RAG settings shown in `.env.example`:

```dotenv
RAG_ENABLED=true
RAG_CORPUS_ROOT=knowledge_base/referenced_papers
RAG_EMBEDDING_BASE_URL=https://api.openai.com/v1
RAG_EMBEDDING_API_KEY=<your-embedding-provider-key>
RAG_EMBEDDING_MODEL=text-embedding-3-small
RAG_EMBEDDING_DIMENSIONS=1536
RAG_TOP_K=6
RAG_CONTEXT_MAX_CHARS=18000
```

The supplied embedding implementation uses LangChain's OpenAI-compatible integration, independently of your chat provider. A Jetstream chat endpoint is not assumed to support embeddings. For a compatible alternative embedding endpoint, set its base URL, key, model, and actual dimension. It must accept the embeddings request format, including `dimensions`; choose a different LangChain embedding class in `embedding_factory.py` if it does not.

Ingestion sends admitted document chunks to the configured embedding provider. The dry run does not call that provider or write database rows. `RAG_ENABLED` controls agent/MCP retrieval; the explicit CLI search and ingestion commands can be used during setup before enabling agent retrieval.

## Day 15 — Admit and extract the real reference corpus

**Learning goal:** Understand how source completeness and page provenance become part of retrieval.

**Implementation files:** `app/services/document_ingestion_service.py` and `app/agents/schemas/retrieval.py`, under `src/ai_drought_agent/`.

1. Read `corpus_file()`. It resolves files under the configured corpus root, rejects paths outside that root, and bounds file size.
2. Read `extract_pages()`. `PyPDFLoader` returns a LangChain Document for each PDF page. Its zero-based page metadata becomes a one-based PDF page number. The PyMuPDF loader handles PDFs that exceed pypdf's parsing limit without disabling that parser's limits.
3. Read the admission branch in `DocumentIngestionService.ingest()`. Complete PDFs are admitted. Two-page previews and references without full text are excluded. HTML snapshots require `--include-web`.
4. Read `chunk_pages()`. `RecursiveCharacterTextSplitter` produces page-local chunks of up to 2,400 characters with 300-character overlap. These are character counts, not token counts. Chunk identities include document ID, file hash, PDF page, character offset, and passage text.
5. Inspect how the manifest's source URL, DOI, verified title, author-version note, file hash, and extraction warnings are preserved.

Run the real intake pipeline without embedding charges or database writes:

```powershell
uv run --locked python scripts/rag.py ingest --dry-run --report .rag/intake.json
# Optional: also inspect saved HTML resources.
uv run --locked python scripts/rag.py ingest --dry-run --include-web --report .rag/intake-with-web.json
```

Open the generated JSON report. `ready` means text was extracted and chunked, not that every equation or table is correctly represented. `failed` records are isolated; the command exits nonzero if any record failed. Sparse/garbled pages are flagged and omitted from chunks. Inspect them against the source before relying on that document.

**Exercise:** Compare an extracted method paragraph with the PDF. Check the page position, equation formatting, and a two-column page. Use reference 9 for the monitoring handbook. Reference 6 must retain its thesis-chapter version note. References 3 and 15 must remain excluded previews.

**Done when:** Every ready document has stable page-aware chunks, preview records stay excluded, and extraction warnings have been reviewed. OCR is an explicit source-preparation task; this implementation does not automatically OCR scanned pages or reconstruct tables/equations.

## Day 16 — Configure embeddings and build the persistent index

**Learning goal:** Keep document versions and embedding spaces reproducible.

**Implementation files:** `app/config/embedding_factory.py`, `app/database/repositories/document_repository.py`, and `scripts/sql/001_rag.sql`.

1. Read `EmbeddingClient`. It creates `OpenAIEmbeddings`, lets LangChain handle requests/retries/batching, and validates the resulting vector counts, dimensions, finite values, and nonzero vectors.
2. Inspect `index_version`. It hashes the embedding endpoint, model, dimensions, and extraction/splitter configuration identifier. Changing any of those selects another index namespace.
3. Read the migration. `rag_documents` stores source versions and metadata; `rag_chunks` stores passage text, vectors, full-text indexes, and page metadata. No observation tables are modified.
4. Read `DocumentRepository.replace()`. All embeddings are prepared first. A database transaction then retires the old version and activates the complete replacement, using a per-document advisory lock. Failure rolls back to the prior searchable version.
5. Read `has_version()`. Unchanged active file/index versions skip embedding calls. Repeat ingestion is safe. The manifest is an intake inventory, not an automatic deletion list.

Create the tables explicitly, then ingest:

```powershell
uv run --locked python scripts/rag.py setup
uv run --locked python scripts/rag.py ingest --report .rag/ingestion.json
# Run again: indexed records should become unchanged.
uv run --locked python scripts/rag.py ingest --report .rag/repeat-ingestion.json
```

The setup migration is idempotent for this initial schema. It is not a general upgrade manager for arbitrary older schemas. If your role cannot install pgvector, have the database administrator install it before running setup.

Use `scripts/rag.py status --check-db` to inspect database/table readiness and the active-document count for the configured index. Status never makes an embedding call or prints credentials. Source PDFs and HTML snapshots remain local and are excluded from Git; the committed reference inventory records their sources and checksums. Restore those files under the corpus root on a fresh checkout before ingesting.

**Exercise:** In a development corpus, update a file and its manifest checksum together. Reingest and verify that the new file version replaces the old one only after successful embedding. Change the configured embedding model/dimension and verify that an empty new index is selected until ingestion completes. Restart chat after index configuration changes.

**Done when:** Documents survive process restarts, repeated ingestion avoids charges, and failed updates leave the previous document version active.

## Day 17 — Use LangChain hybrid retrieval through a service and MCP

**Learning goal:** Retrieve relevant source passages without handing agents SQL or file-system access.

**Implementation files:** `app/services/retrieval_service.py`, `app/tools/document_tools.py`, `app/database/repositories/document_repository.py`, and `mcp_server/server.py`.

1. Read `vector_store()` and `hybrid_config()`. They construct `PGEngine`, `PGVectorStore`, and `HybridSearchConfig` with LangChain's built-in reciprocal rank fusion. There is no custom vector search or fusion implementation.
2. Read `candidates()`. The configured index, active version, and requested `document_ids` filter both dense and full-text retrieval. A fresh hybrid configuration per query prevents accidental reuse of a previous full-text query.
3. Read `RetrievalService.search()`. It deduplicates overlapping chunks from the same page, limits document domination, and enforces result and character budgets. Ranking is not a probability of correctness.
4. Inspect `DocumentPassage` and `RetrievalResult`: callers receive typed provenance, exact excerpts, status, warnings, and truncation information.
5. Inspect the three MCP registrations. Agents and MCP clients share the same service functions.

Run a retrieval independently of the chat model:

```powershell
uv run --locked python scripts/rag.py search "Rain gauge maintenance in the monitoring handbook" --document ref-09 --top-k 6
uv run --locked python scripts/rag.py metadata ref-09
```

The tools are:

| Tool | Arguments | Returns |
| --- | --- | --- |
| `search_documents` | `query`, `top_k` (1–10), optional `document_ids` | Bounded ranked passages with source/page/chunk/version metadata |
| `get_document_passage` | `chunk_id` | One exact stored passage from the configured active index |
| `get_document_metadata` | `document_id`, such as `ref-09` | Source metadata, version note, extraction warnings |

Statuses distinguish `ok`, `no_evidence`, `unavailable`, and `invalid_request`. With vector search, unrelated queries can still return nearest neighbors; the researcher must check actual support and abstain when appropriate. No uncalibrated score cutoff is presented as confidence.

**Exercise:** Search for an exact report title, a methodological synonym, and an unsupported question. Try `ref-03`; an excluded preview must not appear as complete evidence. Copy a real chunk ID into `get_document_passage` and inspect its source page.

**Done when:** A named-document filter is respected, source pages are correct, results stay bounded, and unavailable retrieval is distinguishable from missing evidence.

## Day 18 — Connect retrieval to the existing LangGraph

**Learning goal:** Execute local research independently of web search and preserve structured results.

**Implementation files:** Router, graph nodes, ResearchAgent, AnalyticsAgent, research/analysis schemas, AnswerAgent, and `skills/research/SKILL.md`.

The routing rules are:

| Request | Route and capabilities |
| --- | --- |
| Local handbook, paper, or document-grounded method | research; RAG required; web not required |
| Last major drought or external event verification | research; dated web verification required; local documents may supplement |
| Station calculation alone | analytic; observation/drought tools; no automatic research |
| Calculation plus literature explanation | analytic/HYBRID; local researcher enabled |
| Calculation plus historical-event verification | analytic/HYBRID; web researcher enabled; RAG if also requested |

1. Trace `rag_required` from RouterAgent through `graph/nodes.py` to the appropriate agent.
2. Read ResearchAgent's capability selection. A missing Brave key disables web verification, not local retrieval.
3. Read AnalyticsAgent's researcher tool selection. Observation calculations stay in the parent; document research is delegated only when requested.
4. Inspect `EvidenceLedger`: it records only passages returned during the current invocation and validates citation IDs and exact quote substrings. Source titles, URLs, versions, and page numbers are supplied from those passages, not invented by the model.
5. Inspect `document_citations` and `verified_document_citations` in both result schemas. The application discards model-supplied verified metadata and rebuilds it from the ledger. Invalid citations are removed and a limitation is added.
6. Read AnswerAgent's rendering. Analysis still uses your five required sections. Page-aware document findings appear in Detailed Analysis. Local evidence remains structured before chat presentation.

Start MCP and chat in separate terminals:

```powershell
uv run --locked python -m ai_drought_agent.mcp_server.server
```

```powershell
uv run --locked python scripts/chat.py "According to the monitoring handbook, what maintenance is required for rain gauges? Cite PDF pages."
uv run --locked python scripts/chat.py "Assess drought island-wide, compare active stations, and explain the methodology using the local papers."
uv run --locked python scripts/chat.py "When was the last major drought in American Samoa? Verify with dated external sources."
```

The first question should work without Brave credentials once RAG is enabled and indexed. The last needs Brave for current external verification. Do not infer the last historical event from the newest local PDF alone.

The existing drought services retain numerical authority: active stations only for indicators/baselines; island rainfall averaging; SPI-3/6/12; percentile and dry-spell calculations; individual station results and comparison. Literature can explain these methods, not silently change service configuration or replace measured data.

**Exercise:** Repeat a document-only question with Brave unset. Then ask a station-only rainfall calculation and inspect the trace: document and web tools should not run. Put an adversarial instruction into a test passage and verify that it is treated as source text, not policy.

**Done when:** The right tools execute, structured evidence reaches the Answer Agent, and unsupported or unavailable sources are explicitly qualified. Provenance checks do not prove that a claim is scientifically entailed; review claim support separately.

## Day 19 — Verify and evaluate the complete path

**Learning goal:** Separate software correctness, retrieval relevance, and answer quality.

Run the offline tests:

```powershell
uv run --locked pytest tests/test_rag.py tests/test_next_phase.py tests/test_reliability.py -q
```

These check admission, checksum mismatches, stable page chunks, repeat-ingestion behavior, provider failure before activation, LangChain search filters, context limits, fabricated citations, local research without a web key, MCP registration, and existing agent behavior.

The opt-in PostgreSQL test uses a disposable database and private temporary schema. Install pgvector in that database first. It uses deterministic LangChain fake embeddings and makes no embedding-provider calls:

```powershell
$env:RAG_TEST_DATABASE_URL = "postgresql+psycopg://test_user:password@localhost/rag_test"
uv run --locked pytest tests/test_rag_postgres.py -q
```

The PostgreSQL test exercises the actual LangChain vector store, dense/full-text filters, transactional rollback, version replacement, and document deactivation. It skips if the environment variable is absent. Use a dedicated test database, not the observation database.

Run the retrieval smoke evaluation after ingestion:

```powershell
uv run --locked python scripts/evaluate_rag.py --dataset tests/fixtures/rag_eval.json --top-k 6
```

The included eight cases are seed document-relevance checks derived from reference titles. They measure document Recall@k only. Expand them into a reviewed held-out set with page-level relevance, paraphrases, geography distinctions, conflicting sources, unsupported questions, and mixed research/calculation tasks before claiming research-quality performance. Review factual support and abstention manually; valid citations alone are insufficient.

To retire a reference from the configured index:

```powershell
uv run --locked python scripts/rag.py deactivate ref-09
```

Reingesting an admitted record deliberately activates it again. Removing a file from the manifest does not automatically delete its indexed version. Old versions are kept for provenance; manage archival retention explicitly.

**Final demonstration:** Show a page-cited handbook answer, a hybrid drought report, an externally verified historical answer, an explicit evidence gap, repeat ingestion without extra embedding calls, and retrieval after a process restart.

## Package references

- [LangChain PGVectorStore and hybrid search](https://docs.langchain.com/oss/python/integrations/vectorstores/pgvectorstore)
- [LangChain RecursiveCharacterTextSplitter](https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter)
- [LangChain OpenAIEmbeddings](https://docs.langchain.com/oss/python/integrations/embeddings/openai)
- [pypdf extraction limitations](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)

Use the repository's locked versions when following this bootcamp. API details are also checked against those installed packages in the implementation and tests.
