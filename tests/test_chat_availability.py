from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ai_drought_agent.app.agents.routers.schemas import RouteDecision
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.database.models import Observation, Station
from ai_drought_agent.app.services.chat_availability_service import ChatAvailabilityService, availability_detail
from test_chat_observations import database


def station_row(code, first):
    return {'station_code': code, 'variable_code': 'precipitation', 'unit': 'mm',
            'interval_seconds': 86400, 'record_count': 25,
            'first_date': first, 'last_date': date(2026, 11, 27)}


@pytest.fixture
def service():
    stations = Mock()
    stations.get_all.return_value = [SimpleNamespace(code=code, name=code, status=status) for code, status in [
        ('Aasu Uh', 'active'), ('Airport5101', 'active'), ('Empty', 'active'), ('Retired', 'inactive')]]
    variables = Mock()
    variables.get_all.return_value = [SimpleNamespace(code='precipitation', name='Rainfall', unit='mm')]
    service = ChatAvailabilityService(stations, variables, Mock())
    service._fetch = Mock(return_value={
        'first_date': date(1966, 4, 1), 'last_date': date(2026, 11, 27), 'next_offset': None,
        'rows': [station_row('Aasu Uh', date(2017, 4, 25)), station_row('Airport5101', date(1966, 4, 1))],
        'stations_without_records': ['Empty'],
    })
    return service


def test_station_table_uses_summary_and_own_dates_not_network_bounds(service):
    question = 'Show the rainfall coverage in all active stations in a table'
    result = service.run(question, availability_detail(question))
    assert result.status == 'ok'
    service._fetch.assert_called_once_with(['Aasu Uh', 'Airport5101', 'Empty'], 'precipitation', 'summary', 0)
    answer = service.render(result)
    aasu = next(line for line in answer.splitlines() if line.startswith('| Aasu Uh'))
    assert '2017-04-25' in aasu and '1966-04-01' not in aasu
    assert 'Empty' in answer and 'no matching records' in answer
    assert 'continuous coverage' in answer


def test_bounds_only_evidence_cannot_be_used_for_station_table(service):
    service._fetch.return_value['rows'] = [{'first_date': date(1966, 4, 1), 'last_date': date(2026, 11, 27)}]
    result = service.run('rainfall coverage in all active stations', 'summary')
    assert result.status == 'validation_failed'
    assert '| Aasu' not in service.render(result)


def test_all_pagination_pages_are_collected(service):
    page = service._fetch.return_value
    service._fetch.side_effect = [{**page, 'rows': page['rows'][:1], 'next_offset': 100},
                                 {**page, 'rows': page['rows'][1:]}]
    result = service.run('rainfall coverage in all active stations', 'summary')
    assert result.status == 'ok' and len(result.rows) == 2
    assert [call.args[-1] for call in service._fetch.call_args_list] == [0, 100]


def test_query_errors_are_not_empty_coverage(service):
    service._fetch.side_effect = SQLAlchemyError('private provider details')
    result = service.run('rainfall coverage for all active stations', 'summary')
    assert result.status == 'query_failed'
    assert 'private provider details' not in service.render(result)


def test_chart_size_limit_fails_without_partial_output_and_filters_years_first(service, monkeypatch):
    import ai_drought_agent.app.services.chat_availability_service as module
    monkeypatch.setattr(module, 'AVAILABILITY_CHART_ROW_LIMIT', 2)
    rows = [{**station_row('Aasu Uh', date(year, 1, 1)), 'year': year,
             'last_date': date(year, 1, 2)} for year in (2024, 2025, 2026)]
    service._fetch_chart = Mock(return_value={'rows': rows, 'stations_without_records': [], 'next_offset': None})
    result = service.run('Draw rainfall availability by year for all stations', 'yearly', for_chart=True)
    assert result.status == 'invalid_selection' and not result.rows
    assert 'chart exceeds 2 rows' in result.notice
    filtered = service.run('Draw rainfall availability by year for all stations from 2025 to 2026',
                           'yearly', for_chart=True)
    assert filtered.status == 'ok'
    assert [row['year'] for row in filtered.rows] == [2025, 2026]
    service._fetch.assert_not_called()


@pytest.mark.parametrize('question', ['rainfall coverage at Atlantis', 'rainfall coverage in 2026',
                                     'rainfall coverage percentage in all active stations'])
def test_unresolved_or_unsupported_filters_are_not_silently_ignored(service, question):
    result = service.run(question, 'summary')
    assert result.status == 'invalid_selection'
    service._fetch.assert_not_called()


@pytest.mark.parametrize('question,expected', [
    ('rainfall coverage in all active stations', 'summary'),
    ('date range of rainfall for each station', 'summary'),
    ('How far back does rainfall data go?', 'bounds'),
    ('Do you have hourly data or daily data?', 'cadence'),
    ('Draw data availability by year for each station.', 'yearly'),
    ('Give me rainfall at Aasu in January 2026', None),
])
def test_availability_scope_selection(question, expected):
    assert availability_detail(question) == expected


def test_graph_corrects_misclassified_coverage_and_renders_database_rows(database, monkeypatch):
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph
    with Session(database) as session:
        session.add(Station(id=3, code='Airport5101', name='Airport', timezone='Pacific/Pago_Pago',
                            category='weather', status='active'))
        session.add(Observation(station_id=3, variable_id=1, interval_seconds=86400,
                                local_date=date(1966, 4, 1), observed_at=datetime(1966, 4, 1, 11),
                                value=2.5, quality_flag='valid'))
        session.commit()

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, *args, **kwargs):
            return self
        def _generate(self, *args, **kwargs):
            pytest.fail('Availability evidence must be rendered without another model generation')

    monkeypatch.setattr(ModelFactory, 'get', lambda effort: Model(responses=[AIMessage(content='unused')]))
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route='explore', intent='EXPLORE', explore_operation='observations', rationale='Reproduce incorrect operation')))
    state = graph.invoke({'messages': [('user', 'Show the rainfall coverage in all active stations in a table')]},
                         config={'configurable': {'thread_id': 'coverage-evidence-test'}})
    result = state['availability_result']
    assert result['status'] == 'ok' and result['detail'] == 'summary'
    dates = {row['station_code']: row['first_date'] for row in result['rows']}
    assert dates == {'Aasu Uh': '2026-01-01', 'Airport5101': '1966-04-01'}
    assert 'Afono Uh' in state['chat_answer']['content']  # Explicit no-record station notice.


@pytest.mark.parametrize('year', [2023, Decimal('2023'), 2023.0])
def test_exact_heatmap_prompt_normalizes_database_years(service, year):
    from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent

    service.analysis.observations.data_availability.return_value = [
        {**station_row('Aasu Uh', date(2023, 1, 1)), 'year': year,
         'last_date': date(2023, 1, 25)},
        {**station_row('Aasu Uh', date(2025, 1, 1)), 'year': Decimal('2025'),
         'last_date': date(2025, 1, 25)},
    ]
    question = 'Draw a heatmap of available rainfall data by year for all stations'
    result = service.run(question, availability_detail(question), for_chart=True)
    assert result.status == 'ok'
    assert result.station_codes == ['Aasu Uh', 'Airport5101', 'Empty', 'Retired']
    assert [row['year'] for row in result.rows] == [2023, 2024, 2025]
    assert all(type(row['year']) is int for row in result.rows)
    assert result.rows[1]['record_count'] == 0 and result.rows[1]['first_date'] is None
    service.analysis.observations.data_availability.assert_called_once_with(
        result.station_codes, 'precipitation', by_year=True)
    chart = VisualizationAgent.availability_figure(
        result.rows, kind='heatmap', station_codes=result.station_codes)
    trace = chart.figure['data'][0]
    assert trace['type'] == 'heatmap' and trace['x'] == [2023, 2024, 2025]
    assert trace['z'][0] == [25, 0, 25]
    assert len(trace['y']) == 4  # Include inactive and no-record stations.


@pytest.mark.parametrize('year', [Decimal('2023.5'), True, '2023'])
def test_year_normalization_does_not_accept_invalid_years(service, year):
    service.analysis.observations.data_availability.return_value = [
        {**station_row('Aasu Uh', date(2023, 1, 1)), 'year': year,
         'last_date': date(2023, 1, 25)}]
    result = service.run('Draw rainfall availability by year for all stations',
                         'yearly', for_chart=True)
    assert result.status == 'validation_failed' and result.rows == []
