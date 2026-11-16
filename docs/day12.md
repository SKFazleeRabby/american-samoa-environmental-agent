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

Check the discovered MCP tools for `calculate_percent_of_normal`, `calculate_percentile`, and `calculate_longest_dry_run`. The tool trace shows which station, observation, and drought tools the model used, as well as any subagent delegation.

To try external historical research, set `BRAVE_SEARCH_API_KEY` in `.env` and run a hybrid question. The researcher uses the model selected by `RESEARCH_EFFORT`.

```powershell
uv run --locked python scripts/deep_agents_chat.py "How does the current dry period compare with a documented historical drought in American Samoa?"
```

Check the trace for `task (researcher)` and the answer for source links and project observation coverage. A finding of unusually dry conditions requires a measured, comparable baseline. Climatology and SPI are pending approval of the project methodology.
