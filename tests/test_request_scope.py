from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ai_drought_agent.app.agents import analytics_agent as module
from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.agents.schemas.analysis import AnalysisDraft


@pytest.mark.parametrize("drought,baseline,expected", [
    (False, False, {"station_resolver", "compare_station_rainfall"}),
    (False, True, {"station_resolver", "compare_station_rainfall", "compare_historical_rainfall",
                   "calculate_percent_of_normal", "calculate_percentile"}),
    (True, False, {"station_resolver", "compare_station_rainfall", "compare_historical_rainfall",
                   "calculate_percent_of_normal", "calculate_percentile", "calculate_spi",
                   "calculate_area_drought", "get_longest_dry_spell", "calculate_longest_dry_run"}),
])
def test_only_requested_scientific_tools_are_exposed(monkeypatch, drought, baseline, expected):
    names = {"station_resolver", "compare_station_rainfall", "compare_historical_rainfall",
             "calculate_percent_of_normal", "calculate_percentile", "calculate_spi",
             "calculate_area_drought", "get_longest_dry_spell", "calculate_longest_dry_run"}
    factory = Mock()
    monkeypatch.setattr(module, "create_deep_agent", factory)
    monkeypatch.setattr(module.ModelFactory, "get", Mock())
    module.AnalyticsAgent([SimpleNamespace(name=name) for name in names],
                          drought_assessment=drought, historical_comparison=baseline)
    assert {tool.name for tool in factory.call_args.kwargs["tools"]} == expected


@pytest.mark.asyncio
async def test_graph_passes_requested_scope_to_analytics(monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from langchain_core.messages import HumanMessage
    import langchain.mcp

    adapter = AsyncMock()
    adapter.list_tools.return_value = []
    context = AsyncMock()
    context.__aenter__.return_value = adapter
    monkeypatch.setattr(langchain.mcp, "MCPAdapter", Mock(return_value=context))
    factory = Mock(return_value=SimpleNamespace(ainvoke=AsyncMock(
        return_value={"structured_response": "report"})))
    monkeypatch.setattr(nodes, "AnalyticsAgent", factory)
    decision = RouteDecision(route="analytic", intent="ANALYTICAL", rationale="Baseline requested",
                             historical_comparison_required=True, visualization_required=False)
    assert await nodes._run_analysis([HumanMessage(content="Was rainfall below normal?")], decision) == "report"
    assert factory.call_args.kwargs == {
        "drought_assessment": False, "research_enabled": False, "rag_required": False,
        "historical_comparison": True, "charts_requested": True,
    }


@pytest.mark.asyncio
async def test_numeric_analysis_always_renders_even_with_legacy_false_flag(monkeypatch):
    monkeypatch.setattr(module, "create_deep_agent", Mock())
    monkeypatch.setattr(module.ModelFactory, "get", Mock())
    agent = module.AnalyticsAgent([], charts_requested=False)
    draft = AnalysisDraft(summary="12 mm recorded.",
                          summary_table={"columns": ["Rainfall (mm)"], "rows": [[12]]},
                          detail_analysis="One station.", detail_table={"columns": [], "rows": []},
                          charts=[{"title": "Unrequested", "kind": "bar", "table": "summary_table",
                                   "x": "Rainfall (mm)", "y": "Rainfall (mm)"}])
    agent._collect_report = AsyncMock(return_value={"structured_response": draft, "messages": []})
    render = Mock(wraps=agent.visualization.analysis_figures)
    agent.visualization = SimpleNamespace(analysis_figures=render)
    agent.judge = SimpleNamespace(review=AsyncMock(return_value=SimpleNamespace(issues=[])))
    result = await agent.ainvoke("Total rainfall?")
    render.assert_called_once_with(draft)
    assert len(result["structured_response"].visualizations) == 1
    assert result['structured_response'].visualizations[0].figure['data'][0]['y'] == [12]
    assert result["structured_response"].visualization_note is None
