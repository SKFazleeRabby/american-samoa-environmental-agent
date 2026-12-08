# Deterministic references for the 75 numerical and chart questions

`scripts/generate_reference_answers.py` covers Q26–Q100 from the existing question
bank: 25 Analytics, 25 Drought and 25 Visualization cases. It reads PostgreSQL and
uses Python, Pandas, SciPy and Plotly. It never invokes an agent, MCP, Ollama,
Jetstream, or an LLM. Live progress bars show snapshot rows read and cases saved.

```powershell
uv run python scripts/generate_reference_answers.py --as-of 2026-11-29 --output outputs/reference-answers/reference-new-run
```

The output directory must be new. PostgreSQL is read in a read-only repeatable-read
transaction. The script writes an immutable input snapshot, one JSON and readable
text answer per question, `reference-answers.csv`, `agent-prompts.csv`, and a
`manifest.json` containing source checksums, normalization diagnostics and counts.
The 25 visualization cases additionally save Plotly JSON, offline HTML and the
exact plotted data as CSV under `artifacts/`. The shared `plotly.min.js` is kept
beside the HTML files; keep that directory together when copying it.

Replay the retained complete baseline without contacting PostgreSQL:

```powershell
uv run python scripts/generate_reference_answers.py --as-of 2026-11-29 --snapshot outputs/reference-answers/reference-2026-11-29-complete/snapshot --output outputs/reference-answers/reference-replay
```

Snapshot date and file checksums are checked on replay. `--ids 26 52 76` runs a
subset for inspection. The curated plan is `configs/reference-cases-v1.json`;
changed question text or incomplete/duplicate case IDs fail validation rather than
silently applying the wrong calculation.

## Dates and benchmark scenarios

`--as-of` means midnight at the start of that date in `Pacific/Pago_Pago`.
Observations on or after it are excluded. General reporting uses completed local
days. “This week” means Monday through yesterday; “last week” means the previous
complete Monday–Sunday calendar week. An October request uses the most recent
completed October. “Usually” uses the previous five complete calendar years.
These choices resolve ambiguous requests for this benchmark; they are not the
only valid interpretations of the original questions.

Drought uses the last Tuesday whose 12:00 UTC cutoff has passed, with observations
through the preceding Monday. At midnight Pago Pago on Tuesday, that Tuesday's
cutoff has not passed. SPI-3/6/12 and matched percentiles use the same cutoff and
calendar-month rolling windows. The assessment date and all periods are saved.

The generated `agent-prompts.csv` supplies these explicit scenarios and chart
contexts to the agent. Use it for a future matching answer run. Earlier agent
answers that used other dates, station pools or chart contexts cannot be treated
as incorrect merely because they differ from these references.

## Numerical and coverage rules

- Honor configured `ANALYSIS_EXCLUDED_STATIONS`. Current analyses use eligible
  active weather stations. Eligible inactive records remain in the snapshot for
  explicit history inspection, but do not enter current island calculations.
- Use finite, QC-recorded daily observations with a local date. Convert rainfall
  to mm and recognized Fahrenheit temperatures to Celsius. Reject unknown rainfall
  units. Omit conflicting duplicate station/variable/day values rather than sum
  duplicates. Omit negative rainfall and report that count. Other exploratory
  anomaly flags are not proof that a reading is wrong.
- Retain partial daily readings for available-data totals and means; retain their
  completeness percentages in the snapshot. Exclude partial days from confirmed
  dry runs. Recorded-day coverage and intraday completeness are different measures.
- Missing rainfall is null, never a measured zero. Coverage counts use the same
  explicit dates. Comparable rainfall-total rankings require complete nonpartial
  periods; other available totals remain visible with their coverage.
- Island rainfall is the equal-weight mean of available eligible station values
  on each local day. Period accumulation sums those daily means; it is not a sum
  across stations. Changing station membership can affect comparisons.
- Confirmed dry days have rainfall below 1 mm. Missing/partial days break the
  confirmed run, but do not prove rain occurred.
- Fit provisional available-data SPI using matched 1991–2020 available-day means,
  a zero-adjusted two-parameter gamma distribution, and a normal transform.
  Require at least two distinct positive baseline samples; 30 baseline years
  remain recommended. Degenerate/missing fits remain null. Empirical percentile
  uses the fraction of baseline scores at or below the current score. SPI and
  percentile categories are saved separately and are not official USDM statuses.
- Correlations use same-station/common-local-day pairs. Lag association does not
  prove a causal soil response or stream response. Daily mean temperature ranges
  cannot establish nighttime cooling.

The calculator independently implements these formulas instead of calling the
agent's production scientific services. Agreement is useful for numerical testing,
but does not independently establish that the declared scientific policy is the
best method for every use case.

## Interpreting the saved answers

There are 69 calculation/chart cases and six requirement-based cases:

| Questions | Reference status | Reason |
| --- | --- | --- |
| 40 | `requires_subdaily_data` | Nighttime cooling requires within-day temperatures and scope. |
| 44, 61, 68 | `requires_context` | Missing user average, supplied SPI values, or historical station/period selection. |
| 71, 75 | `requires_expert_review` | Crop impacts and issuing warnings need evidence and decisions beyond rainfall arithmetic. |

Every question gets a saved answer record. `computed` means the operation ran;
individual statistics can still be unavailable when the source data are absent.
Their nulls and coverage are part of the reference, not calculation failures.
`calculation_error` is a software/data-processing failure and makes the CLI exit
with code 1. All such errors must be resolved before using a completed reference set.

Some calculation cases also require human interpretation. Their plan marks
`numeric_evidence_and_manual_interpretation`; numerical agreement alone cannot
score their explanations. The outputs are **not human-reviewed gold answers**.
Review the scenarios, units, methods and representative calculations before
reporting factual accuracy. No accuracy evaluation is run by this generator.

## Saved-answer smoke evaluation

`scripts/evaluate_reference_smoke.py` grades at most ten saved answers with local
Ollama and local embeddings. It never generates agent answers or continues to the
remaining questions automatically. For example:

```powershell
uv run python scripts/evaluate_reference_smoke.py --answers outputs/system-tests/run-2026-11-27/answers.csv --references outputs/reference-answers/reference-2026-11-29-complete --output outputs/system-tests/my-smoke
```

The default sample is Q26, Q27, Q44, Q52, Q61, Q67, Q76, Q82, Q94 and Q100.
It uses `gpt-oss:20b-eval-32k`, low reasoning effort, one worker and no automatic
judge retries. Reverse questions see only the answer. The review separately scores
appropriateness, captured-evidence support and applicable reference criteria.
Full evidence is omitted with an explicit N/A when it exceeds the context budget;
it is never silently truncated. This combined low-reasoning review differs from
the older evaluator and its scores should not be compared directly.

Older saved answers did not receive the new explicit scenarios or frozen snapshot.
Numeric historical accuracy is therefore N/A unless comparable inputs are verified.
Q44/Q61 clarification behavior and Q67 application dry-day policy can be checked
without a matching measurement snapshot. Their criterion satisfaction is reported
as **reference correctness**, not numerical accuracy of the whole system. Q27 may
also show conditional agreement on reported numbers for its matching period; this
does not prove full-network ranking or historical snapshot identity.

The evaluator records obvious chart-placeholder errors and a returned Afono chart
after an explicit request to hide Afono as separate audit findings. These do not
silently replace the LLM scores. Review `report.md`, `results.csv` and the individual
claim/criterion verdicts before approving more evaluation.

## Aligning references to an existing agent run

```powershell
uv run python scripts/align_reference_answers.py --answers outputs/system-tests/run-2026-11-27/answers.csv --references outputs/reference-answers/reference-2026-11-29-complete --output outputs/reference-answers/my-date-aligned-run
```

This replays the frozen inputs without model calls or database queries. It recovers
per-station date bounds from saved tool results, chart metadata and explicitly
labelled answer ranges. It does not use first/last observed dates as query bounds,
or copy the agent's numeric answers into the reference. Dates without captured
parameters remain unavailable. Each answer's saved Pago Pago run date provides an
exclusive completed-day data cutoff, rather than today's date.

`station-date-ranges.csv` preserves inclusive local dates, original exclusive
timestamp endpoints, station codes and recovery provenance. Original offsets such
as +13:00 remain visible in `timezone-audit.json`. Query reproduction does not
endorse using an incorrect timezone, future period, or a station the user asked to
exclude. Available station results can be partial when an old query includes an
excluded station; an area aggregate requiring that station is not silently changed.

The output has 75 JSON/text records, a reference CSV, a status report, and data/HTML
references for successfully recovered chart scopes. It is a parameter-aligned
supplement to the original scenario references, not proof that the historical
database snapshot or scientific policy was identical. In particular, older
complete-window SPI is flagged separately from the current available-day policy.
