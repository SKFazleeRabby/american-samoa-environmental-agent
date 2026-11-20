import base64
import json
import math
import struct
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import numpy as np
import pytest
from fastmcp import Client
from plotly.graph_objects import Figure
from pydantic import BaseModel

from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.agents.schemas.visualization import PlotlyVisualization, VisualizationAnswer, VisualizationRequest
from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent, VisualizationDataError, VisualizationPlan
from ai_drought_agent.app.services.visualization_service import (
    ModelFactory,
    VisualizationCode,
    VisualizationService,
)


@pytest.fixture
def request_data():
    return VisualizationRequest(
        question="Plot daily rainfall",
        goal="Daily rainfall in millimeters",
        columns=["day", "value"],
        rows=[
            {"day": "2026-01-03", "value": 12.5},
            {"day": "2026-01-01", "value": 0.0},
            {"day": "2026-01-02", "value": None},
        ],
    )


@pytest.fixture
def model_invocation(monkeypatch):
    model = Mock()
    invocation = model.with_structured_output.return_value.invoke
    invocation.return_value = VisualizationCode(code="""
df["day"] = pd.to_datetime(df["day"])
df = df.sort_values("day")
fig = px.line(df, x="day", y="value", title="Daily rainfall",
              labels={"value": "Rainfall (mm)"}, template="plotly_white")
""")
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    return invocation


def test_executes_generated_code_on_input_rows(request_data, model_invocation):
    figure = json.loads(VisualizationService().execute_visualizations(request_data))

    trace = figure["data"][0]
    assert trace["type"] == "scatter"
    assert [date[:10] for date in trace["x"]] == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert trace["y"]["dtype"] == "f8"
    plotted_values = struct.unpack("<3d", base64.b64decode(trace["y"]["bdata"]))
    assert plotted_values[0] == 0.0
    assert math.isnan(plotted_values[1])
    assert plotted_values[2] == 12.5
    assert figure["layout"]["yaxis"]["title"]["text"] == "Rainfall (mm)"
    assert request_data.rows[0]["day"] == "2026-01-03"
    model_invocation.assert_called_once()


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"rows": []}, "No data rows"),
        ({"columns": ["day", "day"]}, "unique chart columns"),
        ({"columns": ["day", "precipitation"]}, "Columns missing"),
    ],
)
def test_rejects_invalid_input_before_calling_model(request_data, model_invocation, changes, error):
    with pytest.raises(ValueError, match=error):
        VisualizationService().execute_visualizations(request_data.model_copy(update=changes))
    model_invocation.assert_not_called()


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("import os", "Unsupported visualization syntax"),
        ('df.to_csv("output.csv")', "Unsupported visualization attribute"),
        ('open("output.csv")', "Unsupported visualization function"),
        ("fig = df.__class__", "Unsupported visualization attribute"),
        ('fig = px.line(df, x="day", y="unknown")', "unknown"),
        ("fig = df", "assign a Plotly figure"),
        ('fig = px.line(', "Invalid generated visualization code"),
    ],
)
def test_rejects_invalid_generated_code(request_data, model_invocation, code, error):
    model_invocation.return_value = VisualizationCode(code=code)

    with pytest.raises(ValueError, match=error):
        VisualizationService().execute_visualizations(request_data)


def test_mcp_tool_returns_plotly_json(request_data, model_invocation):
    from ai_drought_agent.mcp_server.server import create_visualizations

    figure = json.loads(create_visualizations(**request_data.model_dump()))

    assert figure["layout"]["title"]["text"] == "Daily rainfall"
    assert len(figure["data"][0]["x"]) == len(request_data.rows)


def _numeric_values(axis):
    return np.frombuffer(base64.b64decode(axis["bdata"]), dtype=axis["dtype"]).tolist()


@pytest.mark.asyncio
@pytest.mark.parametrize("relationship", [False, True])
async def test_nstu_visualization_agent_through_mcp(monkeypatch, relationship):
    from ai_drought_agent.mcp_server import server

    timezone = ZoneInfo("Pacific/Pago_Pago")
    today = datetime.now(timezone).date()
    day = today - timedelta(days=3)
    temperature = "Air temperature (°C)"
    humidity = "Relative humidity (%)"

    def observation(on_day, value, interval=3600, quality="valid"):
        return {
            "local_date": on_day,
            "observed_at": datetime.fromisoformat(f"{on_day}T00:00:00-11:00"),
            "value": value, "interval_seconds": interval, "quality_flag": quality,
        }

    temperatures = [
        observation(day, 23), observation(day, 25), observation(day, 99, quality="invalid"),
        observation(day + timedelta(days=1), 30, interval=86400),
        observation(day + timedelta(days=1), 70),
    ]
    humidities = [observation(day, 80), observation(day + timedelta(days=2), 75)]
    records = {"air_temperature": temperatures, "relative_humidity": humidities}
    monkeypatch.setattr(server.stations, "get_all", Mock(return_value=[
        SimpleNamespace(code="Airport5101", name="Pago Pago", timezone=timezone.key,
                        category="weather", status="active"),
    ]))
    monkeypatch.setattr(server.variables, "get_all", Mock(return_value=[
        SimpleNamespace(code="air_temperature", name="Air temperature", unit="°C",
                        description=None, aggregation="mean"),
        SimpleNamespace(code="relative_humidity", name="Relative humidity", unit="%",
                        description=None, aggregation="mean"),
    ]))
    get_series = Mock(side_effect=lambda station, code, start, end: records[code])
    monkeypatch.setattr(server.observations, "get_series", get_series)
    monkeypatch.setattr(server.observations, "get_latest",
                        lambda station, code: records[code][-1])

    plan = VisualizationPlan(
        station="NSTU", variables=["temperature", "humidity"] if relationship else ["temperature"],
        last_days=None if relationship else 30, goal="Plot station observations",
    )
    model = Mock()
    planner = AsyncMock(return_value=plan)
    chart = Mock(return_value=VisualizationCode(code=(
        f"fig = px.scatter(df, x={temperature!r}, y={humidity!r})" if relationship
        else f"fig = px.line(df, x='day', y={temperature!r}, markers=True)"
    )))
    model.with_structured_output.side_effect = (
        lambda schema: SimpleNamespace(ainvoke=planner) if schema is VisualizationPlan
        else SimpleNamespace(invoke=chart)
    )
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    question = (
        "Make a visualization that best shows the relationship between temperature and humidity at NSTU."
        if relationship else "Plot daily temperature at NSTU for the last 30 days."
    )

    answer = await VisualizationAgent(Client(server.mcp)).ainvoke(question)
    assert isinstance(answer, VisualizationAnswer)
    assert answer.station_code == "Airport5101"
    figure = Figure(answer.visualizations[0].figure)
    trace, = figure.data
    assert all(call.args[0] == "Airport5101" for call in get_series.call_args_list)
    assert planner.call_args.args[0][-1] == ("human", question)
    assert "Airport5101" in chart.call_args.args[0]
    if relationship:
        assert trace.mode == "markers"
        assert _numeric_values(trace.x) == [24]
        assert _numeric_values(trace.y) == [80]
    else:
        assert "lines" in trace.mode
        assert len(trace.x) == 30
        assert date.fromisoformat(trace.x[0]) == today - timedelta(days=30)
        assert date.fromisoformat(trace.x[-1]) == today - timedelta(days=1)
        values = _numeric_values(trace.y)
        assert values[-3] == 24
        assert values[-2] == 30
        assert math.isnan(values[-1])

    chart.return_value = VisualizationCode(code=(
        f"fig = px.scatter(df, x={temperature!r}, y={humidity!r})\n"
        "fig.update_traces(y=[999])" if relationship
        else f"fig = px.line(df, x='day', y={temperature!r})\nfig.update_traces(y=[999])"
    ))
    repaired = await VisualizationAgent(Client(server.mcp)).ainvoke(question)
    trace_data = repaired.visualizations[0].figure["data"][0]
    if relationship:
        assert trace_data["x"] == [24.0]
        assert trace_data["y"] == [80.0]
    else:
        assert trace_data["y"][-3:] == [24.0, 30.0, None]


def test_routed_visualization_is_presented_only_at_the_answer_node(monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph

    schema = VisualizationAnswer(
        station_code="Airport5101",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 3),
        variables=["Rainfall (mm)"],
        visualizations=[PlotlyVisualization(
            title="Daily rainfall",
            figure={"data": [{"type": "scatter", "y": [1, None, 3]}], "layout": {}},
        )],
    )

    async def run_visualization(messages):
        assert messages[-1].text == "Plot rainfall at NSTU."
        return schema

    run_with_mcp = nodes._run_visualization
    monkeypatch.setattr(nodes, "_run_visualization", run_visualization)
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="visualize", intent="VISUALIZATION", data_required=True, visualization_required=True,
        rationale="A standalone station chart.",
    )))
    config = {"configurable": {"thread_id": "test-visualization-answer"}}
    updates = list(graph.stream(
        {"messages": [{"role": "user", "content": "Plot rainfall at NSTU."}]},
        config=config,
    ))
    assert updates[1] == {"visualize": {"visualization_answer": schema.model_dump(mode="json")}}
    assert "validate" in updates[2]
    presented = updates[3]["answer"]["chat_answer"]
    assert "Rainfall (mm) at **Airport5101**" in presented["content"]
    assert presented["visualizations"] == schema.model_dump(mode="json")["visualizations"]

    monkeypatch.setattr(nodes, "_run_visualization", run_with_mcp)
    monkeypatch.setattr(VisualizationAgent, "ainvoke", AsyncMock(
        side_effect=VisualizationDataError("I couldn’t find station UNKNOWN."),
    ))
    missing = graph.invoke({"messages": [{"role": "user", "content": "Plot rainfall at UNKNOWN."}]}, config=config)
    assert missing["visualization_answer"] == {"reason": "I couldn’t find station UNKNOWN."}
    assert missing["chat_answer"] == {"content": "I couldn’t find station UNKNOWN.", "visualizations": []}


def test_answer_agent_presents_an_unregistered_schema_without_changing_evidence():
    class StationStatus(BaseModel):
        station_code: str
        last_reading_mm: float | None
        active: bool
        coverage: dict
        chart: PlotlyVisualization

    schema = StationStatus(
        station_code="NSTU",
        last_reading_mm=None,
        active=True,
        coverage={"columns": ["Day", "Rainfall (mm)"], "rows": [["2025-01-01", 1.25]]},
        chart=PlotlyVisualization(title="Daily rainfall", figure={"data": [{"y": [1.25]}], "layout": {}}),
    )
    original = schema.model_dump()
    answer = AnswerAgent().invoke(schema)
    assert "**Station code**\n\nNSTU" in answer.content
    assert "**Last reading mm**\n\nUnavailable" in answer.content
    assert "**Active**\n\nYes" in answer.content
    assert "| 2025-01-01 | 1.25 |" in answer.content
    assert answer.visualizations == [schema.chart]
    assert schema.model_dump() == original


def test_analysis_figures_offer_variety_colors_and_preserve_values():
    from ai_drought_agent.app.agents.schemas.analysis import AnalysisChartRequest, AnalysisDraft, AnalysisTable

    table = AnalysisTable(columns=["Station", "Rainfall (mm)"], rows=[["A", 10], ["B", 20]])
    draft = AnalysisDraft(
        summary="Station B received more rainfall.", summary_table=table,
        detail_analysis="Both stations have complete records.", detail_table=table,
        charts=[
            AnalysisChartRequest(title="Rainfall", table="summary_table", kind="bar", x="Station", y="Rainfall (mm)"),
            AnalysisChartRequest(title="Comparison", table="detail_table", kind="bar", x="Station", y="Rainfall (mm)"),
        ],
    )
    charts = VisualizationService().analysis_figures(draft)
    assert [chart.figure["data"][0]["type"] for chart in charts] == ["bar", "scatter"]
    assert all(chart.figure["data"][0]["y"] == [10, 20] for chart in charts)
    assert len(set(charts[0].figure["data"][0]["marker"]["color"])) == 2
    for kind in ["area", "box", "histogram"]:
        chart = VisualizationService.render_values("Measured rain", kind, "Station", "Rainfall (mm)", ["A", "A"], [10, 20])
        trace = chart.figure["data"][0]
        assert trace["x" if kind == "histogram" else "y"] == [10, 20]
