import argparse
import asyncio

from langchain.mcp import MCPAdapter
from langchain_core.messages import AIMessage

from ai_drought_agent.app.agents.analytics_agent import AnalyticsAgent


def print_result(result: dict) -> None:
    for message in result["messages"]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                name = call["name"]
                if name == "task":
                    name = f"task ({call['args'].get('subagent_type', 'unknown')})"
                print(f"Tool: {name}")
    print(result["messages"][-1].text)


async def main(question: str | None, mcp_url: str) -> None:
    async with MCPAdapter(mcp_url) as adapter:
        tools = await adapter.list_tools()
        print("Discovered MCP tools:", ", ".join(tool.name for tool in tools))
        agent = AnalyticsAgent(tools)
        if question:
            print_result(await agent.ainvoke(question))
            return

        while True:
            try:
                question = input("You: ").strip()
            except EOFError:
                break
            if question.lower() in {"exit", "quit"}:
                break
            if question:
                print_result(await agent.ainvoke(question))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Analyze American Samoa environmental observations.")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--mcp-url", default="http://localhost:8001/mcp")
    args = parser.parse_args()
    asyncio.run(main(args.question, args.mcp_url))
