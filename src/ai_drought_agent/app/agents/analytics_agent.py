from datetime import datetime
from importlib.resources import files
from zoneinfo import ZoneInfo

from deepagents import create_deep_agent
from deepagents.backends import StateBackend
from deepagents.backends.utils import create_file_data

from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.tools.web_search import web_search_tool


DROUGHT_SKILL = "/skills/drought-assessment/SKILL.md"


class AnalyticsAgent:
    def __init__(self, tools):
        subagents = []
        if settings.brave_search_api_key.get_secret_value():
            research_instructions = (
                "For hybrid questions needing outside context, delegate that research to the "
                "researcher with a public background question. Keep station observations and "
                "calculations within the project tools and distinguish them from external context."
            )
            subagents.append({
                "name": "researcher",
                "description": "Finds authoritative scientific or historical context for hybrid questions.",
                "system_prompt": (
                    "Research authoritative environmental sources. Use public search queries "
                    "and prioritize official agencies and primary research. Return concise "
                    "findings with source links and describe any gaps in the search evidence. "
                    "Leave interpretation of local database observations to the analytics agent."
                ),
                "tools": [web_search_tool],
                "model": ModelFactory.get(settings.research_effort),
            })
        else:
            research_instructions = (
                "For requests requiring external research, explain that historical web search is unavailable."
            )

        self.skill = files("ai_drought_agent").joinpath(DROUGHT_SKILL.lstrip("/")).read_text(encoding="utf-8")
        self.agent = create_deep_agent(
            model=ModelFactory.get(settings.analytics_effort),
            tools=tools,
            system_prompt=(
                "You are the Analytics Agent for American Samoa environmental data. "
                "Load the drought-assessment skill before analyzing rainfall or drought. "
                "Use deterministic tools for drought metrics and preserve evidence and limitations. "
                "For local-data-only questions, use the project tools directly without delegation. "
                + research_instructions
            ),
            backend=StateBackend(),
            skills=["/skills/"],
            subagents=subagents,
        )

    async def ainvoke(self, question: str) -> dict:
        local_date = datetime.now(ZoneInfo("Pacific/Pago_Pago")).date()
        return await self.agent.ainvoke({
            "messages": [
                {"role": "system", "content": f"Today's local date in American Samoa is {local_date}."},
                {"role": "user", "content": question},
            ],
            "files": {DROUGHT_SKILL: create_file_data(self.skill)},
        })
