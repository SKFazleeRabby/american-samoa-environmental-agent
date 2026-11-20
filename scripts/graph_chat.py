from analysis_output import print_chat_answer

from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.graph.workflow import graph


while True:
    question = input("\nYou: ").strip()

    if question.lower() in {"exit", "quit"}:
        break

    result = graph.invoke({"messages": [{"role": "user", "content": question}]})
    print("Route: ", result["route"].route)
    if result.get("chat_answer"):
        print_chat_answer(ChatAnswer.model_validate(result["chat_answer"]))
    else:
        print("Agent: ", result["messages"][-1].content)
