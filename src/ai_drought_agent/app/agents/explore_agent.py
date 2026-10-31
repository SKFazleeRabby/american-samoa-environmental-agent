from langchain.agents import create_agent
from langchain.agents.middleware import ModelRetryMiddleware, ToolRetryMiddleware
from langchain.messages import AnyMessage
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.tools.database_tools import list_stations, station_resolver, list_variables, get_observations


class ExploreAgent:
    def __init__(self):
        self.agent = create_agent(
            model = ModelFactory.get(settings.explore_effort),
            tools = [list_stations, station_resolver, list_variables, get_observations],
            system_prompt = self._system_prompt(),
            middleware=[ModelRetryMiddleware(max_retries=2), ToolRetryMiddleware(max_retries=2)]
        )

    def _system_prompt(self) -> str:
        return """You are the Explore Agent for the American Samoa environmental
                database. Use tools to discover available stations, variables, and observations. Never
                invent station or variable availability. Use only what knowledge is available in the database.
                Before retrieving observations for user-provided station identifiers,
                use resolve_station to get their canonical database codes.
                Use those resolved codes when calling get_observations.
                If the code is not recognized, check available stations.
                If no active stations found in a category, look for inactive stations.
                Handle database discovery, retrieval, simple inspection, and basic exploration. 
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