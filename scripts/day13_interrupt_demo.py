from typing import TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class DemoState(TypedDict):
    approved: bool


def approval_node(state: DemoState):
    return {"approved": interrupt({"question": "Approve the demonstration action?"}) is True}


def show_interrupt() -> None:
    builder = StateGraph(DemoState)
    builder.add_node("approval", approval_node)
    builder.add_edge(START, "approval")
    builder.add_edge("approval", END)
    graph = builder.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "day13-interrupt"}}

    paused = graph.invoke({"approved": False}, config=config)
    print("Paused:", paused["__interrupt__"][0].value["question"])
    resumed = graph.invoke(Command(resume=True), config=config)
    assert resumed["approved"] is True
    print("Resumed with approval:", resumed["approved"])


class DemoModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def show_tool_approval() -> None:
    actions = []

    @tool
    def preview_export() -> str:
        """Simulate the action that would export a report."""
        actions.append("preview")
        return "Export simulated"

    model = DemoModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "preview-1", "name": "preview_export", "args": {}}]),
        AIMessage(content="The export was simulated."),
    ])
    agent = create_agent(
        model, tools=[preview_export],
        middleware=[HumanInTheLoopMiddleware(interrupt_on={"preview_export": True}, interrupt_mode="batched")],
        checkpointer=MemorySaver(),
    )
    config = {"configurable": {"thread_id": "day13-tool-approval"}}
    paused = agent.invoke({"messages": [{"role": "user", "content": "Simulate an export."}]}, config=config)
    request = paused["__interrupt__"][0].value["action_requests"][0]
    assert actions == []
    print("Tool awaiting approval:", request["name"])
    agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), config=config)
    assert actions == ["preview"]
    print("Simulated export ran after approval")


if __name__ == "__main__":
    show_interrupt()
    show_tool_approval()
