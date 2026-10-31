from ai_drought_agent.app.graph.workflow import graph


config = {
    "configurable": {"thread_id": "demo_user_1"}
}

while True:
    question = input("\nYou: ").strip()

    if question.lower() in {"exit", "quit"}:
        break

    result = graph.invoke({"messages": [{"role": "user", "content": question}]}, config=config)
    print("\nAgent:", result["messages"][-1].content)
