import argparse
from uuid import uuid4

from analysis_output import print_chat_answer

from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.graph.activity import stream_graph_activity
from ai_drought_agent.app.graph.workflow import graph


ACTIVITY_LABELS = {
    "understand": "Understanding the request",
    "explore": "Checking available data",
    "analyze": "Analyzing observations",
    "research": "Researching published sources",
    "visualize": "Preparing the visualization",
    "validate": "Validating results",
    "answer": "Preparing the response",
    "conversation": "Preparing a reply",
}


def run_turn(workflow, question: str, config: dict) -> None:
    inputs = {"messages": [{"role": "user", "content": question}]}
    for event in stream_graph_activity(workflow, inputs, config):
        namespace = " / ".join(event["namespace"]) or "graph"
        kind = event["activity"]
        if kind == "tool":
            label = f"Running tool {event['node']}"
        elif kind == "skill":
            label = f"Applying skill {event['node']}"
        elif kind == "complete":
            label = f"Completed {event['node']}"
        else:
            label = ACTIVITY_LABELS[kind]
        print(f"[{namespace}] {label}", flush=True)

    values = workflow.get_state(config).values
    messages = values.get("messages", [])
    print(f"Session history: {len(messages)} messages, {sum(len(str(message.content)) for message in messages)} characters")
    if values.get("chat_answer"):
        print_chat_answer(ChatAnswer.model_validate(values["chat_answer"]))
    elif messages:
        print(messages[-1].text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Stream user-facing activity from the existing LangGraph workflow.")
    parser.add_argument("question", nargs="?", default="What variables are available?")
    parser.add_argument("--thread-id", default=None, help="Session ID for this process.")
    parser.add_argument("--interactive", action="store_true", help="Keep the in-memory session open for follow-ups.")
    args = parser.parse_args()
    config = {"configurable": {"thread_id": args.thread_id or f"day14-{uuid4()}"}}
    run_turn(graph, args.question, config)
    if args.interactive:
        while True:
            try:
                question = input("\nYou: ").strip()
            except EOFError:
                break
            if question.lower() in {"quit", "exit"}:
                break
            if question:
                run_turn(graph, question, config)


if __name__ == "__main__":
    main()
