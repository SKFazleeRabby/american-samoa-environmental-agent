"""Public progress and answer-field streaming; never forward raw model events."""
import re
from langchain_core.messages import AIMessageChunk
from langchain_core.utils.json import parse_partial_json

from ai_drought_agent.app.services.chat_evidence import DATA_TOOLS


STAGES = {
    'understand': 'Understanding your request', 'explore': 'Checking recorded data',
    'analyze': 'Analyzing the selected observations', 'research': 'Retrieving reference sources',
    'visualize': 'Preparing the visualization', 'validate': 'Checking the results and charts',
    'answer': 'Preparing the final answer', 'conversation': 'Writing a reply',
    'review': 'Reviewing the explanation against the evidence',
    'plan': 'Preparing the next analysis step', 'interpret': 'Working with the retrieved evidence',
}
TOOLS = {**DATA_TOOLS, 'station_resolver': 'Resolving station names', 'list_stations': 'Checking the station catalog',
         'list_variables': 'Checking available variables', 'search_documents': 'Searching reference documents',
         'get_document_passage': 'Reading a referenced passage', 'get_document_metadata': 'Checking document metadata',
         'web_search_tool': 'Searching public sources'}
TOOLS.update(compare_station_rainfall='Comparing rainfall totals and coverage',
             get_observations='Retrieving recorded observations', get_data_availability='Checking recorded data availability')


def public_activity(payload):
    if not isinstance(payload, dict):
        return None
    activity = payload.get('activity')
    if activity in STAGES:
        return {'type': 'progress', 'label': STAGES[activity], 'stage': activity, 'status': 'running'}
    if activity == 'tool' and payload.get('tool') in TOOLS:
        name = payload['tool']
        return {'type': 'progress', 'label': TOOLS[name], 'stage': name,
                'status': 'complete' if payload.get('phase') == 'end' else 'running'}
    if activity == 'skill' and payload.get('skill') in {'analysis', 'explorer', 'research', 'visualization', 'drought-assessment'}:
        return {'type': 'progress', 'stage': 'skill', 'label': 'Applied ' + payload['skill'].replace('-', ' ') + ' instructions', 'status': 'complete'}
    return None


class AnswerPreview:
    """Extract only public answer fields from registered report-output tools.

    Planning messages, ordinary tool arguments, provider reasoning blocks,
    router output, and narrative-review issues are never passed to clients.
    """
    def __init__(self):
        self.calls = {}
        self.last = ''
        self.conversation = ''

    def feed(self, message, metadata, namespace=()):
        if not isinstance(message, AIMessageChunk):
            return None
        node = metadata.get('langgraph_node')
        if node == 'conversation' and not message.tool_call_chunks and isinstance(message.content, str):
            self.conversation += message.content
            text = re.sub(r'<think>.*?(?:</think>|$)', '', self.conversation, flags=re.S | re.I)
            # Withhold a split opening tag until its purpose is known.
            if '<' in text and '>' not in text[text.rfind('<'):]:
                text = text[:text.rfind('<')]
        else:
            text = ''
            for chunk in message.tool_call_chunks:
                key = (tuple(namespace), message.id, chunk.get('index', 0))
                call = self.calls.setdefault(key, {'name': '', 'arguments': ''})
                call['name'] += chunk.get('name') or ''
                call['arguments'] += chunk.get('args') or ''
                if call['name'] not in {'AnalysisDraft', 'ResearchAnswer'} or len(call['arguments']) > 131072:
                    continue
                try:
                    draft = parse_partial_json(call['arguments'])
                except (ValueError, TypeError):
                    continue
                if not isinstance(draft, dict):
                    continue
                parts = []
                if isinstance(draft.get('summary'), str):
                    parts.append(draft['summary'])
                if isinstance(draft.get('detail_analysis'), str):
                    parts.append('## Analysis\n\n' + draft['detail_analysis'])
                text = '\n\n'.join(parts)
        if text and text != self.last:
            self.last = text
            return {'type': 'draft', 'content': text, 'provisional': True}
        return None
