from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from dotenv import load_dotenv

load_dotenv(".env")


agent = ExploreAgent()

while True:
    question = input("You: ").strip()

    if question.lower() in {"exit", "quit"}:
        break

    inputs = {"messages": [{"role": "user", "content": question}]}
    
    for update in agent.agent.stream(inputs, stream_mode="updates"):
        for node_name, data in update.items():
            print(f"\nCompleted: {node_name}")

            for message in data.get("messages", []):
                if getattr(message, "tool_calls", None):
                    for call in message.tool_calls:
                        print("Calling tool:", call["name"])
                        print("Arguments:", call["args"])

                if message.content:
                    print(message.content)