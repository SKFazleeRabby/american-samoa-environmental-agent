from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from math import isfinite
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from langchain.tools import tool
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from ai_drought_agent.app.agents.analytics_agent import DROUGHT_SKILL, AnalyticsAgent
from ai_drought_agent.app.agents.analysis_judge import AnalysisJudge, NarrativeReview
from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.agents.schemas.analysis import AnalysisAnswer
from ai_drought_agent.app.agents.schemas.answer import ChatAnswer
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
from ai_drought_agent.app.database.repositories import observation_repository
from ai_drought_agent.app.services.drought_service import DroughtService
from ai_drought_agent.app.tools import web_search
from ai_drought_agent.mcp_server.server import mcp, observations, stations


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def tool_call(name, **args):
    return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args}])


@pytest.mark.asyncio
async def test_drought_tools():
    async with Client(mcp) as client:
        names = {tool.name for tool in await client.list_tools()}
        assert {
            "calculate_percent_of_normal", "calculate_percentile", "calculate_longest_dry_run",
        } <= names
        assert {"calculate_spi", "get_longest_dry_spell", "compare_historical_rainfall", "calculate_area_drought"} <= names
        assert (await client.call_tool("calculate_percent_of_normal", {"observed": 25, "normal": 50})).data == 50
        assert (await client.call_tool("calculate_percentile", {
            "historical_values": [10, 20, 20, 30], "current_value": 20,
        })).data == 75
        assert (await client.call_tool("calculate_longest_dry_run", {"daily_precip_mm": [0, 0.3, 2, 0.1]})).data == 2
        with pytest.raises(ToolError, match="historical_values cannot be empty"):
            await client.call_tool("calculate_percentile", {"historical_values": [], "current_value": 20})


@pytest.mark.asyncio
async def test_station_drought_tools_use_dated_daily_rainfall(monkeypatch):
    station = SimpleNamespace(code="Airport5101", status="active", timezone="Pacific/Pago_Pago")
    monkeypatch.setattr(stations, "get_all", lambda **_: [station])
    baseline = date(1990, 1, 1)
    report_start = date(2024, 12, 1)
    daily = {}
    for start, end in [(baseline, date(2020, 12, 31)), (report_start, date(2025, 12, 31))]:
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            daily[day] = 1.5 + (day.year - 1990) * 0.1 if day.year <= 2020 else 0.2
    del daily[date(2025, 12, 4)]

    def query(station_code, variable_code, start, end):
        assert (station_code, variable_code) == ("Airport5101", "precipitation")
        return [
            {"local_date": day, "value": value, "unit": "mm"}
            for day, value in daily.items() if start <= day <= end
        ]

    monkeypatch.setattr(observations, "get_daily_observations", query)
    async with Client(mcp) as client:
        results = (await client.call_tool(
            "calculate_spi", {"station_code": "NSTU", "ending_month": "2025-11"},
        )).data["results"]
        assert [r["timescale_months"] for r in results] == [3, 6, 12]
        assert [r["start_date"] for r in results] == ["2025-09-01", "2025-06-01", "2024-12-01"]
        assert [r["status"] for r in results] == ["provisional", "provisional", "provisional"]
        assert [r["spi_usdm_category"] for r in results] == ["D4", "D4", "D4"]
        assert results[0]["rainfall_mm"] == pytest.approx(18.2)
        assert results[1]["historical_windows"] == 30
        assert results[2]["rainfall_mm"] == pytest.approx(73)

        gap = (await client.call_tool("get_longest_dry_spell", {
            "station_code": "NSTU", "start_date": "2025-12-01", "end_date": "2025-12-08",
        })).data
        assert gap["missing_days"] == 1
        assert gap["longest_confirmed_run_days"] == 4
        assert (gap["spell_start_date"], gap["spell_end_date"]) == ("2025-12-05", "2025-12-08")

        comparison = (await client.call_tool("compare_historical_rainfall", {
            "station_code": "NSTU", "start_date": "2025-02-01", "end_date": "2025-02-28",
        })).data
        assert comparison["window_matching"] == "calendar_months"
        assert comparison["historical_windows"] == 30
        assert comparison["observed_rainfall_mm"] == pytest.approx(5.6)
        assert comparison["historical_mean_mm"] == pytest.approx(86.2266666667)
        assert comparison["percent_of_normal"] == pytest.approx(100 * 0.2 / 3.05)
        assert comparison["percentile"] == 0.0

        del daily[date(2000, 9, 1)]
        del daily[report_start]
        incomplete = (await client.call_tool(
            "calculate_spi", {"station_code": "NSTU", "ending_month": "2025-11"},
        )).data["results"]
        assert incomplete[0]["historical_windows"] == 30
        assert incomplete[0]["status"] == "provisional"
        assert isfinite(incomplete[0]['spi'])
        assert incomplete[2]["status"] == "provisional"
        assert incomplete[2]["missing_days"] == 1
        assert isfinite(incomplete[2]['spi'])


def test_spi_zero_probability_and_usdm_thresholds():
    service = DroughtService()
    assert service._gamma_spi(0, [0, 0, 0, *range(1, 28)]) == pytest.approx(-1.2815515655)
    assert service._gamma_spi(1, [2] * 30) is None
    for score, category in [(-0.499, "None"), (-0.5, "D0"), (-0.8, "D1"),
                            (-1.3, "D2"), (-1.6, "D3"), (-2.0, "D4")]:
        assert service._spi_category(score)[0] == category


@pytest.mark.asyncio
async def test_area_drought_uses_fixed_station_average_for_reporting_and_baseline(monkeypatch):
    codes = ["Airport5101", "Toa Ridge Wrcc"]
    monkeypatch.setattr(observations, "list_daily_station_codes", lambda _: codes)
    monkeypatch.setattr(stations, "get_all", lambda **_: [SimpleNamespace(code=code, status="active") for code in codes])

    # Each station has a different rainfall series. Omit one station on one reporting day.
    daily = {}
    for first, last in [(date(1990, 12, 1), date(2020, 12, 31)), (date(2024, 12, 1), date(2025, 12, 8))]:
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            airport = 2 + (day.year - 1990) * 0.1 if day.year < 2021 else 0.2
            daily[day] = (airport, 3 * airport)

    def query(station_codes, variable_code, start, end):
        assert variable_code == "precipitation"
        return [
            {"station_code": code, "local_date": day, "value": value, "unit": "mm"}
            for day, station_values in daily.items()
            if start <= day <= end
            for code, value in zip(codes, station_values, strict=True)
            if code in station_codes and (code, day) != (codes[1], date(2025, 12, 4))
        ]

    monkeypatch.setattr(observations, "get_multi_station_daily_observations", query)
    async with Client(mcp) as client:
        result = (await client.call_tool("calculate_area_drought", {
            "ending_month": "2025-11", "include_station_comparison": True,
        })).data
        assert result["station_codes"] == codes
        assert result["scope"] == "active_daily_rainfall_stations"
        spi = result["spi"]["results"]
        assert [row["timescale_months"] for row in spi] == [3, 6, 12]
        assert [row["historical_windows"] for row in spi] == [30, 30, 30]
        assert [row["rainfall_mm"] for row in spi] == pytest.approx([36.4, 73.2, 146])
        assert [row["spi_usdm_category"] for row in spi] == ["D4", "D4", "D4"]
        comparison = result["historical_comparison"]
        assert comparison["observed_rainfall_mm"] == pytest.approx(36.4)
        assert comparison["historical_mean_mm"] == pytest.approx(646.1)
        assert comparison["percentile"] == 0
        assert comparison["historical_windows"] == 30
        assert result["dry_spell"]["longest_confirmed_run_days"] == 91
        assert [row["station_code"] for row in result["station_analyses"]] == codes
        stations_compared = result["station_comparison"]
        assert [row["rainfall_mm"] for row in stations_compared["rows"]] == pytest.approx([18.2, 54.6])
        assert [row["rainfall_percentile"] for row in stations_compared["rows"]] == [0, 0]
        assert stations_compared["station_extremes"]["rainfall_percentile"] == {
            "value": 0, "station_codes": codes,
        }
        assert stations_compared["station_extremes"]["rainfall_mm"]["station_codes"] == [codes[0]]
        assert stations_compared["station_extremes"]["longest_confirmed_dry_spell_days"]["station_codes"] == codes

        dates = {"start_date": "2025-12-01", "end_date": "2025-12-08"}
        gap = (await client.call_tool(
            "calculate_area_drought", {**dates, "include_station_comparison": True},
        )).data
        assert gap["spi"]["ending_month"] == "2025-11"
        assert gap["dry_spell"]["missing_days"] == 1
        assert gap["dry_spell"]["longest_confirmed_run_days"] == 4
        assert gap["historical_comparison"]["observed_rainfall_mm"] == pytest.approx(3)
        assert gap["historical_comparison"]["percentile"] == 0
        assert gap["station_comparison"]["rows"][1]["rainfall_mm"] == pytest.approx(4.2)
        assert gap["station_comparison"]["rows"][1]["rainfall_percentile"] == 0
        assert gap["station_comparison"]["station_extremes"]["rainfall_percentile"]["station_codes"] == codes
        assert gap["station_comparison"]["station_extremes"]["longest_confirmed_dry_spell_days"] == {
            "value": 8, "station_codes": [codes[0]],
        }

        selected = (await client.call_tool(
            "calculate_area_drought", {"station_codes": ["NSTU", "Airport5101"], **dates},
        )).data
        assert selected["scope"] == "selected_stations"
        assert selected["station_codes"] == ["Airport5101"]
        assert selected["dry_spell"]["longest_confirmed_run_days"] == 8
        assert selected["historical_comparison"]["observed_rainfall_mm"] == pytest.approx(1.6)


def test_daily_totals_use_local_dates_and_exclude_invalid_or_subdaily_rows(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Station(id=1, code="A", name="A", category="weather", timezone="Pacific/Pago_Pago"))
        session.add(Variable(id=1, code="precipitation", name="Rain", unit="in"))
        for day, hour, interval, value, quality in [
            (1, 0, 86400, 0.1, "valid"),
            (1, 1, 3600, 5, "valid"),
            (2, 2, 86400, 3, "invalid"),
            (3, 3, 86400, 0.2, "valid"),
            (3, 4, 86400, 0.3, "valid"),
        ]:
            session.add(Observation(
                station_id=1, variable_id=1, local_date=date(2025, 1, day),
                observed_at=datetime(2025, 1, day + 1, hour, tzinfo=UTC),
                interval_seconds=interval, value=value, quality_flag=quality,
            ))
        session.commit()
    monkeypatch.setattr(observation_repository, "database", SimpleNamespace(session=lambda: Session(engine)))
    rows = observations.get_daily_observations("A", "precipitation", date(2025, 1, 1), date(2025, 1, 3))
    assert DroughtService().daily_rainfall(rows) == {date(2025, 1, 1): pytest.approx(2.54)}
    assert observations.list_daily_station_codes("precipitation") == ["A"]
    grouped = observations.get_multi_station_daily_observations(
        ["A"], "precipitation", date(2025, 1, 1), date(2025, 1, 3),
    )
    service = DroughtService()
    assert service.average_daily_rainfall(service.rainfall_by_station(grouped, ["A"])) == {
        date(2025, 1, 1): pytest.approx(2.54),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("hybrid", [False, True])
async def test_analytics_loads_skill_and_isolates_research(monkeypatch, hybrid):
    key = SecretStr("test-token" if hybrid else "")
    monkeypatch.setattr(settings, "brave_search_api_key", key)
    async def review(self, question, draft, messages):
        return NarrativeReview(issues=[], revised_summary=None, revised_detail_analysis=None)

    monkeypatch.setattr(AnalysisJudge, "review", review)
    requested_queries = []

    def search_response(request, *, timeout):
        requested_queries.extend(parse_qs(urlsplit(request.full_url).query)["q"])
        assert request.get_header("X-subscription-token") == "test-token"
        return BytesIO(b'{"web":{"results":[{"title":"Historical report","url":"https://example.gov/report"}]}}')

    monkeypatch.setattr(web_search, "urlopen", search_response)
    daily_rainfall = [0.0, 0.3, 2.0, 0.1]
    monkeypatch.setattr(observations, "get_series", lambda *_: [{"value": value} for value in daily_rainfall])
    dates = {"start": "2026-01-01", "end": "2026-01-05"}
    responses = [
        tool_call("read_file", file_path=DROUGHT_SKILL),
        tool_call("calculate_area_drought", include_station_comparison=True),
        tool_call("get_observations", station_code="Airport5101", variable_code="precip", **dates),
        tool_call("calculate_longest_dry_run", daily_precip_mm=daily_rainfall),
    ]
    if hybrid:
        responses.append(tool_call("task", subagent_type="researcher", description="Find public drought history"))
    responses.append(tool_call(
        "AnalysisDraft",
        summary="The area and station reports show no comparable baseline.",
        summary_table={"columns": ["Scope", "Rainfall (mm)"], "rows": [["Area", 2.4], ["Airport5101", 2.4]]},
        detail_analysis="Two consecutive days were below 1 mm.",
        detail_table={"columns": ["Station", "Dry spell (days)"], "rows": [["Airport5101", 2]]},
        charts=[{"title": "Rainfall by scope", "table": "summary_table",
                 "kind": "bar", "x": "Scope", "y": "Rainfall (mm)"}],
    ))

    analytics_model = ScriptedModel(responses=responses)
    research_model = ScriptedModel(responses=[
        tool_call("web_search_tool", query="American Samoa historical drought"),
        AIMessage(content="Historical report at https://example.gov/report"),
    ])
    monkeypatch.setattr(
        ModelFactory, "get",
        lambda effort: research_model if effort == settings.research_effort else analytics_model,
    )

    async with Client(mcp) as client:
        @tool
        def calculate_area_drought(include_station_comparison: bool) -> dict:
            """Assess the area before comparing individual stations."""
            assert include_station_comparison
            return {"area_rainfall_mm": 2.4, "station_comparison": {"Airport5101": 2.4}}

        @tool
        async def get_observations(station_code: str, variable_code: str, start: str, end: str) -> list:
            """Retrieve local rainfall observations."""
            return (await client.call_tool("get_observations", {
                "station_code": station_code, "variable_code": variable_code, "start": start, "end": end,
            })).data

        @tool
        async def calculate_longest_dry_run(daily_precip_mm: list[float]) -> int:
            """Calculate the longest dry run."""
            return (await client.call_tool("calculate_longest_dry_run", {"daily_precip_mm": daily_precip_mm})).data

        question = (
            "Compare NSTU's dry period with a documented historical drought." if hybrid
            else "Does NSTU show evidence of unusually dry conditions?"
        )
        result = await AnalyticsAgent([calculate_area_drought, get_observations, calculate_longest_dry_run], drought_assessment=True, research_enabled=hybrid, charts_requested=True).ainvoke(question)

    tool_messages = {message.name: message for message in result["messages"] if isinstance(message, ToolMessage)}
    assert "measured, comparable baseline" in tool_messages["read_file"].text
    assert list(tool_messages).index("calculate_area_drought") < list(tool_messages).index("get_observations")
    assert "0.3" in tool_messages["get_observations"].text
    assert tool_messages["calculate_longest_dry_run"].text == "2"
    assert ("task" in tool_messages) == hybrid
    assert "web_search_tool" not in tool_messages
    if hybrid:
        assert "https://example.gov/report" in tool_messages["task"].text
        assert requested_queries == ["American Samoa historical drought"]
    else:
        assert requested_queries == []
    answer = result["structured_response"]
    assert isinstance(answer, AnalysisAnswer)
    assert answer.visualizations[0].figure["data"][0]["y"] == [2.4, 2.4]
    assert AnswerAgent().invoke(answer).content.count("## ") == 5


def test_routed_hydrology_analysis_has_tables_and_renderable_chart(monkeypatch, tmp_path, capsys):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph
    from scripts import analysis_output

    async def review(self, question, draft, messages):
        return NarrativeReview(
            issues=["The available readings do not establish a continuous trend."],
            revised_summary="The last observed reading was higher, with a gap in the series.",
            revised_detail_analysis=None,
        )

    monkeypatch.setattr(AnalysisJudge, "review", review)

    @tool
    def get_streamflow() -> list:
        """Retrieve fixture streamflow readings."""
        return [["2025-01-01", 1.2], ["2025-01-02", None], ["2025-01-03", 2.5]]

    model = ScriptedModel(responses=[
        tool_call("get_streamflow"),
        tool_call(
            "AnalysisDraft",
            summary="Streamflow was higher in the last available reading.",
            summary_table={"columns": ["Metric", "Streamflow (m³/s)"], "rows": [["Latest observation", 2.5]]},
            detail_analysis="The series has one missing day.",
            detail_table={"columns": ["Date", "Streamflow (m³/s)"], "rows": get_streamflow.invoke({})},
            charts=[{"title": "Daily streamflow", "table": "detail_table",
                     "kind": "line", "x": "Date", "y": "Streamflow (m³/s)"}],
        ),
    ])
    monkeypatch.setattr(settings, "brave_search_api_key", SecretStr(""))
    monkeypatch.setattr(ModelFactory, "get", lambda effort: model)
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="analytic", intent="ANALYTICAL", data_required=True, visualization_required=True,
        rationale="Interpretation requires observations.",
    )))

    async def run_analysis(messages, decision=None):
        result = await AnalyticsAgent([get_streamflow], charts_requested=decision.visualization_required).ainvoke(messages[-1].text, history=messages[:-1])
        return result["structured_response"]

    monkeypatch.setattr(nodes, "_run_analysis", run_analysis)
    result = graph.invoke(
        {"messages": [{"role": "user", "content": "Analyze the streamflow response."}]},
        config={"configurable": {"thread_id": "test-hydrology-report"}},
    )
    answer = AnalysisAnswer.model_validate(result["analysis_answer"])
    chat_answer = ChatAnswer.model_validate(result["chat_answer"])
    trace = answer.visualizations[0].figure["data"][0]
    assert trace["y"] == [1.2, None, 2.5]
    assert trace["connectgaps"] is False
    assert answer.detail_table.rows[1][1] is None
    assert answer.summary == "The last observed reading was higher, with a gap in the series."
    assert "## Detailed Data Table" in result["messages"][-1].text
    assert chat_answer.visualizations == answer.visualizations
    assert chat_answer.content == result["messages"][-1].text

    monkeypatch.setattr(analysis_output, "mkdtemp", lambda **_: str(tmp_path))
    analysis_output.print_chat_answer(chat_answer)
    figure_path = tmp_path / "figure-1.html"
    assert "Daily streamflow" in figure_path.read_text(encoding="utf-8")
    assert figure_path.as_uri() in capsys.readouterr().out
