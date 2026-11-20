import argparse
import asyncio

from langchain.mcp import MCPAdapter
from langchain_core.messages import AIMessage

from analysis_output import print_chat_answer

from ai_drought_agent.app.agents.analytics_agent import DEFAULT_MCP_URL, AnalyticsAgent
from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.agents.routers.router_agent import RouterAgent
from ai_drought_agent.app.agents.research_agent import ResearchAgent


def print_result(result: dict) -> None:
    for message in result["messages"]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                name = call["name"]
                if name == "AnalysisDraft":
                    continue
                if name == "task":
                    name = f"task ({call['args'].get('subagent_type', 'unknown')})"
                print(f"Tool: {name}")
    print_chat_answer(AnswerAgent().invoke(result["structured_response"]))


async def main(question: str | None, mcp_url: str) -> None:
    async with ModelFactory.async_session():
        await chat(question, mcp_url)


async def chat(question: str | None, mcp_url: str) -> None:
    async with MCPAdapter(mcp_url) as adapter:
        tools = await adapter.list_tools()
        print("Discovered MCP tools:", ", ".join(tool.name for tool in tools))
        if question:
            print_result(await run_question(question, tools))
            return

        while True:
            try:
                question = input("You: ").strip()
            except EOFError:
                break
            if question.lower() in {"exit", "quit"}:
                break
            if question:
                print_result(await run_question(question, tools))


async def run_question(question: str, tools) -> dict:
    decision = RouterAgent().route(question)
    if decision.route == "research":
        return {"messages": [], "structured_response": await ResearchAgent().ainvoke(
            question, rag_required=decision.rag_required, web_required=decision.web_required,
        )}
    agent = AnalyticsAgent(
        tools, drought_assessment=decision.drought_required, research_enabled=decision.web_required,
        rag_required=decision.rag_required,
    )
    return await agent.ainvoke(question)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Analyze American Samoa environmental observations.")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--mcp-url", default=DEFAULT_MCP_URL)
    args = parser.parse_args()
    asyncio.run(main(args.question, args.mcp_url))
