from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver

from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.graph.activity import stream_graph_activity


def main() -> None:
    agent = ExploreAgent(checkpointer=MemorySaver()).agent
    config = {"configurable": {"thread_id": f"explore-{uuid4()}"}}
    while True:
        try:
            question = input("You: ").strip()
        except EOFError:
            break
        if question.lower() in {"exit", "quit"}:
            break
        if question:
            for event in stream_graph_activity(agent, {"messages": [("user", question)]}, config):
                if event["activity"] == "tool":
                    print(f"Running tool {event['node']}", flush=True)
                elif event["activity"] == "skill":
                    print(f"Applying skill {event['node']}", flush=True)
                elif event["activity"] == "complete":
                    print(f"Completed {event['node']}", flush=True)
            print(agent.get_state(config).values["messages"][-1].text)


if __name__ == "__main__":
    main()
