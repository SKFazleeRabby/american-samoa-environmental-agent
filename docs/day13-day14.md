# Day 13 validation and Day 14 streaming

## Day 13

```powershell
uv run --locked python scripts/day13_validate_test.py
uv run --locked python scripts/day13_interrupt_demo.py
```

The validator checks observation values, timestamps, station and variable codes, units, flags, and drought metric ranges where those fields apply. Standalone plots are checked against the prepared observation data, including gaps. If a generated plot changes the data or fails to build, the agent rebuilds that chart from the same values.

The Analytics Agent's judge checks whether the narrative answers the question, uses the right evidence, and communicates uncertainty. It receives bounded evidence excerpts and can revise the summary or detailed narrative. The report tables and chart values are produced independently.

The interrupt demo pauses and resumes a checkpointed graph, then demonstrates approval for a simulated export tool. Read-only queries run without approval.

## Day 14

```powershell
uv run --locked python scripts/day14_stream_graph.py
uv run --locked python scripts/day14_stream_graph.py --interactive
```

The default question is “What variables are available?” Start the MCP server first for analytical or visualization questions. The terminal shows activity, registered tool names, completion events, and message and character counts after each turn. Interactive mode reuses one session in the process. A new process starts with empty in-memory history.

Explore uses LangChain summarization for older context, and Analytics uses Deep Agents’ built-in summarization, filesystem context, and isolated research subagent. Model-facing observation queries return a bounded sample with a truncation notice. Use a shorter period or database summaries when complete-period statistics are needed. The final report remains separate from the activity stream.

The terminal also prints `Applying skill …` when a packaged role skill is validated and included in the agent instructions. Explorer, analysis, visualization, conversational, and research skills live under `src/ai_drought_agent/skills/`. The drought-assessment skill is also available in the Deep Agent's state filesystem.

Station rankings use the analysis route. `compare_station_rainfall` reads all requested stations in one database query and compares complete local-day totals. `get_observation_samples` fetches bounded previews across stations in one query. Coverage questions use `get_data_availability`, and the Explorer delegates yearly coverage figures through `visualize_availability`.

Async analytical and visualization invocations own their model HTTP transports. Those transports close before the invocation's event loop exits, allowing repeated turns in the synchronous terminal graph.

Historical-event questions such as “When was the last major drought?” use the research route and web search. Dataset calculations and station comparisons use analysis. Mixed requests can enable the research subagent alongside analysis. Web research needs `BRAVE_SEARCH_API_KEY`. Local-document research uses `rag_required` independently of web credentials. The [RAG bootcamp](rag-bootcamp.md) includes the LangChain ingestion, PostgreSQL hybrid retrieval, MCP tools, and citation implementation; run its explicit setup and ingestion commands before enabling `RAG_ENABLED`.

Analytics always applies the analysis skill. It applies drought-assessment only when `drought_required` is true. The research skill is announced when research actually runs. Drought indicator tools enforce active station selection for the area and station calculations and their baselines. Inactive records can be retrieved separately for labeled historical observations.
