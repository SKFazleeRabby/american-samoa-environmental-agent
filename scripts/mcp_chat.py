import asyncio
from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings

import warnings
from langchain_core._api import LangChainBetaWarning

warnings.filterwarnings(
    "ignore",
    category=LangChainBetaWarning,
    message=r".*langchain\.mcp.*"
)


async def main():
    async with MCPAdapter("http://localhost:8001/mcp") as adapter:
        tools = await adapter.list_tools()
        if any(tool.name == "get_observation_sample" for tool in tools):
            tools = [tool for tool in tools if tool.name != "get_observations"]
        print("Discovered MCP tools: ", [tool.name for tool in tools])
        agent = create_agent(
            model=ModelFactory.get(settings.explore_effort),
            tools = tools,
            system_prompt=(
                "You are an environmental database exploration agent. Use MCP tools to discover "
                "and retrieve real database information. Use a database summary for full-period "
                "statistics when the observation sample is truncated. Do not invent unavailable variables."
            )
        )

        while True:
            question = input("You: ").strip()
            
            if question.lower() in {"exit", "quit"}:
                break
            
            result = await agent.ainvoke({"messages": [{"role": "user", "content": question}]})
            print("Agent:", result["messages"][-1].content)

asyncio.run(main())
