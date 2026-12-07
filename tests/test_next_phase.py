import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from deepagents.middleware.skills import _parse_skill_metadata
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import SecretStr
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ai_drought_agent.app.agents.explore_agent import ExploreAgent
from ai_drought_agent.app.agents.routers.router_agent import RouterAgent
from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.agents.skills import load_skill
from ai_drought_agent.app.config import model_factory
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
from ai_drought_agent.app.database.repositories import observation_repository, station_repository, variable_repository
from ai_drought_agent.app.graph import nodes
from ai_drought_agent.app.graph.activity import stream_graph_activity
from ai_drought_agent.app.graph.workflow import graph
from ai_drought_agent.mcp_server import server


@pytest.fixture
def station_data(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            Station(id=1, code="Airport5101", name="Airport", timezone="Pacific/Pago_Pago", category="weather"),
            Station(id=2, code="Toa Ridge Wrcc", name="Ridge", timezone="Pacific/Pago_Pago", category="weather"),
            Station(id=3, code="Missing", name="Missing", timezone="Pacific/Pago_Pago", category="weather"),
            Station(id=4, code="Empty", name="Empty", timezone="Pacific/Pago_Pago", category="weather"),
            Station(id=5, code="Retired", name="Retired", timezone="Pacific/Pago_Pago", category="weather", status="inactive"),
            Variable(id=1, code="precipitation", name="Rainfall", unit="mm"),
        ])
        for station_id, values in [(1, [3, 7]), (2, [6, 4]), (3, [8]), (5, [90, 90])]:
            for day, value in enumerate(values, 1):
                session.add(Observation(
                    station_id=station_id, variable_id=1, value=value, interval_seconds=86400,
                    local_date=date(2025, 1, day), observed_at=datetime(2025, 1, day + 1),
                    quality_flag="valid",
                ))
        # An overlapping subdaily observation must never inflate the rainfall total.
        session.add(Observation(
            station_id=1, variable_id=1, value=99, interval_seconds=3600,
            local_date=date(2025, 1, 1), observed_at=datetime(2025, 1, 2),
            quality_flag="valid",
        ))
        session.add(Observation(
            station_id=1, variable_id=1, value=5, interval_seconds=86400,
            local_date=date(2023, 1, 1), observed_at=datetime(2023, 1, 2), quality_flag="valid",
        ))
        session.commit()
    monkeypatch.setattr(observation_repository, "database", SimpleNamespace(session=lambda: Session(engine)))
    monkeypatch.setattr(station_repository, "database", SimpleNamespace(session=lambda: Session(engine)))
    monkeypatch.setattr(variable_repository, "database", SimpleNamespace(session=lambda: Session(engine)))
    monkeypatch.setattr(server.stations, "get_all", lambda **_: [
        SimpleNamespace(code="Airport5101", status="active"), SimpleNamespace(code="Toa Ridge Wrcc", status="active"),
        SimpleNamespace(code="Missing", status="active"), SimpleNamespace(code="Empty", status="active"),
        SimpleNamespace(code="Retired", status="inactive"),
    ])
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    yield statements
    engine.dispose()


@pytest.mark.asyncio
async def test_mcp_station_comparison_and_batch_samples_use_one_query(station_data, monkeypatch):
    async with Client(server.mcp) as client:
        result = (await client.call_tool("compare_station_rainfall", {
            "station_codes": ["NSTU", "toap6", "Missing"],
            "start_date": "2025-01-01", "end_date": "2025-01-02",
        })).data
        assert len(station_data) == 1
        assert result["most_rainfall_stations"] == ["Airport5101", "Toa Ridge Wrcc"]
        assert result["rows"][1]["rainfall_mm"] == 8
        assert result['rows'][1]['day_coverage_pct'] == 50
        assert result["rows"][1]["missing_days"] == 1
        assert result["rows"][0]["rainfall_mm"] == 10

        station_data.clear()
        monkeypatch.setattr(settings, "max_rows", 1)
        samples = (await client.call_tool("get_observation_samples", {
            "station_codes": ["NSTU", "toap6", "Missing"], "variable_code": "rainfall",
            "start": "2025-01-02T00:00:00Z", "end": "2025-01-04T00:00:00Z",
        })).data
        assert len(station_data) == 1
        assert [row["station_code"] for row in samples["samples"]] == ["Airport5101", "Missing", "Toa Ridge Wrcc"]
        assert [row["truncated"] for row in samples["samples"]] == [True, False, True]
        assert all(len(row["rows"]) == 1 for row in samples["samples"])


def test_all_role_skills_parse_with_the_framework():
    for name in ("explorer", "analysis", "visualization", "conversational", "research", "drought-assessment"):
        text, body = load_skill(name)
        assert body.strip()
        metadata = _parse_skill_metadata(text, f"/skills/{name}/SKILL.md", name)
        assert metadata is not None
        assert metadata["name"] == name


class ScriptedModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_availability_summary_returns_full_bounds_without_year_expansion(station_data):
    result = server.get_data_availability(variable_code='rainfall', limit=1)
    assert result['detail'] == 'summary'
    assert result['first_date'] == date(2023, 1, 1)
    assert result['last_date'] == date(2025, 1, 2)
    assert len(result['rows']) == 1
    assert 'year' not in result['rows'][0]
    assert result['next_offset'] == 1
    assert result['total_rows'] == 5
    assert result['stations_without_records'] == ['Empty']
    next_page = server.get_data_availability(variable_code='rainfall', offset=1, limit=1)
    assert next_page['first_date'] == result['first_date']
    assert next_page['rows'] != result['rows']


def test_availability_cadence_returns_only_distinct_intervals(station_data):
    result = server.get_data_availability(variable_code='rainfall', detail='cadence')
    assert result['cadences_seconds'] == [3600, 86400]
    assert len(result['rows']) == 2
    assert result['next_offset'] is None
    assert all('year' not in row and 'station_code' not in row for row in result['rows'])
    assert [row['record_count'] for row in result['rows']] == [1, 8]
    with pytest.raises(ValueError, match='limit'):
        server.get_data_availability(limit=101)
    with pytest.raises(ValueError, match='offset'):
        server.get_data_availability(offset=-1)


def test_availability_bounds_returns_one_aggregate_not_station_inventory(station_data):
    result = server.get_data_availability(variable_code='rainfall', detail='bounds')
    assert result['rows'] == [{'first_date': date(2023, 1, 1), 'last_date': date(2025, 1, 2)}]
    assert result['first_date'] == date(2023, 1, 1)
    assert result['last_date'] == date(2025, 1, 2)
    assert result['total_rows'] == 1


def test_availability_empty_summary_and_cadence(station_data):
    for detail in ['summary', 'bounds', 'cadence', 'yearly']:
        result = server.get_data_availability(station_codes=['Empty'], detail=detail)
        assert result['rows'] == []
        assert result['first_date'] is None and result['last_date'] is None
        assert result['cadences_seconds'] == []
        assert result['stations_without_records'] == ['Empty']


@pytest.mark.parametrize('question,chart_type', [
    ('Draw data availability by year for each station.', 'bar'),
    ('Draw a heatmap of available rainfall data by year for all stations', 'heatmap'),
])
def test_explorer_delegates_availability_chart_and_emits_skill_events(station_data, monkeypatch, question, chart_type):
    # Retrieve real fixture coverage once, then give those records to the visualization delegate.
    availability = server.get_data_availability(variable_code="precipitation", detail="yearly")
    rows = availability["rows"]
    assert availability["stations_without_records"] == ["Empty"]
    assert any(row["year"] == 2024 and row["record_count"] == 0 for row in rows)
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "chart", "name": "visualize_availability", "args": {
            "rows": [{**row, "first_date": None, "last_date": None} for row in rows],
        }}]),
        AIMessage(content="Here is the recorded availability by year."),
    ])
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="explore", intent="EXPLORE", visualization_required=True, rationale="Availability discovery.",
    )))
    config = {"configurable": {"thread_id": f"coverage-delegation-{chart_type}"}}
    activities = list(stream_graph_activity(
        graph, {"messages": [("user", question)]}, config,
    ))
    assert {event["node"] for event in activities if event["activity"] == "skill"} >= {"explorer", "visualization"}
    result = graph.get_state(config).values
    figures = result["chat_answer"]["visualizations"]
    assert len(figures) == 1
    traces = figures[0]['figure']['data']
    assert traces[0]['type'] == chart_type
    if chart_type == 'heatmap':
        assert any(0 in values for values in traces[0]['z'])
    else:
        assert any(0 in trace['y'] for trace in traces)
    assert result['messages'][-1].text == result['chat_answer']['content']


def test_all_station_heatmap_over_1000_cells_uses_one_aggregate_query(station_data, monkeypatch):
    with observation_repository.database.session() as session:
        for station_id in range(10, 30):
            session.add(Station(id=station_id, code=f'LongHistory{station_id}', name=f'Long history {station_id}',
                                timezone='Pacific/Pago_Pago', category='weather'))
            for year in (1966, 2026):
                session.add(Observation(station_id=station_id, variable_id=1, value=1,
                    interval_seconds=86400, local_date=date(year, 1, 1),
                    observed_at=datetime(year, 1, 2), quality_flag='valid'))
        session.commit()
    monkeypatch.setattr(ModelFactory, 'get', Mock(return_value=ScriptedModel(responses=[AIMessage(content='unused')])))
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route='explore', intent='EXPLORE', explore_operation='availability',
        visualization_required=True, rationale='Yearly availability heatmap')))
    station_data.clear()
    config = {'configurable': {'thread_id': 'large-yearly-heatmap'}}
    events = list(stream_graph_activity(graph, {'messages': [('user',
        'Draw a heatmap of available rainfall data by year for all stations')]}, config))
    result = graph.get_state(config).values
    assert result['availability_result']['status'] == 'ok'
    assert len(result['availability_result']['rows']) > 1000
    trace = result['chat_answer']['visualizations'][0]['figure']['data'][0]
    assert trace['type'] == 'heatmap'
    assert trace['x'] == list(range(1966, 2027))
    index = next(i for i, label in enumerate(trace['y']) if label.startswith('LongHistory10 /'))
    assert trace['z'][index] == [1] + [0] * 59 + [1]
    assert sum('GROUP BY' in statement for statement in station_data) == 1
    assert sum(event['activity'] == 'tool' and event['node'] == 'get_data_availability' for event in events) == 1
    assert '| Station' not in result['chat_answer']['content']


def test_model_transports_are_closed_before_each_invocation_loop_exits(monkeypatch):
    created = []
    class Transport:
        def __init__(self, **kwargs):
            self.owner = asyncio.get_running_loop()
            self.closed = False
            created.append(self)

        async def aclose(self):
            assert asyncio.get_running_loop() is self.owner
            self.closed = True

    monkeypatch.setattr(model_factory, "DefaultAsyncHttpxClient", Transport)
    monkeypatch.setattr(settings, "model_provider", "jetstream")
    initialize = Mock(return_value=SimpleNamespace())
    monkeypatch.setattr(model_factory, "init_chat_model", initialize)

    async def invocation(fail=False):
        async with ModelFactory.async_session():
            ModelFactory.get("medium")
            async with ModelFactory.async_session():
                ModelFactory.get("high")
            assert not created[-1].closed
            if fail:
                raise ValueError("fixture failure")

    asyncio.run(invocation())
    with pytest.raises(ValueError, match="fixture failure"):
        asyncio.run(invocation(fail=True))
    assert len(created) == 4
    assert all(client.closed for client in created)
    assert created[0].owner is not created[2].owner
    assert initialize.call_args.kwargs["http_async_client"] is created[-1]


def test_openai_model_can_run_on_two_consecutive_event_loops(monkeypatch):
    import httpx2 as httpx
    from openai import DefaultAsyncHttpxClient

    created = []

    def handler(request):
        return httpx.Response(200, json={
            "id": "fixture-completion", "object": "chat.completion", "created": 0,
            "model": "fixture",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": "Fixture response",
            }}],
        })

    def new_client(**kwargs):
        client = DefaultAsyncHttpxClient(transport=httpx.MockTransport(handler), **kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(model_factory, "DefaultAsyncHttpxClient", new_client)
    monkeypatch.setattr(settings, "model_provider", "jetstream")
    monkeypatch.setattr(ModelFactory, "_models", {"medium": "fixture"})

    async def invoke():
        async with ModelFactory.async_session():
            response = await ModelFactory.get("medium").ainvoke("Synthetic loop regression check.")
            assert response.text == "Fixture response"

    asyncio.run(invoke())
    asyncio.run(invoke())
    assert len(created) == 2
    assert all(client.is_closed for client in created)


@pytest.mark.asyncio
async def test_drought_calculations_exclude_inactive_stations_and_allow_historical_totals(station_data):
    async with Client(server.mcp) as client:
        report = (await client.call_tool("calculate_area_drought", {"ending_month": "2025-01"})).data
        assert "Retired" not in report["station_codes"]
        assert report["scope"] == "active_daily_rainfall_stations"
        for name, arguments in [
            ("calculate_spi", {"station_code": "Retired", "ending_month": "2025-01"}),
            ("compare_historical_rainfall", {
                "station_code": "Retired", "start_date": "2025-01-01", "end_date": "2025-01-02",
            }),
            ("calculate_area_drought", {"station_codes": ["Retired"], "ending_month": "2025-01"}),
        ]:
            with pytest.raises(ToolError, match="[Ii]nactive"):
                await client.call_tool(name, arguments)
        historic = (await client.call_tool("compare_station_rainfall", {
            "station_codes": ["Retired"], "start_date": "2025-01-01", "end_date": "2025-01-02",
        })).data
        assert historic["rows"][0]["rainfall_mm"] == 180
        assert "percentile" not in historic["rows"][0]


def test_historical_event_question_uses_research_without_database_or_analysis_skills(monkeypatch):
    from ai_drought_agent.app.tools import web_search

    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "search", "name": "web_search_tool", "args": {
            "query": "American Samoa last major drought official report",
        }}]),
        AIMessage(content="", tool_calls=[{"id": "research", "name": "ResearchAnswer", "args": {
            "summary": "A historical report documents a drought event.",
            "sources": [{"title": "Historical report", "url": "https://example.gov/report",
                         "finding": "The report documents the event dates."}],
            "limitations": ["This fixture cannot establish that the event was the most recent."],
        }}]),
    ])
    monkeypatch.setattr(settings, "brave_search_api_key", SecretStr("fixture-key"))
    monkeypatch.setattr(ModelFactory, "get", Mock(return_value=model))
    monkeypatch.setattr(web_search, "_search", lambda *_: [
        {"title": "Historical report", "url": "https://example.gov/report", "snippet": "Dated historical evidence."},
    ])
    monkeypatch.setattr(nodes, "RouterAgent", lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route="research", intent="KNOWLEDGE", data_required=False, web_required=True,
        rationale="A published historical event lookup.",
    )))
    monkeypatch.setattr(server.stations, "get_all", Mock(side_effect=AssertionError("Database was queried")))
    config = {"configurable": {"thread_id": "historical-research-only"}}
    events = list(stream_graph_activity(
        graph, {"messages": [("user", "When was the last major drought?")]}, config,
    ))
    assert {event["node"] for event in events if event["activity"] == "skill"} == {"research"}
    assert any(event["node"] == "web_search_tool" for event in events if event["activity"] == "tool")
    values = graph.get_state(config).values
    assert values["analysis_answer"] is None
    assert "https://example.gov/report" in values["chat_answer"]["content"]


def test_analytics_applies_only_requested_skills(monkeypatch):
    from ai_drought_agent.app.agents import analytics_agent

    applied = []
    original = analytics_agent.load_skill

    def track(name, **kwargs):
        if kwargs.get("announce", True):
            applied.append(name)
        return original(name, **kwargs)

    monkeypatch.setattr(analytics_agent, "load_skill", track)
    monkeypatch.setattr(analytics_agent, "create_deep_agent", Mock())
    monkeypatch.setattr(settings, "brave_search_api_key", SecretStr("fixture-key"))
    monkeypatch.setattr(ModelFactory, "get", Mock())
    analytics_agent.AnalyticsAgent([], research_enabled=True)
    assert applied == ["analysis"]
    applied.clear()
    analytics_agent.AnalyticsAgent([], drought_assessment=True, research_enabled=True)
    assert applied == ["drought-assessment", "analysis"]
