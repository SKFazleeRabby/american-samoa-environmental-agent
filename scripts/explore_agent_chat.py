from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from dotenv import load_dotenv

load_dotenv(".env")


agent = ExploreAgent()

while True:
    question = input("You: ").strip()

    if question.lower() in {"exit", "quit"}:
        break

    result = agent.invoke(question)
    print("\nAgent: ", result["messages"][-1].content)
