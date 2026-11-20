# Day 12 drought analysis

Run the service smoke test and start the MCP server in the repository root.

```powershell
uv run --locked python scripts/day12_service_test.py
uv run --locked python -m ai_drought_agent.mcp_server.server
```

In a second terminal, with the database and model configured in `.env`, try a local question.

```powershell
uv run --locked python scripts/deep_agents_chat.py "Does NSTU show evidence of unusually dry conditions over the last 90 days?"
```

The tool trace shows the agent's calls. These MCP tools read precipitation directly by station code or alias.

| Tool | Inputs | Results |
| --- | --- | --- |
| `calculate_spi` | `station_code`, optional `ending_month` (`YYYY-MM`, defaults to the latest completed local month) | SPI-3, SPI-6, and SPI-12, each with rainfall, reference coverage, and an SPI-based USDM category |
| `get_longest_dry_spell` | `station_code`, `start_date`, `end_date`, optional `threshold_mm` (default 1 mm) | Longest confirmed run below the threshold, its dates, and the number of missing days |
| `compare_historical_rainfall` | `station_code`, `start_date`, `end_date` | Observed rainfall, historical mean, percent of normal, empirical percentile, and reference sample size |
| `calculate_area_drought` | Optional `station_codes`, `ending_month`, paired `start_date` and `end_date`, `threshold_mm`, and `include_station_comparison` | Area SPI-3, SPI-6, SPI-12, dry spell, and historical rainfall percentile. With station comparison enabled, includes individual assessments, side-by-side metrics including rainfall percentile, and stations with the most severe values for each metric. |

The area tool defaults to all stations with stored daily rainfall. For a named island, supply its verified station list. The tool gives each included station equal weight in the daily rainfall average and uses the same set for the reporting and historical periods. If any station is missing on a day, the area series has a gap on that date. By default the dry spell and historical comparison cover the same months as SPI-3.

The Analytics Agent starts drought requests with the area assessment, followed by individual station results and a comparison over the same periods. `AnalyticsAgent.ainvoke` returns an `AnalysisAnswer` in `structured_response`. The Visualization Agent returns a `VisualizationAnswer` for standalone station plots. Both keep the underlying data structured.

The Answer Agent accepts either result, another Pydantic model, or JSON data. It produces a `ChatAnswer` with readable text and separate Plotly figures. The routed graph exposes the original result in `analysis_answer` or `visualization_answer`, and the presentation in `chat_answer`. The terminal renders the text and links to interactive Plotly HTML files when figures are available.

Report dates are local and inclusive. The tools read stored daily precipitation totals with recorded local dates. Missing, invalid, or conflicting records leave gaps. SPI fits a two-parameter gamma distribution to positive rainfall totals for each accumulation length and calendar ending month, adjusts for measured zero totals, and transforms the resulting probability to a standard-normal score. The fixed 1991–2020 reference period must supply 30 complete windows for each SPI result. The rainfall comparison matches full calendar months or equal-length daily windows ending on the same calendar date, and calculates its reference mean from the available complete station records.

The simpler `calculate_percent_of_normal`, `calculate_percentile`, and `calculate_longest_dry_run` tools accept data supplied by the caller.

To try external historical research, set `BRAVE_SEARCH_API_KEY` in `.env` and run a hybrid question. The researcher uses the model selected by `RESEARCH_EFFORT`.

```powershell
uv run --locked python scripts/deep_agents_chat.py "How does the current dry period compare with a documented historical drought in American Samoa?"
```

Check the trace for `task (researcher)` and the answer for source links and project observation coverage. A finding of unusually dry conditions requires a measured, comparable baseline. Cite the dated U.S. Drought Monitor assessment for the official designation.
