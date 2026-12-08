"""Bounded, process-local conversations around the existing routed agent graph."""
from dataclasses import dataclass, field
import logging
from threading import Lock, Thread, Event
from queue import Queue, Empty, Full
from time import monotonic
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage, HumanMessage

from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.config.tracing import workflow_tracing
from ai_drought_agent.app.services.chat_evidence import collect_evidence
from ai_drought_agent.app.services.chat_streaming import AnswerPreview, public_activity


class ChatError(Exception):
    def __init__(self, status_code, detail, *, headers=None):
        self.status_code = status_code
        self.detail = detail
        self.headers = headers or {}
        super().__init__(detail)


def model_rate_limit(exc):
    """Expose a bounded retry delay, never provider payloads, URLs or credentials."""
    if getattr(exc, 'status_code', None) != 429:
        return None
    response = getattr(exc, 'response', None)
    raw = response.headers.get('retry-after', '') if response is not None else ''
    try:
        delay = max(1, min(300, int(raw)))
    except (TypeError, ValueError, OverflowError):
        delay = 10
    unit = 'second' if delay == 1 else 'seconds'
    return ChatError(429, f'The AI model service is busy (rate limited). Please try again in {delay} {unit}.',
        headers={'Retry-After': str(delay), 'Cache-Control': 'no-store'})


@dataclass
class Conversation:
    last_used: float
    messages: list = field(default_factory=list)
    turns: int = 0
    observation_selection: dict | None = None
    lock: Lock = field(default_factory=Lock)


def chat_workflow():
    from ai_drought_agent.app.graph.workflow import builder

    # History is committed only after successful turns. Do not share the CLI's
    # global checkpoint store or persist half-completed requests in a session.
    return builder.compile(checkpointer=None)


class ChatService:
    def __init__(self, *, workflow_factory=chat_workflow, max_sessions=128,
                 ttl_seconds=3600, max_turns=50, recursion_limit=32, clock=monotonic):
        self.workflow_factory = workflow_factory
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds
        self.max_turns = max_turns
        self.recursion_limit = recursion_limit
        self.clock = clock
        self._sessions = {}
        self._registry_lock = Lock()
        self._workflow_lock = Lock()
        self._workflow = None

    def _get_workflow(self):
        with self._workflow_lock:
            if self._workflow is None:
                self._workflow = self.workflow_factory()
            return self._workflow

    def _checkout(self, conversation_id):
        with self._registry_lock:
            now = self.clock()
            expired = [key for key, session in self._sessions.items()
                       if now - session.last_used >= self.ttl_seconds and not session.lock.locked()]
            for key in expired:
                del self._sessions[key]
            if conversation_id is None:
                if len(self._sessions) >= self.max_sessions:
                    raise ChatError(503, 'Chat capacity is currently full. Try again later.')
                conversation_id = uuid4()
                session = Conversation(last_used=now)
                self._sessions[conversation_id] = session
            else:
                session = self._sessions.get(conversation_id)
                if session is None:
                    raise ChatError(404, 'Conversation not found or expired. Start a new conversation.')
            if not session.lock.acquire(blocking=False):
                raise ChatError(409, 'A message is already being processed in this conversation.')
            return conversation_id, session

    def send(self, message: str, conversation_id: UUID | None = None):
        identifier, session = self._checkout(conversation_id)
        try:
            if session.turns >= self.max_turns:
                raise ChatError(409, 'Conversation turn limit reached. Start a new conversation.')
            inputs = {'messages': [*session.messages, HumanMessage(content=message)]}
            if session.observation_selection:
                inputs['observation_selection'] = session.observation_selection
            try:
                with workflow_tracing('api', identifier), collect_evidence() as evidence:
                    state = self._get_workflow().invoke(inputs, config={'recursion_limit': self.recursion_limit})
                if state.get('chat_answer') is not None:
                    answer = ChatAnswer.model_validate(state['chat_answer'])
                else:
                    last = state.get('messages', [])[-1]
                    if not isinstance(last, AIMessage):
                        raise RuntimeError('Agent did not return an assistant response')
                    answer = ChatAnswer(content=last.text)
                if not answer.content.strip():
                    raise RuntimeError('Agent returned an empty response')
                answer = evidence.attach(answer, state)
                route = state.get('route')
                route = route.get('route') if isinstance(route, dict) else getattr(route, 'route', None)
            except Exception as exc:
                logging.getLogger(__name__).warning('Chat agent unavailable: %s', type(exc).__name__)
                # A failed turn must not poison the next follow-up or retain a
                # newly allocated session whose ID the client never received.
                if not session.turns:
                    with self._registry_lock:
                        self._sessions.pop(identifier, None)
                raise (model_rate_limit(exc) or ChatError(503, 'The AI agent is temporarily unavailable. Please try again.')) from None
            session.messages = [*inputs['messages'], AIMessage(content=answer.content)]
            if state.get('observation_selection'):
                session.observation_selection = state['observation_selection']
            session.turns += 1
            return {'conversation_id': identifier, 'answer': answer, 'route': route}
        finally:
            with self._registry_lock:
                session.last_used = self.clock()
                session.lock.release()

    def stream(self, message: str, conversation_id: UUID | None = None):
        """Reserve a turn before HTTP headers, then run it on one bounded producer.

        A disconnected client stops delivery and prevents an incomplete turn from
        entering history. An in-flight provider call can finish before the worker
        notices cancellation; its conversation stays locked until it exits.
        """
        identifier, session = self._checkout(conversation_id)
        if session.turns >= self.max_turns:
            session.lock.release()
            raise ChatError(409, 'Conversation turn limit reached. Start a new conversation.')
        events, cancelled = Queue(maxsize=128), Event()

        def publish(event):
            deadline = monotonic() + 30
            while not cancelled.is_set():
                try:
                    events.put(event, timeout=.2)
                    return True
                except Full:
                    if monotonic() >= deadline:
                        cancelled.set()
            return False

        def produce():
            completed = False
            graph_events = None
            try:
                if not publish({'type': 'started', 'conversation_id': str(identifier)}):
                    return
                inputs = {'messages': [*session.messages, HumanMessage(content=message)]}
                if session.observation_selection:
                    inputs['observation_selection'] = session.observation_selection
                state, preview = None, AnswerPreview()
                with workflow_tracing('api', identifier), collect_evidence() as evidence:
                    graph_events = self._get_workflow().stream(inputs,
                        config={'recursion_limit': self.recursion_limit},
                        stream_mode=['custom', 'updates', 'messages', 'values'], subgraphs=True)
                    for namespace, mode, payload in graph_events:
                        if cancelled.is_set():
                            return
                        event = None
                        if mode == 'values' and not namespace:
                            state = payload
                        elif mode == 'custom':
                            event = public_activity(payload)
                            if isinstance(payload, dict) and payload.get('activity') == 'evidence':
                                event = {'type': 'evidence', 'evidence': payload['evidence']}
                            elif isinstance(payload, dict) and payload.get('activity') == 'charts':
                                event = {'type': 'charts', 'visualizations': payload['visualizations']}
                        elif mode == 'messages':
                            chunk, metadata = payload
                            event = preview.feed(chunk, metadata, namespace)
                        elif mode == 'updates' and not namespace:
                            stages = {'router':'understand','explore':'explore','analytic':'analyze','research':'research',
                                      'visualize':'visualize','validate':'validate','answer':'answer','conversation':'conversation'}
                            for node in payload:
                                if node in stages:
                                    event = public_activity({'activity':stages[node]})
                                    event['status'] = 'complete'
                        if event and not publish(event):
                            return
                    if cancelled.is_set():
                        return
                    if not state:
                        raise RuntimeError('Workflow did not return final state')
                    if state.get('chat_answer') is not None:
                        answer = ChatAnswer.model_validate(state['chat_answer'])
                    else:
                        last = state.get('messages', [])[-1]
                        if not isinstance(last, AIMessage):
                            raise RuntimeError('Agent did not return an assistant response')
                        answer = ChatAnswer(content=last.text)
                    if not answer.content.strip():
                        raise RuntimeError('Agent returned an empty response')
                    answer = evidence.attach(answer, state)
                # Final delivery is authoritative; previews never become history.
                if cancelled.is_set():
                    return
                session.messages = [*inputs['messages'], AIMessage(content=answer.content)]
                if state.get('observation_selection'):
                    session.observation_selection = state['observation_selection']
                session.turns += 1
                completed = True
                route = state.get('route')
                route = route.get('route') if isinstance(route, dict) else getattr(route, 'route', None)
                publish({'type': 'complete', 'conversation_id': str(identifier),
                         'answer': answer.model_dump(mode='json'), 'route': route})
            except Exception as exc:
                logging.getLogger(__name__).warning('Chat stream unavailable: %s', type(exc).__name__)
                error = model_rate_limit(exc) or ChatError(503, 'The AI agent is temporarily unavailable. Please try again.')
                publish({'type': 'error', 'status': error.status_code, 'detail': error.detail,
                         'retry_after': error.headers.get('Retry-After')})
            finally:
                try:
                    if graph_events is not None:
                        graph_events.close()
                finally:
                    with self._registry_lock:
                        if not completed and not session.turns:
                            self._sessions.pop(identifier, None)
                        session.last_used = self.clock()
                        session.lock.release()
                publish(None)

        def consume():
            try:
                while True:
                    try:
                        item = events.get(timeout=10)
                    except Empty:
                        yield {'type': 'heartbeat'}
                        continue
                    if item is None:
                        return
                    yield item
            finally:
                cancelled.set()

        iterator = consume()
        class StreamEvents:
            def __iter__(self):
                return self
            def __next__(self):
                return next(iterator)
            def close(self):
                cancelled.set()
                iterator.close()
        worker = Thread(target=produce, name='chat-stream', daemon=True)
        try:
            worker.start()
        except RuntimeError:
            session.lock.release()
            with self._registry_lock:
                if not session.turns:
                    self._sessions.pop(identifier, None)
            raise ChatError(503, 'Chat capacity is currently full. Try again later.') from None
        return StreamEvents()

    def delete(self, conversation_id: UUID):
        with self._registry_lock:
            session = self._sessions.get(conversation_id)
            if session is None:
                raise ChatError(404, 'Conversation not found or expired.')
            if session.lock.locked():
                raise ChatError(409, 'A message is already being processed in this conversation.')
            del self._sessions[conversation_id]
