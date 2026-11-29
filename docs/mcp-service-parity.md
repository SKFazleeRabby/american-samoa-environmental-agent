# MCP service parity

The host listener on localhost port 8001 was a standalone Python process
started November 17, 2026. It retained an older 16-tool registry after source
updates. Docker had its own MCP service on the internal Compose network.
Host-run scripts therefore reached a different server from the dashboard API.

The current MCP registry has 23 tools, including seven missing from that old
process: `compare_station_rainfall`, `get_data_availability`,
`get_observation_sample`, `get_observation_samples`, `search_documents`,
`get_document_metadata`, and `get_document_passage`.

Compose now publishes its MCP service on **127.0.0.1:8001**. The API continues
using `http://mcp:8001/mcp`; host-run scripts use `http://localhost:8001/mcp`.
Both addresses reach the same service. The verified stale host process and
its launcher were stopped. Do not run a separate host MCP process alongside
Compose. For a different host port, set `MCP_PORT` and change the host
`MCP_SERVER_URL` to match.

The Docker health check lists tools and requires the current retrieval,
availability, sample, comparison and drought capabilities. A stale process with
an open port fails readiness. Its schema fingerprint includes tool names,
descriptions and input/output contracts; matching counts alone are insufficient.

Validation on November 28, 2026:

- Host and API-container checks each returned 23 tools and the same fingerprint:
  `24e473da97c1d45a15f5d28fa18fd27270d0be0ecb7ca3a5413db9b8fb3d1e87`.
- Real `get_data_availability` and `get_observation_sample` calls returned stored
  Aasu precipitation data through the repaired host endpoint.
- Twenty offline infrastructure/workflow tests passed. One separate existing
  live model smoke test failed with Jetstream HTTP 429; tool registry and
  database checks do not depend on that model call.
- All three deployed model tiers remain `gpt-oss-120b`.

Run `python -m ai_drought_agent.mcp_server.health` on the host and
`docker compose exec -T api python -m ai_drought_agent.mcp_server.health --url http://mcp:8001/mcp`
inside the API environment to compare contracts. Rebuild changes with
`docker compose up -d --build`.
