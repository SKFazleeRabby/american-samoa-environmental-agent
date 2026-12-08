# Analyst progress, streaming and evidence

The Analyst uses `POST /api/v1/chat/stream` with the same `message` and optional
`conversation_id` as the existing JSON endpoint. The original `/chat` endpoint
remains available. The streaming response is Server-Sent Events, read through
`fetch` because the request has a JSON body. Each `data:` frame is one JSON object.

Events are `started`, `progress`, `draft`, `evidence`, `charts`, `complete`, `error`,
and `heartbeat`. Authentication/session validation errors happen before streaming
headers. An error after the stream starts carries its status and safe retry
guidance in an `error` event. A dropped connection without `complete` is a failed
turn, not a successful partial answer. Proxy buffering is disabled and heartbeats
keep the connection open during slow provider calls.

Progress is an activity log from actual graph/tool execution, not private chain
of thought. Only known public stages and tool labels are exposed. Model planning,
router output, system prompts, ordinary tool arguments and provider reasoning
blocks are never streamed. Answer drafts contain only the public summary and
analysis fields of the registered report-output schemas, or the conversation
node's reply. Drafts are explicitly provisional while the report is validated and
reviewed. The final canonical answer replaces the draft. Charts may arrive while
the narrative review is running. There are no artificial typing delays and no
additional model call merely to stream text.

The chat displays a compact, collapsed Thinking disclosure with elapsed time and
the current public activity. Users can expand it to inspect completed steps. On
completion it becomes a collapsed duration summary above the answer. Evidence is
not rendered during generation, even if already received from the server; the
evidence panel appears only after the final answer and charts. The composer shows
a square Stop control while a response is running.

Only completed answers enter server conversation history and browser storage.
Drafts stay in transient UI state. Stopping a response cancels delivery; a running
provider call may finish before cancellation is observed. The session remains
locked until the producer exits. Concurrent conversations have separate bounded
event queues and evidence collectors. A slow or disconnected consumer cannot
grow an unbounded queue.

## Evidence and source provenance

Each answer can include a bounded structured `evidence` list:

- Data evidence contains the actual successful calculation/query tool result,
  selected station/variable/date/cadence fields, and a bounded preview. It is not
  fabricated from answer prose. Raw and calculated data remain distinguishable
  by the evidence title. Empty outcomes can be inspected too.
- Retrieved documents carry actual retrieved title, URL, indexed PDF page,
  document/chunk/version identifiers and an excerpt. Citation-verified records
  use the application's existing passage ledger to check the cited quote.
- Web evidence contains returned search-result URLs and snippets. These are
  explicitly search snippets, not claims of independently verified full pages.
  HTML snapshots and web results do not receive invented PDF page numbers.

The UI offers an expandable evidence panel and a JSON preview download. Direct
PDF URLs include a page fragment when a real indexed page is available. Non-PDF
URLs retain the exact source link and display page information separately.
Failed tool responses, filesystem/planning tools, credentials and arbitrary model
text are not evidence. Previews are limited to 50 rows, bounded depth/field sizes,
and 32,000 characters for tool datasets; truncation is disclosed. They are not a
complete-dataset export or proof that every retrieved source was cited.

Cited/quote-verified documents and calculation data appear first. Other retrieved
passages and uncited search results remain in a separate collapsed disclosure,
so a retrieval hit is not presented as evidence the final answer actually cited.
