"""Percentage semantics and diverse real query paths, without paid model calls."""
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from ai_drought_agent.app.services import availability_metrics as metrics
from ai_drought_agent.app.services.chat_availability_service import ChatAvailabilityService, availability_detail
from ai_drought_agent.app.database.models import Observation, Station
from ai_drought_agent.app.database.repositories import observation_repository
from ai_drought_agent.app.tools import database_tools
from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent, VisualizationDataError
from ai_drought_agent.app.config.model_factory import ModelFactory
from test_chat_observations import database
from test_visualization_availability import CatalogClient, immediate, row

EXACT = 'Draw a heatmap of available rainfall data in percentage by year for all weather stations'


@pytest.fixture
def coverage(database, monkeypatch):
    monkeypatch.setattr(metrics, 'local_today', lambda: date(2026, 12, 6))
    monkeypatch.setattr(observation_repository, 'local_today', lambda: date(2026, 12, 6))
    with Session(database) as session:
        session.add_all([
            Station(id=3, code='Stream', name='Stream', category='stream', status='active', timezone='Pacific/Pago_Pago'),
            Station(id=4, code='Retired', name='Retired', category='weather', status='inactive', timezone='Pacific/Pago_Pago'),
        ])
        for station, day, hour in [(1, 28, 11), (1, 29, 11), (1, 29, 12), (3, 28, 11), (4, 28, 11)]:
            session.add(Observation(station_id=station, variable_id=1, interval_seconds=86400,
                                    local_date=date(2024, 2, day), observed_at=datetime(2024, 2, day, hour),
                                    value=0.0, quality_flag='partial'))
        session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                                local_date=date(2024, 3, 1), observed_at=datetime(2024, 3, 1, 11),
                                value=99., quality_flag='invalid'))
        session.commit()
    return ChatAvailabilityService(database_tools.stations, database_tools.variables, database_tools.observations)


def test_exact_prompt_uses_unique_days_leap_years_and_weather_scope(coverage):
    result = coverage.run(EXACT, availability_detail(EXACT), for_chart=True)
    assert result.status == 'ok' and result.metric == 'available_percent'
    assert set(result.station_codes) == {'Aasu Uh', 'Afono Uh', 'Retired'}
    leap = next(r for r in result.rows if r['year'] == 2024 and r['interval_seconds'] == 86400)
    assert leap['record_count'] == 3 and leap['observed_days'] == 2
    assert leap['expected_days'] == 366
    assert leap['available_percent'] == pytest.approx(200 / 366)
    current = next(r for r in result.rows if r['year'] == 2026 and r['interval_seconds'] == 86400)
    assert current['observed_days'] == 31 and current['expected_days'] == 339
    assert current['available_percent'] == pytest.approx(3100 / 339)
    chart = VisualizationAgent.availability_figure(result.rows, kind='heatmap', metric=result.metric,
                                                 station_codes=result.station_codes)
    assert chart.figure['data'][0]['zmax'] == 100
    assert all('Stream' not in label for label in chart.figure['data'][0]['y'])


@pytest.mark.parametrize('question, metric, kind', [
    (EXACT, 'available_percent', 'heatmap'),
    ('Plot annual rainfall availability as percentages for all weather stations', 'available_percent', 'bar'),
    ('Make a heat map of rainfall coverage % per year for active weather stations', 'available_percent', 'heatmap'),
    ('Draw a line graph of yearly missing rainfall data percentage for all weather stations', 'missing_percent', 'line'),
    ('Graph annual rainfall completeness for all weather stations from 2024 to 2026', 'available_percent', 'bar'),
    ('Show a heatmap of annual rainfall availability for all stations', 'records', 'heatmap'),
    ('Plot a bar chart of rainfall availability by year for inactive weather stations', 'records', 'bar'),
    ('Plot yearly rainfall availability percentage for all stream stations', 'available_percent', 'bar'),
    ('Draw a heatmap of rainfall coverage percentage at Aasu for 2024', 'available_percent', 'heatmap'),
    ('Plot a line chart of rainfall coverage by year for all stations since 2024', 'records', 'line'),
])
def test_varied_availability_requests_preserve_metric_and_chart(coverage, question, metric, kind):
    assert availability_detail(question) == 'yearly'
    result = coverage.run(question, 'yearly', for_chart=True)
    assert result.status == 'ok', result.notice
    assert result.metric == metric
    assert metrics.chart_kind(question) == kind
    figure = VisualizationAgent.availability_figure(result.rows, kind=kind, metric=metric,
        station_codes=result.station_codes, year_bounds=metrics.year_bounds(question)).figure
    assert figure['data'][0]['type'] == ('scatter' if kind == 'line' else kind)
    if 'stream stations' in question:
        assert result.station_codes == ['Stream']
    if 'inactive weather' in question:
        assert result.station_codes == ['Retired'] or result.status == 'empty'


@pytest.mark.parametrize('phrase, expected', [
    ('last 5 years', (2022, 2026)), ('past five years', (2022, 2026)),
    ('last 5 complete years', (2021, 2025)), ('previous 3 years', (2023, 2025)),
    ('this year', (2026, 2026)), ('last year', (2025, 2025)),
    ('since 2020', (2020, 2026)), ('after 2020', (2021, 2026)),
    ('from 2020 to 2024', (2020, 2024)), ('in 2024', (2024, 2024)),
])
def test_relative_and_explicit_years_are_independent_of_percentage(coverage, phrase, expected):
    assert metrics.year_bounds('Plot yearly availability percentage ' + phrase) == expected


def test_current_incomplete_day_and_future_readings_do_not_enter_percentage(coverage, database):
    with Session(database) as session:
        for day in [6, 7]:
            session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                local_date=date(2026, 12, day), observed_at=datetime(2026, 12, day, 11),
                value=2., quality_flag='valid'))
        session.commit()
    result = coverage.run(EXACT, 'yearly', for_chart=True)
    current = next(r for r in result.rows if r['year'] == 2026 and r['interval_seconds'] == 86400)
    assert current['observed_days'] == 31 and current['record_count'] == 31


def test_missing_is_complement_and_future_year_is_undefined(coverage):
    rows = metrics.add_day_coverage([row(year=2024, count=3) | {'observed_days': 2}])
    available = metrics.metric_value(rows[0], 'available_percent')
    missing = metrics.metric_value(rows[0], 'missing_percent')
    assert available + missing == pytest.approx(100)
    fig = VisualizationAgent.availability_figure(rows, kind='heatmap', metric='missing_percent',
                                                 year_bounds=(2024, 2027)).figure
    assert fig['data'][0]['z'][0][-1] is None
    assert fig['data'][0]['z'][0][1:3] == [100., 100.]


def test_percentage_requires_real_distinct_day_evidence(coverage):
    with pytest.raises(VisualizationDataError, match='distinct observed-day'):
        VisualizationAgent.availability_figure([row()], metric='available_percent')
    damaged = metrics.add_day_coverage([row(year=2024, count=3) | {'observed_days': 2}])
    damaged[0]['available_percent'] = 95.
    with pytest.raises(VisualizationDataError, match='disagrees'):
        VisualizationAgent.availability_figure(damaged, metric='available_percent')


def test_direct_visualization_mcp_requests_percentage_evidence(coverage):
    rows = metrics.add_day_coverage([row(year=2024, count=3) | {'observed_days': 2}])
    class Client(CatalogClient):
        async def call_tool(self, name, args):
            if name == 'list_stations':
                self.calls.append((name, args))
                return SimpleNamespace(data=[dict(code='Aasu Uh', name='Aasu Uh', status='active', category='weather')])
            return await super().call_tool(name, args)
    client = Client([dict(detail='yearly', rows=rows, next_offset=None)])
    answer = immediate(VisualizationAgent(client)._ainvoke(EXACT))
    assert client.calls[-1][1]['include_days'] is True
    assert answer.visualizations[0].figure['data'][0]['z'][0] == [pytest.approx(200 / 366)]
    assert 'calendar days' in answer.notes[0]


@pytest.mark.parametrize('question', [EXACT, 'Draw a heatmap of available rainfall data by year for all stations'])
def test_real_graph_explorer_retains_percentage_and_count_figures(coverage, monkeypatch, question):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph
    from ai_drought_agent.app.agents.routers.schemas import RouteDecision
    class Model(FakeMessagesListChatModel):
        def bind_tools(self, *args, **kwargs):
            return self
        def _generate(self, *args, **kwargs):
            pytest.fail('Do not generate another model response after deterministic availability')
    monkeypatch.setattr(ModelFactory, 'get', lambda effort: Model(responses=[AIMessage(content='unused')]))
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route='visualize', intent='VISUALIZATION', visualization_required=True, rationale='Reproduce wrong route')))
    result = graph.invoke({'messages': [('user', question)]},
                         {'configurable': {'thread_id': 'coverage-metric-' + str(hash(question))}})
    assert result['route'].route == 'explore'
    assert result['availability_result']['status'] == 'ok'
    metric = 'available_percent' if question == EXACT else 'records'
    assert result['availability_result']['metric'] == metric
    assert result['chat_answer']['visualizations'][0]['figure']['data'][0]['type'] == 'heatmap'
    assert ('calendar days' if question == EXACT else 'not rainfall amounts') in result['chat_answer']['content']


@pytest.mark.parametrize('question', ['What variables are available?', 'List available weather stations',
                                     'What data do you have?'])
def test_catalog_discovery_is_not_misclassified_as_yearly_coverage(question):
    assert availability_detail(question) is None


@pytest.mark.asyncio
async def test_real_in_process_mcp_exposes_distinct_day_evidence(coverage):
    from fastmcp import Client
    from ai_drought_agent.mcp_server import server
    async with Client(server.mcp) as client:
        result = (await client.call_tool('get_data_availability', {
            'station_codes': ['Aasu Uh'], 'variable_code': 'precipitation',
            'detail': 'yearly', 'include_days': True,
        })).data
    leap = next(r for r in result['rows'] if r['year'] == 2024 and r['interval_seconds'] == 86400)
    assert leap['observed_days'] == 2 and leap['expected_days'] == 366
    assert leap['available_percent'] == pytest.approx(200 / 366)
