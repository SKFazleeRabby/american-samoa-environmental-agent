"""Bounded, invocation-local evidence from tool results, never model reasoning."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
import json
from math import isfinite
from threading import Lock
from urllib.parse import urlsplit
from uuid import uuid4

from langgraph.config import get_stream_writer
from ai_drought_agent.app.agents.schemas.answer import ChatEvidence


_current = ContextVar('chat_evidence', default=None)
DATA_TOOLS = {
    'compare_station_rainfall': 'Recorded station rainfall comparison',
    'compare_stations': 'Station measurements comparison',
    'get_observations': 'Recorded observations', 'get_observation_sample': 'Observation sample',
    'get_observation_samples': 'Station observation samples',
    'get_data_availability': 'Recorded data availability', 'summarize_variable': 'Measurement summary',
    'calculate_area_drought': 'Area drought calculation', 'calculate_spi': 'SPI calculation',
    'get_longest_dry_spell': 'Dry-spell calculation', 'calculate_longest_dry_run': 'Dry-run calculation',
    'compare_historical_rainfall': 'Historical rainfall comparison',
    'calculate_percent_of_normal': 'Rainfall relative to normal', 'calculate_percentile': 'Rainfall percentile',
    'get_latest_observation': 'Latest recorded observation',
}
SELECTION_KEYS = {'station_code', 'station_codes', 'variable_code', 'variable_codes', 'start', 'end',
                  'start_date', 'end_date', 'interval_seconds', 'detail', 'aggregation', 'timescale'}
PRIVATE_KEYS = {'token', 'api_key', 'authorization', 'password', 'secret', 'headers', 'traceback', 'api_token'}


def safe_url(value):
    try:
        url = urlsplit(str(value))
        return str(value) if url.scheme in {'http', 'https'} and url.hostname and not url.username else None
    except ValueError:
        return None


def bounded(value, depth=0):
    if depth > 7:
        return '[Preview depth limit]'
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): bounded(v, depth + 1) for k, v in list(value.items())[:40]
                if str(k).casefold() not in PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [bounded(v, depth + 1) for v in value[:50]]
    if isinstance(value, str):
        return value[:1500]
    if isinstance(value, float) and not isfinite(value):
        return None
    return value if value is None or type(value) in (bool, int, float) else str(value)[:1500]


def was_truncated(value, depth=0):
    if depth > 7:
        return True
    if isinstance(value, dict):
        return len(value) > 40 or value.get('truncated') is True or value.get('next_offset') is not None or any(
            was_truncated(v, depth + 1) for v in list(value.values())[:40])
    if isinstance(value, (list, tuple)):
        return len(value) > 50 or any(was_truncated(v, depth + 1) for v in value[:50])
    return isinstance(value, str) and len(value) > 1500


class EvidenceCollector:
    def __init__(self):
        self.items = {}
        self.lock = Lock()

    def add(self, item):
        with self.lock:
            if len(self.items) >= 40 and item.id not in self.items:
                return
            self.items[item.id] = item
        try:
            get_stream_writer()({'activity': 'evidence', 'evidence': item.model_dump(mode='json')})
        except RuntimeError:
            pass

    def capture(self, name, arguments, result, call_id=None):
        if getattr(result, 'status', None) == 'error':
            return
        if name not in DATA_TOOLS and name not in {'web_search_tool', 'search_documents', 'get_document_passage'}:
            return
        payload = result
        if hasattr(result, 'content'):
            try:
                payload = json.loads(result.text)
            except (ValueError, TypeError):
                return
        if isinstance(payload, dict) and payload.get('status') in {'error', 'unavailable', 'invalid_request', 'query_failed'}:
            return
        if isinstance(payload, dict) and payload.get('error'):
            return
        if name in DATA_TOOLS:
            if not isinstance(payload, (dict, list, int, float)):
                return
            preview = bounded(payload)
            encoded = json.dumps(preview, ensure_ascii=False)
            clipped = len(encoded) > 32000
            if clipped:
                preview = encoded[:32000] + '\n[Preview size limit]'
            self.add(ChatEvidence(id='data:' + str(call_id or uuid4()), kind='data', title=DATA_TOOLS[name],
                verification='tool_result', selection=bounded({k: v for k, v in arguments.items() if k in SELECTION_KEYS}),
                preview=preview, truncated=clipped or was_truncated(payload)))
        elif name == 'web_search_tool' and isinstance(payload, list):
            for source in payload[:5]:
                if isinstance(source, dict) and (url := safe_url(source.get('url'))):
                    self.add(ChatEvidence(id='web:' + url, kind='web', title=str(source.get('title', url))[:300],
                        url=url, quote=str(source.get('snippet', ''))[:1000], verification='retrieved',
                        version_note='Search result snippet; full-page content was not verified.'))
        elif isinstance(payload, dict):
            for passage in payload.get('passages', [])[:10]:
                if not isinstance(passage, dict) or not (url := safe_url(passage.get('source_url'))):
                    continue
                page = passage.get('pdf_page')
                note = str(passage.get('version_note', ''))[:1000]
                self.add(ChatEvidence(id='document:' + str(passage.get('chunk_id')), kind='document',
                    title=str(passage.get('title', 'Retrieved document'))[:300], url=url,
                    selection=bounded({k: passage[k] for k in ('document_id', 'document_version', 'index_version', 'chunk_id') if k in passage}),
                    pdf_page=page if type(page) is int and page > 0 and 'HTML snapshot' not in note else None,
                    quote=str(passage.get('text', ''))[:1000], verification='retrieved', version_note=note))

    def attach(self, answer, state):
        for key in ('analysis_answer', 'research_answer'):
            for citation in (state.get(key) or {}).get('verified_document_citations', []):
                url = safe_url(citation.get('source_url'))
                if not url:
                    continue
                note = citation.get('version_note', '')
                page = citation.get('pdf_page')
                self.add(ChatEvidence(id='document:' + citation['chunk_id'], kind='document', title=citation['title'],
                    selection=bounded({k: citation[k] for k in ('document_id', 'document_version', 'chunk_id') if k in citation}),
                    url=url, pdf_page=page if type(page) is int and page > 0 and 'HTML snapshot' not in note else None,
                    quote=citation['quote'], finding=citation['finding'], verification='citation_verified', cited=True, version_note=note))
        # A search snippet can be cited, but is never promoted to a verified
        # full-page quotation merely because its URL appeared in the narrative.
        for item in list(self.items.values()):
            if item.kind == 'web' and item.url and str(item.url) in answer.content:
                self.add(item.model_copy(update={'cited': True}))
        for key, title in (('observation_result', 'Recorded observations'), ('availability_result', 'Recorded data availability')):
            result = state.get(key)
            if result and result.get('status') in {'ok', 'empty'}:
                selection = result.get('selection') or {k: result[k] for k in ('station_codes', 'variable_code', 'detail', 'metric') if k in result}
                rows = result.get('rows', [])
                self.add(ChatEvidence(id='data:' + key, kind='data', title=title, verification='tool_result',
                    selection=bounded(selection), preview=bounded(rows), truncated=was_truncated(rows) or result.get('truncated', False)))
        with self.lock:
            return answer.model_copy(update={'evidence': list(self.items.values())})


@contextmanager
def collect_evidence():
    collector = EvidenceCollector()
    token = _current.set(collector)
    try:
        yield collector
    finally:
        _current.reset(token)


def capture_tool_evidence(name, arguments, result, call_id=None):
    collector = _current.get()
    if collector is not None:
        collector.capture(name, arguments, result, call_id)
