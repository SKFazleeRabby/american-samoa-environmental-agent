"""Exercise chart orchestration without a model server or network event loop."""
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from plotly.graph_objects import Figure
from pydantic import ValidationError

from ai_drought_agent.app.agents.answer_agent import AnswerAgent
from ai_drought_agent.app.agents.visualization_agent import (
    VisualizationAgent, VisualizationDataError, VisualizationPlan, _daily_values, _observation_day,
)
from ai_drought_agent.app.config.model_factory import ModelFactory
from ai_drought_agent.app.services.chat_availability_service import availability_detail


QUESTION = 'Draw a heatmap of available rainfall data by year for all stations'


def row(year=2023, count=8, station='Aasu Uh', cadence=86400):
    return dict(station_code=station, variable_code='precipitation', interval_seconds=cadence,
                year=year, record_count=count, first_date=f'{year}-01-01' if count else None,
                last_date=f'{year}-01-02' if count else None)


def immediate(coroutine):
    """Fake I/O completes synchronously; any real suspension is a test failure."""
    try:
        coroutine.send(None)
    except StopIteration as done:
        return done.value
    finally:
        coroutine.close()
    raise AssertionError('Unexpected real asynchronous I/O')


class CatalogClient:
    def __init__(self, pages=None):
        self.calls = []
        self.pages = deepcopy(pages or [dict(detail='yearly', rows=[row(), row(2025, 4)], next_offset=None)])

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == 'list_stations':
            data = [dict(code='Aasu Uh', name='Aasu Uh', status='active'),
                    dict(code='Empty', name='Empty', status='inactive')]
        elif name == 'list_variables':
            data = [dict(code='precipitation', name='Rainfall', unit='mm')]
        elif name == 'get_data_availability':
            data = self.pages.pop(0)
        else:
            raise AssertionError(f'Unnecessary tool: {name}')
        return SimpleNamespace(data=data)


def test_exact_reported_question_queries_yearly_evidence_without_model(monkeypatch):
    get_model = Mock(side_effect=AssertionError('No model needed for availability charts'))
    monkeypatch.setattr(ModelFactory, 'get', get_model)
    client = CatalogClient()
    answer = immediate(VisualizationAgent(client)._ainvoke(QUESTION))
    assert answer.kind == 'availability'
    assert answer.station_codes == ['Aasu Uh', 'Empty']
    assert [name for name, _ in client.calls] == ['list_stations', 'list_variables', 'get_data_availability']
    assert client.calls[-1][1]['detail'] == 'yearly'
    assert client.calls[-1][1]['variable_code'] == 'precipitation'
    trace = answer.visualizations[0].figure['data'][0]
    assert trace['type'] == 'heatmap'
    assert trace['x'] == [2023, 2024, 2025]
    assert trace['z'] == [[8, 0, 4], [0, 0, 0]]
    Figure(answer.visualizations[0].figure)
    content = AnswerAgent().invoke(answer).content
    assert '2 selected stations' in content and 'not rainfall amounts' in content
    get_model.assert_not_called()


def test_collects_pages_and_applies_requested_inclusive_year_range():
    client = CatalogClient([dict(detail='yearly', rows=[row()], next_offset=100),
                            dict(detail='yearly', rows=[row(2025, 4)], next_offset=None)])
    answer = immediate(VisualizationAgent(client)._ainvoke(QUESTION + ' from 2024 to 2026'))
    assert answer.visualizations[0].figure['data'][0]['z'][0] == [0, 4, 0]
    assert [args['offset'] for name, args in client.calls if name == 'get_data_availability'] == [0, 100]


@pytest.mark.parametrize('rows,page_changes,error', [
    ([row()], {'detail': 'bounds'}, 'yearly evidence'),
    ([row()], {'next_offset': 0}, 'did not advance'),
    ([row(count=-1)], {}, 'Invalid yearly'),
    ([row(), row()], {}, 'Duplicate'),
    ([row(station='Unknown')], {}, 'catalog scope'),
    ([], {}, 'No coverage'),
    ([row(count=0)], {}, 'No recorded observations'),
])
def test_rejects_invalid_evidence_instead_of_claiming_success(rows, page_changes, error):
    page = dict(detail='yearly', rows=rows, next_offset=None, **{})
    page.update(page_changes)
    with pytest.raises(VisualizationDataError, match=error):
        immediate(VisualizationAgent(CatalogClient([page]))._ainvoke(QUESTION))


@pytest.mark.parametrize('question', [
    'Draw rainfall availability by year at Atlantis',
    'Draw rainfall availability by year for all stations from 2026 to 2020',
    'Draw rainfall availability by year for all stations in January 2026',
])
def test_unsupported_selections_never_become_other_station_queries(question):
    client = CatalogClient()
    with pytest.raises(VisualizationDataError):
        immediate(VisualizationAgent(client)._ainvoke(question))
    assert not any(name == 'get_data_availability' for name, _ in client.calls)


def test_cadences_stay_separate_and_default_bar_contract_is_preserved():
    rows = [row(), row(2025, 4), row(2025, 20, cadence=3600)]
    chart = VisualizationAgent.availability_figure(rows, kind='heatmap')
    trace = chart.figure['data'][0]
    assert len(trace['y']) == 2
    assert trace['z'] == [[0, 0, 20], [8, 0, 4]]
    bar = VisualizationAgent.availability_figure(rows)
    assert all(t['type'] == 'bar' for t in bar.figure['data'])
    assert any(0 in t['y'] for t in bar.figure['data'])


def test_daily_values_do_not_average_conflicting_stored_daily_readings():
    day = date(2026, 1, 1)
    base = dict(local_date=day, value=2.0, quality_flag='valid', interval_seconds=86400)
    args = (ZoneInfo('Pacific/Pago_Pago'), range(day.toordinal(), day.toordinal() + 1), 'sum')
    assert _daily_values([base, base], *args) == {day: 2.0}
    assert _daily_values([base, {**base, 'value': 3.0}], *args) == {}
    assert _daily_values([{**base, 'quality_flag': 'invalid'}], *args) == {}
    assert _observation_day(base, args[0]) == day


def test_measurement_plans_are_bounded_and_heatmap_intent_is_recognized():
    assert availability_detail(QUESTION) == 'yearly'
    with pytest.raises(ValidationError):
        VisualizationPlan(station='Aasu', variables=['rainfall'], goal='chart', last_days=5000)


@pytest.mark.parametrize('invented_station', ['rainfall-chart', 'Aasu Uh'])
def test_measurement_planner_cannot_invent_or_silently_choose_a_station(monkeypatch, invented_station):
    import ai_drought_agent.app.agents.visualization_agent as module

    async def sequential(*calls):
        return [await call for call in calls]

    class Planner:
        def with_structured_output(self, _):
            return self

        async def ainvoke(self, _):
            return VisualizationPlan(station=invented_station, variables=['precipitation'], goal='chart')

    monkeypatch.setattr(module.asyncio, 'gather', sequential)
    monkeypatch.setattr(ModelFactory, 'get', Mock(return_value=Planner()))
    client = CatalogClient()
    with pytest.raises(VisualizationDataError, match='Specify a station'):
        immediate(VisualizationAgent(client)._ainvoke('Plot rainfall for January 2026'))
    assert [name for name, _ in client.calls] == ['list_stations', 'list_variables']


def test_visualization_graph_preserves_heatmap_through_validation_and_answer(monkeypatch):
    from ai_drought_agent.app.agents.routers.schemas import RouteDecision
    from ai_drought_agent.app.graph import nodes
    from ai_drought_agent.app.graph.workflow import graph

    async def fake_transport(messages):
        # Only the MCP transport is replaced; real selection, figure, graph and answer code run.
        return await VisualizationAgent(CatalogClient())._ainvoke(QUESTION)

    monkeypatch.setattr(nodes, '_run_visualization', fake_transport)
    monkeypatch.setattr(nodes.asyncio, 'run', immediate)
    monkeypatch.setattr(nodes, 'RouterAgent', lambda: SimpleNamespace(route=lambda _: RouteDecision(
        route='visualize', intent='VISUALIZATION', visualization_required=True, rationale='Test chart route')))
    result = graph.invoke({'messages': [('user', 'Render the supplied figure')]},
                          {'configurable': {'thread_id': 'yearly-availability-visualization'}})
    assert result['visualization_answer']['kind'] == 'availability'
    assert result['chat_answer']['visualizations'][0]['figure']['data'][0]['type'] == 'heatmap'
    assert 'not rainfall amounts' in result['chat_answer']['content']
    assert result['messages'][-1].text == result['chat_answer']['content']
