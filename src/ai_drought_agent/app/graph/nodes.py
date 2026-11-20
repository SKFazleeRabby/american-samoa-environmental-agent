import asyncio

from pydantic import TypeAdapter

from ai_drought_agent.app.agents.analytics_agent import DEFAULT_MCP_URL, AnalyticsAgent
from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.agents.routers.router_agent import RouterAgent
from ai_drought_agent.app.agents.schemas.analysis import AnalysisAnswer
from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.agents.schemas.research import ResearchAnswer
from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization
from ai_drought_agent.app.agents.schemas.visualization import VisualizationAnswer, VisualizationUnavailable
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.graph.activity import activity
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


_visualization_result = TypeAdapter(VisualizationAnswer | VisualizationUnavailable)


def route_node(state):
    activity("understand")
    router = RouterAgent()
    recent = state["messages"][-5:]
    prompt = "\n".join(f"{message.type}: {message.text}" for message in recent)
    decision = router.route(prompt)
    return {"route": decision, "analysis_answer": None, "visualization_answer": None,
            "research_answer": None, "chat_answer": None}

def conversation_node(state):
    activity("conversation")
    _, skill = load_skill("conversational")
    conversational_model = ModelFactory.get("low")
    response = conversational_model.invoke([{"role": "system", "content": skill}, *state["messages"]])
    return {"messages": [response]}

def explore_node(state):
    activity("explore")
    explore_agent = ExploreAgent()
    result = explore_agent.invoke(state["messages"])
    response = result["messages"][-1]
    figures = [
        PlotlyVisualization.model_validate(message.artifact)
        for message in result["messages"]
        if getattr(message, "name", None) == "visualize_availability"
        and getattr(message, "artifact", None) is not None
    ]
    update = {"messages": [response]}
    if figures:
        update["chat_answer"] = ChatAnswer(content=response.text, visualizations=figures).model_dump(mode="json")
    return update


async def _run_analysis(messages, decision=None):
    from langchain.mcp import MCPAdapter

    async with ModelFactory.async_session(), MCPAdapter(DEFAULT_MCP_URL) as adapter:
        agent = AnalyticsAgent(
            await adapter.list_tools(),
            drought_assessment=bool(decision and decision.drought_required),
            research_enabled=bool(decision and decision.web_required),
            rag_required=bool(decision and decision.rag_required),
        )
        result = await agent.ainvoke(messages[-1].text, history=messages[:-1])
        return result["structured_response"]


def analytic_node(state):
    activity("analyze")
    answer = asyncio.run(_run_analysis(state["messages"], state["route"]))
    return {"analysis_answer": answer.model_dump(mode="json")}


async def _run_research(messages, decision=None):
    from ai_drought_agent.app.agents.research_agent import ResearchAgent

    async with ModelFactory.async_session():
        return await ResearchAgent().ainvoke(
            messages[-1].text, history=messages[:-1],
            rag_required=bool(decision and decision.rag_required),
            web_required=bool(decision.web_required) if decision else True,
        )


def research_node(state):
    activity("research")
    result = asyncio.run(_run_research(state["messages"], state.get("route")))
    return {"research_answer": result.model_dump(mode="json")}


async def _run_visualization(messages):
    from fastmcp import Client

    from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent, VisualizationDataError

    async with ModelFactory.async_session():
        agent = VisualizationAgent(Client(DEFAULT_MCP_URL))
        try:
            return await agent.ainvoke(messages[-1].text, history=messages[:-1])
        except VisualizationDataError as exc:
            return VisualizationUnavailable(reason=str(exc))


def visualization_node(state):
    activity("visualize")
    answer = asyncio.run(_run_visualization(state["messages"]))
    return {"visualization_answer": answer.model_dump(mode="json")}


def _answer_schema(state):
    if state.get("analysis_answer") is not None:
        return "analysis_answer", AnalysisAnswer.model_validate(state["analysis_answer"])
    if state.get("research_answer") is not None:
        return "research_answer", ResearchAnswer.model_validate(state["research_answer"])
    return "visualization_answer", _visualization_result.validate_python(state["visualization_answer"])


def validate_node(state):
    activity("validate")
    key, schema = _answer_schema(state)
    if isinstance(schema, VisualizationUnavailable):
        return {}
    figures = [chart for chart in schema.visualizations if AnalysisValidator.has_plot_data(chart.figure)]
    if len(figures) == len(schema.visualizations):
        return {}
    note = "A chart could not be validated against the expected figure format."
    if isinstance(schema, AnalysisAnswer):
        repaired = schema.model_copy(update={"visualizations": figures, "visualization_note": note})
    elif figures:
        repaired = schema.model_copy(update={"visualizations": figures})
    else:
        repaired = VisualizationUnavailable(reason=note)
    return {key: repaired.model_dump(mode="json")}


def answer_node(state):
    activity("answer")
    _, schema = _answer_schema(state)
    answer = AnswerAgent().invoke(schema)
    return {
        "messages": [{"role": "assistant", "content": answer.content}],
        "chat_answer": answer.model_dump(mode="json"),
    }
