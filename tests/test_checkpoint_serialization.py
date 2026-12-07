from langchain_core.messages import AIMessage, HumanMessage

from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.graph.workflow import checkpointer


def test_route_and_messages_restore_without_unregistered_type_warning(caplog, monkeypatch):
    monkeypatch.setenv('LANGGRAPH_STRICT_MSGPACK', 'true')
    state = {
        'route': RouteDecision(route='conversation', intent='CONVERSATIONAL', rationale='Greeting'),
        'messages': [HumanMessage(content='Hello'), AIMessage(content='Hello!')],
    }
    restored = checkpointer.serde.loads_typed(checkpointer.serde.dumps_typed(state))
    assert restored['route'] == state['route']
    assert [message.content for message in restored['messages']] == ['Hello', 'Hello!']
    assert 'unregistered type' not in caplog.text
