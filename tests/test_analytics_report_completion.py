from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from ai_drought_agent.app.agents.analytics_agent import AnalyticsAgent
from ai_drought_agent.app.agents.schemas.analysis import AnalysisDraft


def draft():
    return AnalysisDraft(
        summary="Measurements unavailable.", summary_table={"columns": [], "rows": []},
        detail_analysis="No measurements returned by the tool.",
        detail_table={"columns": [], "rows": []}, charts=[],
    )


@pytest.mark.asyncio
async def test_valid_report_does_not_trigger_more_model_work():
    result = {"structured_response": draft()}
    agent = AnalyticsAgent.__new__(AnalyticsAgent)
    agent.agent = SimpleNamespace(ainvoke=AsyncMock(return_value=result))
    assert await agent._collect_report({"messages": []}) is result
    assert agent.agent.ainvoke.await_count == 1


@pytest.mark.asyncio
async def test_empty_final_continues_with_original_tool_evidence_and_files():
    messages = [ToolMessage(content="No observations", tool_call_id="call1"), AIMessage(content="")]
    result = {"structured_response": draft()}
    agent = AnalyticsAgent.__new__(AnalyticsAgent)
    agent.agent = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
        {"messages": messages, "files": {"skill": "retained"}}, result,
    ]))
    assert await agent._collect_report({"messages": [{"role": "user", "content": "Rain?"}]}) is result
    continued = agent.agent.ainvoke.call_args.args[0]
    assert continued["messages"][:-1] == messages
    assert continued["files"] == {"skill": "retained"}
    assert "never invent measurements" in continued["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_repeated_missing_report_uses_one_tool_free_formatter():
    agent = AnalyticsAgent.__new__(AnalyticsAgent)
    agent.agent = SimpleNamespace(ainvoke=AsyncMock(return_value={"messages": []}))
    report = draft()
    agent._format_report = AsyncMock(return_value=report)
    result = await agent._collect_report({"messages": []})
    assert result["structured_response"] is report
    assert agent.agent.ainvoke.await_count == 2
    agent._format_report.assert_awaited_once()


@pytest.mark.asyncio
async def test_formatter_uses_native_schema_and_only_successful_evidence(monkeypatch):
    from unittest.mock import Mock
    import json
    from ai_drought_agent.app.agents import analytics_agent as module

    formatter = SimpleNamespace(ainvoke=AsyncMock(return_value=draft()))
    model = SimpleNamespace(with_structured_output=Mock(return_value=formatter))
    monkeypatch.setattr(module.ModelFactory, "get", lambda effort: model)
    agent = AnalyticsAgent.__new__(AnalyticsAgent)
    result = await agent._format_report({"messages": [{"role": "user", "content": "Rain?"}]}, {
        "messages": [
            ToolMessage(content="Measured 12mm", name="compare_station_rainfall", tool_call_id="1"),
            ToolMessage(content="Invented 900mm", name="AnalysisDraft", tool_call_id="2"),
            ToolMessage(content="Failed", name="summarize_variable", tool_call_id="3", status="error"),
            AIMessage(content="Unsupported 500mm"),
        ],
    })
    assert isinstance(result, AnalysisDraft)
    model.with_structured_output.assert_called_once_with(AnalysisDraft, method="json_schema")
    payload = json.loads(formatter.ainvoke.call_args.args[0][1][1])
    assert [e["tool"] for e in payload["successful_tool_records"]] == ["compare_station_rainfall"]
    assert "Unsupported" not in json.dumps(payload)


@pytest.mark.asyncio
async def test_formatter_failure_is_not_disguised_as_a_valid_answer(monkeypatch):
    from ai_drought_agent.app.agents import analytics_agent as module
    from unittest.mock import Mock

    formatter = SimpleNamespace(ainvoke=AsyncMock(return_value=None))
    monkeypatch.setattr(module.ModelFactory, "get", lambda effort: SimpleNamespace(
        with_structured_output=Mock(return_value=formatter)))
    agent = AnalyticsAgent.__new__(AnalyticsAgent)
    with pytest.raises(RuntimeError, match="schema-constrained analytics formatter"):
        await agent._format_report({"messages": []}, {"messages": []})
