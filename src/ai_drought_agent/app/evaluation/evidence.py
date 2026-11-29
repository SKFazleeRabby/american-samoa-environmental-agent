"""Opt-in evidence capture for offline grading, separate from content-free telemetry."""
import json
from pathlib import Path
from threading import RLock

from langchain_core.callbacks import BaseCallbackHandler

NON_EVIDENCE_TOOLS = {'create_visualizations', 'task', 'read_file', 'write_file',
                      'edit_file', 'ls', 'glob', 'grep', 'write_todos'}


class EvidenceCallback(BaseCallbackHandler):
    run_inline = True

    def __init__(self, path):
        self.path = Path(path)
        self.names = {}
        self.lock = RLock()

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        self.names[str(run_id)] = (serialized or {}).get('name') or kwargs.get('name', 'unknown')

    def record(self, name, output, transport='langchain'):
        # Structured answer submission is model output, never independent evidence.
        if name.endswith(('Answer', 'Draft', 'Plan')) or name in NON_EVIDENCE_TOOLS:
            return
        status = getattr(output, 'status', None)
        if hasattr(output, 'content'):
            output = output.content
        if hasattr(output, 'model_dump'):
            output = output.model_dump(mode='json')
        event = {'tool': name, 'transport': transport, 'status': status, 'output': output}
        with self.lock, self.path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False, default=str) + '\n')

    def on_tool_end(self, output, *, run_id, **kwargs):
        self.record(self.names.pop(str(run_id), 'unknown'), output)

    def capture_direct_visualization_tools(self):
        # This hook lives only in the isolated evaluation worker process.
        from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent
        original = VisualizationAgent._call
        callback = self

        async def captured(agent, name, **arguments):
            result = await original(agent, name, **arguments)
            callback.record(name, result, 'mcp_direct')
            return result

        VisualizationAgent._call = captured
