from langchain.agents import create_agent
from langchain.agents.middleware import ModelRetryMiddleware, SummarizationMiddleware, ToolRetryMiddleware
from langchain.messages import AnyMessage
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.graph.activity import ToolActivityMiddleware
from ai_drought_agent.app.tools.database_tools import (
    get_data_availability, get_observations, list_stations, list_variables, station_resolver, visualize_availability,
)


class ExploreAgent:
    def __init__(self, *, checkpointer=None):
        model = ModelFactory.get(settings.explore_effort)
        _, instructions = load_skill("explorer")
        self.agent = create_agent(
            model = model,
            tools = [list_stations, station_resolver, list_variables, get_observations,
                     get_data_availability, visualize_availability],
            system_prompt = self._system_prompt() + "\n\n" + instructions,
            checkpointer=checkpointer,
            middleware=[
                ToolActivityMiddleware(),
                ModelRetryMiddleware(max_retries=2, on_failure="error"),
                ToolRetryMiddleware(max_retries=2),
                SummarizationMiddleware(model, trigger=[("messages", 24), ("tokens", 6000)], keep=("messages", 8)),
            ],
        )

    def _system_prompt(self) -> str:
        return """You are the Explore Agent for the American Samoa environmental
                database. Use tools to discover available stations, variables, and observations. Never
                invent station or variable availability. Use only what knowledge is available in the database.
                Before retrieving observations for user-provided station identifiers,
                use station_resolver to get their canonical database codes.
                Use those resolved codes when calling get_observations.
                Observation samples may be truncated. Report their coverage and use a narrower date range
                before making a statement about all observations in a period.
                If the code is not recognized, check available stations.
                If no active stations found in a category, look for inactive stations.
                Handle database discovery, retrieval, simple inspection, and basic exploration. 
                For earliest/latest recorded dates, request bounds-only availability filtered
                to the requested variable. Annual detail is only for explicit yearly coverage requests.
                Do not load observations or annual inventories to answer a date-bound question.
                Use compact cadence availability for hourly versus daily sampling questions.
                Do not make drought interpretations.
                """
    
    def invoke(self, message: str | list[AnyMessage]):
        if isinstance(message, str):
            messages = [
                {"role": "user", "content": message}
            ]
        else:
            messages = message
        
        return self.agent.invoke({
            "messages": messages,
        })
