from collections.abc import Iterator
from typing import TypedDict
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langgraph.config import get_stream_writer


class ActivityEvent(TypedDict):
    activity: str
    node: str
    namespace: tuple[str, ...]


def activity(name: str) -> None:
    get_stream_writer()({"activity": name})


def direct_tool_activity(name: str, phase: str = "start", call_id: str | None = None) -> str:
    """Expose direct MCP calls that do not pass through LangChain tool callbacks."""
    identifier = call_id or str(uuid4())
    try:
        writer = get_stream_writer()
    except RuntimeError:
        return identifier
    writer({"activity": "tool", "tool": name, "transport": "mcp_direct", "phase": phase, "call_id": identifier})
    return identifier


class ToolActivityMiddleware(AgentMiddleware):
    """Emit registered tool names without arguments, responses, or model messages."""

    def before_model(self, state, runtime):
        from langchain_core.messages import ToolMessage
        from ai_drought_agent.app.services.chat_evidence import DATA_TOOLS
        has_evidence = any(isinstance(message, ToolMessage) and message.name in DATA_TOOLS
                           for message in state.get('messages', []))
        runtime.stream_writer({'activity': 'interpret' if has_evidence else 'plan'})

    async def abefore_model(self, state, runtime):
        self.before_model(state, runtime)

    def wrap_tool_call(self, request, handler):
        from ai_drought_agent.app.services.chat_evidence import capture_tool_evidence
        if request.tool is not None:
            request.runtime.stream_writer({"activity": "tool", "tool": request.tool.name, 'phase': 'start'})
        try:
            result = handler(request)
            if request.tool is not None:
                capture_tool_evidence(request.tool.name, request.tool_call.get('args', {}), result, request.tool_call.get('id'))
            return result
        finally:
            if request.tool is not None:
                request.runtime.stream_writer({"activity": "tool", "tool": request.tool.name, 'phase': 'end'})

    async def awrap_tool_call(self, request, handler):
        from ai_drought_agent.app.services.chat_evidence import capture_tool_evidence
        if request.tool is not None:
            request.runtime.stream_writer({"activity": "tool", "tool": request.tool.name, 'phase': 'start'})
        try:
            result = await handler(request)
            if request.tool is not None:
                capture_tool_evidence(request.tool.name, request.tool_call.get('args', {}), result, request.tool_call.get('id'))
            return result
        finally:
            if request.tool is not None:
                request.runtime.stream_writer({"activity": "tool", "tool": request.tool.name, 'phase': 'end'})


def stream_graph_activity(graph, inputs: dict, config: dict) -> Iterator[ActivityEvent]:
    from ai_drought_agent.app.config.tracing import workflow_tracing

    session_id = config.get('configurable', {}).get('thread_id')
    with workflow_tracing('cli', session_id):
        yield from _stream_graph_activity(graph, inputs, config)


def _stream_graph_activity(graph, inputs: dict, config: dict) -> Iterator[ActivityEvent]:
    """Expose a sanitized activity trace from the outer graph and its subgraphs."""
    for namespace, mode, payload in graph.stream(
        inputs, config=config, stream_mode=["custom", "updates"], subgraphs=True,
    ):
        node_path = tuple(part.partition(":")[0] for part in namespace)
        if mode == "custom" and isinstance(payload, dict):
            name = payload.get("activity")
            if name in ("tool", "skill"):
                if payload.get("phase", "start") != "start":
                    continue
                tool = payload.get(name)
                if isinstance(tool, str) and tool.replace("-", "_").isidentifier():
                    yield {"activity": name, "node": tool, "namespace": node_path}
            elif isinstance(name, str) and name in {
                "understand", "explore", "analyze", "research", "visualize", "validate", "answer", "conversation",
            }:
                yield {"activity": name, "node": "", "namespace": node_path}
        elif mode == "updates" and isinstance(payload, dict):
            for node in payload:
                if not node.startswith("__"):
                    yield {"activity": "complete", "node": node, "namespace": node_path}
