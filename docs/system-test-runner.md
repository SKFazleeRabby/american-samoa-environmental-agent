# Batch system tests

Run `scripts/run_system_tests.py` from the repository root to send CSV questions through the existing routed LangGraph workflow. It preserves every source column and appends the conversational answer and telemetry in a new CSV. It does not modify the input or grade answer correctness: `status=ok` means the workflow returned an answer.

## Setup and commands

Use the project's installed dependencies and configured `.env` (database, model provider, credentials). Start the MCP server in a separate terminal for analysis and visualization tools:

```powershell
uv run python -m ai_drought_agent.mcp_server.server
```

Check question selection without any model calls or output files:

```powershell
uv run python scripts/run_system_tests.py --dry-run
```

Start with three questions, then resume to run the remaining questions:

```powershell
uv run python scripts/run_system_tests.py --limit 3
uv run python scripts/run_system_tests.py --resume
```

For a fresh run of all 200 questions:

```powershell
uv run python scripts/run_system_tests.py
```

The default input is `system-test-questions-200.csv`. The default output is `outputs/system-tests/system-test-results.csv`. An existing output requires `--resume`, `--overwrite`, or a different output path. Overwriting starts fresh but preserves earlier trace directories. Run only one process against a given output CSV at a time.

Other examples:

```powershell
uv run python scripts/run_system_tests.py --ids 2 101 --output outputs/system-tests/two-questions.csv
uv run python scripts/run_system_tests.py --category Drought --timeout 600 --output outputs/system-tests/drought.csv
uv run python scripts/run_system_tests.py other-questions.csv --question-column question --output outputs/system-tests/other.csv
```

Categories match exactly; repeat `--category` to select more than one. `--limit` limits new/retried questions in this invocation. All source rows remain in the output, with unrun rows marked `pending`.

Each question has a separate graph session by default. To exercise follow-ups, use `--context category --history-turns 3`; this replays up to three earlier successful question/answer pairs from the same category in source order. It does not restore tool messages or checkpoints. Use a deliberately ordered question bank for coherent follow-up tests. `context_row_numbers` records the history used.

## Results and logs

The CSV includes:

| Columns | Meaning |
| --- | --- |
| `answer` | Final conversational answer, including multiline Markdown |
| `status`, `error`, `actual_route` | Completion status, failure details, selected route |
| `llm_calls`, `llm_calls_succeeded`, `llm_calls_failed`, `llm_calls_incomplete` | Observed LangChain model invocations, including routing and answer formatting |
| `input_tokens`, `output_tokens`, `total_tokens`, `usage_status` | Provider-reported token totals; partial totals contain only reported usage |
| `cached_input_tokens`, `cache_creation_tokens`, `reasoning_output_tokens` | Usage details when the provider reports them |
| `estimated_cost_usd`, `known_cost_usd`, `cost_status` | Full estimate if available, otherwise known priced subtotal and incomplete status |
| `tools_used`, `tool_calls`, `tool_counts`, `tool_failures` | Tool names, invocations, counts by name, failures |
| `skills_used`, `nodes_visited`, `llm_details` | Skills, workflow nodes, per-call model IDs, usage and cost details |
| `attempts`, `elapsed_seconds`, `trace_directory`, `response_json_path` | Retry count, cumulative elapsed time, detailed result locations |

List and dictionary columns contain JSON. The CSV uses UTF-8 with a BOM and properly quotes commas, quotes, and newlines for spreadsheet programs.

Alongside `system-test-results.csv`, the runner writes:

- `system-test-results.summary.json`: aggregate status counts, calls, tokens and costs.
- `system-test-results.logs/row-000001/attempt-001/events.jsonl`: incremental model/tool lifecycle and usage events.
- Each attempt's `response.json`: conversational answer and structured analysis/research/visualization schemas when available, including figure data.
- Each attempt's `worker.log`: captured application output for troubleshooting.

LangChain callbacks record tool invocations. Explicit instrumentation also records the visualization agent's direct MCP calls, which bypass LangChain tools. Custom activity notifications are deduplicated against callbacks. Event traces omit prompts, tool arguments and tool results; answers and application logs can contain queried data, so handle the output folder accordingly.

## Cost estimates

Prices are deployment-specific. Copy `configs/evaluation-prices.example.json`, replace `YOUR_MODEL_ID` with exact model IDs from `llm_details`, and fill in USD rates **per million tokens**:

```powershell
Copy-Item configs/evaluation-prices.example.json configs/evaluation-prices.local.json
uv run python scripts/run_system_tests.py --prices configs/evaluation-prices.local.json
```

Add entries for every model used by the workflow. Actual response model IDs take precedence; requested model IDs are a fallback for aliases. A `null` or omitted rate means unknown; use `0` only when that token category is actually free. Without prices, token and call tracking still works and the full cost field stays blank.

For each invocation:

```text
cost = ((input_tokens - cached_input_tokens - cache_creation_tokens) * input_rate
        + cached_input_tokens * cached_input_rate
        + cache_creation_tokens * cache_creation_rate
        + output_tokens * output_rate) / 1,000,000
```

Cached/created input is already included in standardized input totals. Reasoning tokens are already included in output totals and are not added again. Missing usage or required rates makes the full estimate unavailable. `known_cost_usd` is only a subtotal, not a substitute for the missing total.

You can fill in or change prices after running without making further agent calls:

```powershell
uv run python scripts/run_system_tests.py --resume --reprice-only --prices configs/evaluation-prices.local.json
```

Estimates cover observed LangChain model invocations only. Embeddings, search/API fees, model calls within other services, and unreported provider-internal retries are excluded. This is usage accounting, not a billing invoice. Token semantics follow [LangChain UsageMetadata](https://reference.langchain.com/python/langchain-core/messages/ai/UsageMetadata).

## Failures and resuming

Results are checkpointed atomically after each question. Errors do not stop later questions. Ctrl+C stops the current worker and saves its interrupted status. `--resume` skips successful rows and retries unfinished/failed rows. Input row fingerprints prevent accidentally resuming against a changed question bank. Keep the trace directories with the CSV: retry usage and cost are cumulative across all attempts, including failures.

Each question runs in a separate process with a hard local timeout of 300 seconds by default (`--timeout` changes it). A stopped client cannot guarantee cancellation of work already submitted to an external provider or MCP server. Such unreported usage is not inferred. If the parent process itself crashes before checkpointing a completed answer, resuming can retry that row; the earlier attempt trace remains included in accounting.

Exit codes: `0` for successful selected work, `1` when selected rows failed/timed out, `2` for CLI/configuration errors, and `130` for interruption. Use `--help` for all options.

## Answer quality evaluation

To keep generation on the configured agent workflow while grading with local Ollama,
install `gpt-oss:20b` with `ollama pull gpt-oss:20b`, then run the evaluator separately:

```powershell
uv run python scripts/evaluate_system_answers.py outputs/system-tests/your-run --judge-provider ollama --judge-model gpt-oss:20b --workers 1
```

This selects only the grading model. It does not change `.env`, the agent model,
MCP services, or the configured relevance embedding model. Use a fresh result
directory to keep historical scores intact. Judge identities differ, so compare
improvements using the same grading model.

For an evaluation run, set `EVALUATION_CAPTURE_EVIDENCE=1` before running the questions.
Each isolated worker then saves `evidence.jsonl` alongside its response. This is separate
from the content-free telemetry: it contains actual tool results and can contain queried
data. Tool arguments, credentials and model prompts are not captured by this hook.
Structured answer submissions and model-generated figures are excluded as evidence.

After all 200 questions finish:

```powershell
uv run python scripts/evaluate_system_answers.py outputs/system-tests/your-run
```

The directory can contain `answers.csv` from one runner, or disjoint
`answers-part1.csv`, `answers-part2.csv`, etc. from multiple runners using `--ids`.
The evaluator refuses unfinished runs or duplicate completed question IDs and merges
the disjoint results in question order. Use `--expected-count` for a smaller test set.
Existing successful grades are reused; failed judge calls are retried on rerun.

Outputs are `evaluated-answers.csv`, `evaluation-summary.json`,
`evaluation-report.md`, and per-question `grading/<id>.json` with extracted claims,
judge verdicts and reasons. Judge usage is recorded separately in `.events.jsonl` files.
Generation failures remain in the report and completion-rate denominator; missing
quality measurements remain null with explicit scored-answer counts.

The local evaluator implements RAGAS-style answer relevancy (three reverse questions,
mean embedding cosine, zero for noncommittal answers) and faithfulness (supported atomic
claims divided by extracted factual claims), plus an explicit 0â€“4 response
appropriateness rubric normalized to 0â€“1. It uses the configured high-tier chat model
at temperature zero and the configured embedding model. This is a local implementation,
not the Ragas package or a human factual-accuracy benchmark. A judge from the same model
family can share the agent's biases. Faithfulness is unavailable without captured
evidence, for claim-free replies, or if evidence exceeds the declared judge budget;
evidence is never silently truncated. Noncommittal but appropriate clarifications and
refusals may receive low reverse-question relevance.

Quoted local-document citations are also checked against the passages actually
returned during that question. This tests quote integrity rather than completeness
of citation coverage. Without reviewed reference answers or relevance judgments,
answer correctness, retrieval recall/MRR/nDCG, BLEU and ROUGE are reported as unavailable.

Definitions: [faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/)
and [response relevancy](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/answer_relevance/).
