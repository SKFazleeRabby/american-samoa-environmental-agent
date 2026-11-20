from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ai_drought_agent.app.agents.analysis_judge import AnalysisJudge, NarrativeReview
from ai_drought_agent.app.agents.analytics_agent import AnalyticsAgent
from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.agents.schemas.analysis import AnalysisDraft, AnalysisTable
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.graph import nodes
from ai_drought_agent.app.graph.activity import stream_graph_activity
from ai_drought_agent.app.graph.workflow import graph
from ai_drought_agent.app.services.observation_preview import observation_preview
from ai_drought_agent.app.tools import database_tools
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_observation_preview_limits_sql_and_checks_coverage(monkeypatch):
    monkeypatch.setattr(settings, "max_rows", 2)
    row = {
        "station_code": "A", "variable_code": "precipitation", "value": 0.0,
        "observed_at": datetime(2025, 1, 1, 12, tzinfo=UTC), "unit": "mm",
    }
    repository = Mock()
    repository.get_series.return_value = [row, row, row]
    preview = observation_preview(repository, "A", "precipitation", "2025-01-01", "2025-01-02")
    assert repository.get_series.call_args.kwargs == {"limit": 3, "valid_only": True}
    assert preview["validation"]["valid"]
    assert preview["rows"] == [row, row]
    assert preview["truncated"]
    assert preview["notice"]

    validator = AnalysisValidator()
    result = validator.validate_rows([{
        **row, "observed_at": "2025-01-02T00:00:00+00:00",
        "station_code": "other", "unit": "in", "quality_flag": "invalid", "value": float("nan"),
    }], start="2025-01-01T00:00:00Z", end="2025-01-02T00:00:00Z", station_code="A", unit="mm")
    assert not result["valid"]
    assert len(result["errors"]) == 5
    with pytest.raises(ValueError, match="between 0 and 100"):
        validator.validate_drought_metrics(percentile=101)


def test_plot_validation_rejects_a_changed_value_and_a_filled_gap():
    validator = AnalysisValidator()
    trace = {"type": "scatter", "mode": "lines", "x": ["2025-01-01", "2025-01-02"], "y": [0, None]}
    expected = {"x": trace["x"], "y": trace["y"], "mode": "lines"}
    assert validator.matches_plot({"data": [trace], "layout": {}}, **expected)
    assert not validator.matches_plot({"data": [{**trace, "y": [0, 9]}], "layout": {}}, **expected)
    assert not validator.matches_plot({"data": [{**trace, "connectgaps": True}], "layout": {}}, **expected)


@pytest.mark.asyncio
async def test_narrative_judge_receives_evidence_and_returns_targeted_review(monkeypatch):
    review = NarrativeReview(
        issues=["The official status is unsupported."],
        revised_summary="The rainfall index indicates unusually dry conditions.",
        revised_detail_analysis=None,
    )
    model = Mock()
    model.with_structured_output.return_value.ainvoke = AsyncMock(return_value=review)
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    table = AnalysisTable(columns=["SPI-3"], rows=[[-1.3]])
    draft = AnalysisDraft(
        summary="An official drought was declared.", detail_analysis="Only the station index is available.",
        summary_table=table, detail_table=table, charts=[],
    )
    result = await AnalysisJudge().review("Is the station unusually dry?", draft, [
        ToolMessage(name="calculate_spi", tool_call_id="spi", content='{"spi": -1.3}'),
        ToolMessage(name="read_file", tool_call_id="skill", content="Internal skill contents"),
    ])
    prompt = model.with_structured_output.return_value.ainvoke.call_args.args[0]
    assert result == review
    assert '{"spi": -1.3}' in prompt[-1][1]
    assert "Internal skill contents" not in prompt[-1][1]
    assert draft.summary == "An official drought was declared."


def test_day14_terminal_stream_uses_existing_graph_and_keeps_a_session(monkeypatch, capsys):
    monkeypatch.syspath_prepend("scripts")
    from scripts.day14_stream_graph import run_turn

    model = ScriptedModel(responses=[
        AIMessage(
            content="fixture-private-model-content",
            tool_calls=[{"id": "available", "name": "list_variables", "args": {}}],
        ),
        AIMessage(content="Precipitation is available."),
        AIMessage(content="The precipitation unit is mm."),
    ])
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="explore", intent="EXPLORE", data_required=True, rationale="Database discovery.",
    )))
    monkeypatch.setattr(database_tools.variables, "get_all", lambda: [
        SimpleNamespace(
            code="precipitation", name="Precipitation", unit="mm",
            description="fixture-private-tool-content", aggregation="sum",
        ),
    ])
    config = {"configurable": {"thread_id": "day14-fixture-session"}}
    run_turn(graph, "What variables are available?", config)
    out = capsys.readouterr().out
    assert out.index("Completed router") < out.index("Running tool list_variables") < out.index("Completed explore")
    assert "[explore]" in out
    assert "Session history: 2 messages" in out
    assert "fixture-private-" not in out
    assert "Precipitation is available." in out

    run_turn(graph, "What is its unit?", config)
    followup = capsys.readouterr().out
    assert "Session history: 4 messages" in followup
    assert "The precipitation unit is mm." in followup


def test_chat_cli_reuses_one_session_and_supports_one_shot(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import day14_stream_graph

    from scripts.chat import main

    run_turn = Mock()
    monkeypatch.setattr(day14_stream_graph, "run_turn", run_turn)
    questions = iter(["What variables are available?", "", "What is its unit?", "QUIT"])
    monkeypatch.setattr("builtins.input", lambda _: next(questions))

    assert main(["--thread-id", "chat-cli-fixture"]) == 0
    assert [call.args[1] for call in run_turn.call_args_list] == [
        "What variables are available?", "What is its unit?",
    ]
    assert all(call.args[0] is graph for call in run_turn.call_args_list)
    assert all(
        call.args[2] == {"configurable": {"thread_id": "chat-cli-fixture"}}
        for call in run_turn.call_args_list
    )

    run_turn.reset_mock()
    assert main([" What variables are available? "]) == 0
    assert run_turn.call_count == 1
    assert run_turn.call_args.args[1] == "What variables are available?"


def test_explore_summarizes_older_messages_at_agent_boundary(monkeypatch):
    model = ScriptedModel(responses=[
        AIMessage(content="Summary of prior messages."),
        AIMessage(content="Follow-up answer."),
    ])
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    history = [
        message for index in range(13)
        for message in (HumanMessage(content=f"Question {index}"), AIMessage(content=f"Answer {index}"))
    ]
    result = ExploreAgent().invoke([*history, HumanMessage(content="Follow up on the last answer.")])
    assert result["messages"][-1].text == "Follow-up answer."
    assert len(result["messages"]) < len(history)


def test_day14_stream_includes_async_deep_agent_tool_activity(monkeypatch):
    @tool
    def observation_total() -> float:
        """Return a fixture total."""
        return 3.0

    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "a", "name": "observation_total", "args": {}}]),
        AIMessage(content="", tool_calls=[{"id": "b", "name": "AnalysisDraft", "args": {
            "summary": "The total was 3 mm.",
            "detail_analysis": "The source covers one station.",
            "summary_table": {"columns": ["Rainfall (mm)"], "rows": [[3]]},
            "detail_table": {"columns": ["Rainfall (mm)"], "rows": [[3]]},
            "charts": [],
        }}]),
    ])
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="analytic", intent="ANALYTICAL", data_required=True, rationale="Analyze a fixture.",
    )))
    monkeypatch.setattr(AnalysisJudge, "review", AsyncMock(return_value=NarrativeReview(
        issues=[], revised_summary=None, revised_detail_analysis=None,
    )))

    async def run_analysis(messages, decision=None):
        result = await AnalyticsAgent([observation_total], drought_assessment=True).ainvoke(messages[-1].text)
        return result["structured_response"]

    monkeypatch.setattr(nodes, "_run_analysis", run_analysis)
    events = list(stream_graph_activity(
        graph, {"messages": [("user", "Analyze the precipitation total.")]},
        {"configurable": {"thread_id": "day14-deep-fixture"}},
    ))
    tools = [event for event in events if event["activity"] == "tool"]
    assert any(event["node"] == "observation_total" for event in tools)
    assert {event["node"] for event in events if event["activity"] == "skill"} >= {
        "analysis", "drought-assessment",
    }
    assert "The total was 3 mm." not in str(events)
    assert [event["node"] for event in events if event["activity"] == "complete"][-3:] == [
        "analytic", "validate", "answer",
    ]
