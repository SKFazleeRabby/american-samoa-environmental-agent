from ai_drought_agent.app.graph.workflow import graph


while True:
    question = input("\nYou: ").strip()

    if question.lower() in {"exit", "quit"}:
        break

    result = graph.invoke({"messages": [{"role": "user", "content": question}]})
    print("Route: ", result["route"].route)
    print("Agent: ", result["messages"][-1].content)