from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware, ToolRetryMiddleware
from langchain.messages import AnyMessage
from langchain_core.messages import AIMessage
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.graph.activity import ToolActivityMiddleware
from ai_drought_agent.app.services.chat_observation_service import ChatObservationService, requires_observations
from ai_drought_agent.app.services.availability_metrics import chart_requested as wants_chart, metric_notice
from ai_drought_agent.app.services.chat_availability_service import (
    ChatAvailabilityService, availability_detail, availability_chart_kind, availability_year_bounds,
)
from ai_drought_agent.app.tools import database_tools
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
                ToolRetryMiddleware(max_retries=2),
                SummarizationMiddleware(model, trigger=[("messages", 24), ("tokens", 6000)], keep=("messages", 8)),
            ],
        )

    def _system_prompt(self) -> str:
        return """You are the Explore Agent for the American Samoa environmental
                database. Use tools to discover available stations, variables, and observations. Never
                invent station or variable availability. Use only what knowledge is available in the database.
                Before retrieving observations for user-provided station identifiers,
                use station_resolver to get their canonical database codes unless already verified
                for that station in conversation history.
                Use those resolved codes when calling get_observations.
                Observation samples may be truncated. Report their coverage and use a narrower date range
                before making a statement about all observations in a period.
                If the code is not recognized, check available stations.
                If no active stations found in a category, look for inactive stations.
                Handle database discovery, retrieval, simple inspection, and basic exploration. 
                A request to give/show/get a variable at a station during a period asks for
                recorded observations unless a calculation or chart is explicitly requested.
                Do not reinterpret a named month as a request for a monthly total.
                For "give me the rainfall in Aasu in Jan 2026", resolve Aasu, then retrieve
                precipitation from 2026-01-01T00:00:00-11:00 through
                2026-02-01T00:00:00-11:00 (exclusive end), and show the returned records.
                Rainfall uses precipitation (mm); do not list variables just to rediscover it.
                Reuse verified canonical station codes from the conversation for the same station.
                Resolve an unknown station once; list stations only if resolution is uncertain.
                For other months use the same local-calendar, exclusive-end convention.
                Use the smallest sufficient evidence and stop when the requested records or
                metadata are available. Do not call availability before retrieving a known
                station/variable selection, or after a successful observation result, unless
                coverage itself was requested or a specific problem needs diagnosis.
                An empty result is valid: report no matching records for that selection.
                Do not search unrelated dates, stations, baselines, or scientific interpretations.
                For earliest/latest recorded dates, request bounds-only availability filtered
                to the requested variable. Annual detail is only for explicit yearly coverage requests.
                Do not load observations or annual inventories to answer a date-bound question.
                Use compact cadence availability for hourly versus daily sampling questions.
                Do not make drought interpretations.
                """
    
    def invoke(self, message: str | list[AnyMessage], *, decision=None, previous_selection=None):
        if isinstance(message, str):
            messages = [
                {"role": "user", "content": message}
            ]
        else:
            messages = message
        
        latest = messages[-1]
        question = latest['content'] if isinstance(latest, dict) else latest.text
        operation = getattr(decision, 'explore_operation', None)
        if decision is not None and operation is None:
            operation = 'unspecified_explore'
        detail = availability_detail(question)
        if detail:
            chart_requested = detail == 'yearly' and wants_chart(question)
            service = ChatAvailabilityService(database_tools.stations, database_tools.variables, database_tools.observations)
            result = service.run(question, detail, previous_selection, for_chart=chart_requested)
            response = {'messages': [AIMessage(content=service.render(result) if not chart_requested or result.status != 'ok' else '')],
                        'availability_result': result.model_dump(mode='json')}
            if chart_requested and result.status == 'ok':
                from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent, VisualizationDataError
                try:
                    figure = VisualizationAgent.availability_figure(
                        result.rows, kind=availability_chart_kind(question), station_codes=result.station_codes,
                        metric=result.metric,
                        year_bounds=availability_year_bounds(question))
                    response['visualizations'] = [figure.model_dump(mode='json')]
                    response['messages'] = [AIMessage(content='Recorded data availability by year for the selected stations. '
                        + metric_notice(result.metric))]
                except VisualizationDataError as exc:
                    response['messages'] = [AIMessage(content=f'Could not draw availability: {exc}')]
            return response
        if requires_observations(question, operation, previous_selection):
            service = ChatObservationService(database_tools.stations, database_tools.variables, database_tools.observations)
            result = service.run(question, previous_selection)
            return {'messages': [AIMessage(content=service.render(result))],
                    'observation_result': result.model_dump(mode='json')}
        return self.agent.invoke({
            "messages": messages,
        })
