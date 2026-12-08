# Completed project cleanup

The cleanup removed temporary `.tmp` traces, Python/pytest caches, the stale host frontend build, an old wheel build, and the redundant portable Node ZIP. Installed dependencies, `.env`, source data, gap-fill caches/checkpoints, reference documents, and the evaluation article remain intact.

The user approved the remaining deletion scope. The files and folders listed below have now been removed. Across both cleanup passes, 1,940 files were deleted and approximately 117.15 MiB reclaimed. All 19 protected runtime/project paths remained present.

## Legacy demonstrations and their tutorial notes

These are separate demonstrations rather than the application's supported CLI/API entry points:

- `scripts/day12_service_test.py`
- `scripts/day13_interrupt_demo.py`
- `scripts/day13_validate_test.py`
- `scripts/explore_agent_chat.py`
- `scripts/graph_chat.py`
- `scripts/graph_memory_chat.py`
- `scripts/mcp_chat.py`
- `scripts/stream_agent_chat.py`
- `scripts/visualization_service.py`
- `docs/day12.md`
- `docs/day13-day14.md`

**Keep** `scripts/chat.py`, `scripts/day14_stream_graph.py`, `scripts/analysis_output.py`, and `scripts/deep_agents_chat.py`. The interactive CLI and regression tests depend on them. Keep the ingestion, migration, tracing, visualization-verification, RAG, and evaluation utilities.

## Historical generated artifacts

These historical diagnostic files and old experiment outputs were removed. They were not required by the running API/frontend; the removed historical runs are no longer available locally:

- `outputs/rollback/` — old source copies and undo helpers
- `outputs/diagnostics/`
- `outputs/visualization-verification-20261206/`
- `outputs/rainfall-availability-heatmap.html`
- `outputs/article/qa/` — rendered article QA images; retain the DOCX and its build script
- `dashboard/preview.jpg`
- `dashboard/analyst-preview.jpg`
- `.rag/` diagnostics, benchmark scripts, screenshots, and old reports, **except** `.rag/ingestion-report.json`

Removed system-test runs:

- `outputs/system-tests/analytics-format-verification/`
- `outputs/system-tests/analytics-format-verification-ollama/`
- `outputs/system-tests/coverage-context-fix-2026-11-29/`
- `outputs/system-tests/default-workflow-ollama-grading/`
- `outputs/system-tests/ollama-20b-2026-11-28/`
- `outputs/system-tests/ollama-judge-smoke/`
- `outputs/system-tests/rainfall-diagnostic/`
- `outputs/system-tests/reference-smoke-10-2026-11-29/`
- `outputs/system-tests/reference-smoke-10-2026-11-29-date-aligned/`
- `outputs/system-tests/reference-smoke-10-2026-11-29-date-aligned-local/`
- `outputs/system-tests/reference-smoke-10-2026-11-29-v2/`
- `outputs/system-tests/run-2026-11-27-ollama-grading-2026-11-29/`
- `outputs/system-tests/smoke-results.csv`
- `outputs/system-tests/smoke-results.logs/`
- `outputs/system-tests/smoke-results.summary.json`

Retain `outputs/system-tests/my-50-run/`, which the evaluation article's build script reads, and `outputs/system-tests/run-2026-11-27/`, which the reference evaluation guide uses.

Removed older generated reference-answer sets:

- `outputs/reference-answers/reference-2026-11-29/`
- `outputs/reference-answers/reference-2026-11-29-date-aligned/`
- `outputs/reference-answers/reference-2026-11-29-date-aligned-complete/`
- `outputs/reference-answers/reference-2026-11-29-date-aligned-v2/`

Retained the `reference-2026-11-29-complete/` and `reference-2026-11-29-final/` baselines. Reference-guide examples now use the retained complete baseline.

## Protected runtime and project data

Do not remove `.git/`, `.env`, `.venv/`, `.tools/node/`, `dashboard/node_modules/`, `database/sources/`, `knowledge_base/`, or `outputs/ingestion/`. In particular, ingestion outputs include durable raw downloads and scan checkpoints; they are not disposable frontend caches. Docker database volumes are outside this cleanup.
