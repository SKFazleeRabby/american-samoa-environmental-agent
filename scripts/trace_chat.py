"""Run the real chat workflow with an opt-in local trace of tool inputs/results.

Trace files contain observation data. They omit model reasoning and credentials.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.agents.routers.router_agent import RouterAgent
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.graph.activity import ToolActivityMiddleware, stream_graph_activity
from ai_drought_agent.app.graph.workflow import graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('question')
    parser.add_argument('--output', type=Path, default=Path('.tmp/chat-trace.jsonl'))
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('w', encoding='utf-8') as trace:
        def emit(kind, **fields):
            entry = {'time': datetime.now(timezone.utc).isoformat(), 'kind': kind, **fields}
            line = json.dumps(entry, ensure_ascii=False, default=str)
            trace.write(line + '\n')
            trace.flush()
            print(line, flush=True)

        original_route = RouterAgent.route
        original_explore = ExploreAgent.invoke
        original_tool = ToolActivityMiddleware.wrap_tool_call

        def route(self, message):
            result = original_route(self, message)
            emit('route', decision=result.model_dump())
            return result

        def tool(self, request, handler):
            emit('tool_call', call=request.tool_call)
            def capture(req):
                result = handler(req)
                emit('tool_result', name=req.tool_call['name'],
                     status=getattr(result, 'status', None), content=getattr(result, 'content', str(result)))
                return result
            return original_tool(self, request, capture)

        def explore(self, messages, **kwargs):
            result = original_explore(self, messages, **kwargs)
            if result.get('observation_result') is not None:
                emit('observation_result', result=result['observation_result'])
            if result.get('availability_result') is not None:
                emit('availability_result', result=result['availability_result'])
            emit('explorer_answer', content=result['messages'][-1].text)
            return result

        emit('configuration', low_model=settings.low_model, router_effort=settings.router_effort,
             explore_effort=settings.explore_effort,
             low_provider=settings.low_model_provider or settings.model_provider)
        config = {'configurable': {'thread_id': f'trace-{uuid4()}'}}
        with patch.object(RouterAgent, 'route', route), patch.object(ExploreAgent, 'invoke', explore), \
             patch.object(ToolActivityMiddleware, 'wrap_tool_call', tool):
            try:
                for event in stream_graph_activity(graph, {'messages': [{'role': 'user', 'content': args.question}]}, config):
                    emit('activity', **event)
            except Exception as exc:
                emit('workflow_error', error_type=type(exc).__name__)
                raise
        emit('completed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
