"""Preserve requested measurement styles and the actual prepared numeric data."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent, VisualizationPlan, VisualizationDataError
from ai_drought_agent.app.config.model_factory import ModelFactory
from test_visualization_availability import immediate


class MeasurementClient:
    def __init__(self):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == 'list_stations':
            data = [dict(code='Aasu Uh', name='Aasu Uh', timezone='Pacific/Pago_Pago', category='weather', status='active')]
        elif name == 'list_variables':
            data = [dict(code='precipitation', name='Rainfall', unit='mm', aggregation='sum'),
                    dict(code='air_temp', name='Air Temperature', unit='C', aggregation='mean')]
        elif name == 'get_observations':
            values = [(1, 2.), (3, 5.)] if args['variable_code'] == 'precipitation' else [(2, 25.), (3, 26.)]
            data = [dict(local_date=f'2026-01-{day:02d}', value=value, interval_seconds=86400,
                         quality_flag='valid') for day, value in values]
        elif name == 'create_visualizations':
            data = '{"data": []}'  # Deliberately invalid generated chart; validate/fallback from exact data.
        else:
            raise AssertionError(name)
        return SimpleNamespace(data=data)


def planner(monkeypatch, variables, *, omit_dates=False):
    import ai_drought_agent.app.agents.visualization_agent as module
    async def sequential(*calls):
        return [await call for call in calls]
    class Planner:
        def with_structured_output(self, schema):
            return self
        async def ainvoke(self, messages):
            dates = {} if omit_dates else {'start_date': date(2026, 1, 1), 'end_date': date(2026, 1, 3)}
            return VisualizationPlan(station='Aasu Uh', variables=variables, goal='Requested figure', **dates)
    monkeypatch.setattr(module.asyncio, 'gather', sequential)
    monkeypatch.setattr(ModelFactory, 'get', Mock(return_value=Planner()))


@pytest.mark.parametrize('style, expected', [
    ('bar chart', 'bar'), ('column chart', 'bar'), ('barplot', 'bar'),
    ('area chart', 'scatter'), ('line graph', 'scatter'), ('time series', 'scatter'),
    ('histogram', 'histogram'), ('box plot', 'box'), ('boxplot distribution', 'box'),
    ('scatterplot', 'scatter'),
])
def test_requested_measurement_style_survives_preparation_and_fallback(monkeypatch, style, expected):
    planner(monkeypatch, ['precipitation'])
    client = MeasurementClient()
    answer = immediate(VisualizationAgent(client)._ainvoke(f'Draw a {style} of rainfall at Aasu from 2026-01-01 through 2026-01-03'))
    trace = answer.visualizations[0].figure['data'][0]
    assert trace['type'] == expected
    if expected == 'histogram':
        assert trace['x'] == [2., 5.]
    elif expected == 'box':
        assert trace['x'] == ['Aasu Uh', 'Aasu Uh'] and trace['y'] == [2., 5.]
    else:
        assert trace['y'] == [2., None, 5.]
    if style == 'area chart':
        assert trace['fill'] == 'tozeroy' and trace['connectgaps'] is False
    if expected in {'bar', 'box', 'histogram'} or style == 'area chart':
        assert not any(name == 'create_visualizations' for name, _ in client.calls)


def test_relationship_only_pairs_matching_local_days(monkeypatch):
    planner(monkeypatch, ['precipitation', 'air_temp'])
    answer = immediate(VisualizationAgent(MeasurementClient())._ainvoke(
        'Draw a scatterplot of rainfall versus air temperature at Aasu from 2026-01-01 through 2026-01-03'))
    trace = answer.visualizations[0].figure['data'][0]
    assert trace['x'] == [5.] and trace['y'] == [26.]
    assert 'markers' in trace['mode']


@pytest.mark.parametrize('question', [
    'Draw a pie chart of rainfall at Aasu',
    'Draw a 3D plot of rainfall at Aasu',
])
def test_unsupported_style_is_explained_instead_of_replaced(monkeypatch, question):
    planner(monkeypatch, ['precipitation'])
    client = MeasurementClient()
    with pytest.raises(VisualizationDataError, match='Use a line'):
        immediate(VisualizationAgent(client)._ainvoke(question))
    assert not any(name == 'get_observations' for name, _ in client.calls)


@pytest.mark.parametrize('style', ['bar chart', 'histogram', 'box plot', 'area chart'])
@pytest.mark.parametrize('omit_dates', [True, False])
def test_named_month_is_not_replaced_with_recent_data_when_plan_omits_dates(monkeypatch, style, omit_dates):
    from ai_drought_agent.app.agents.visualization_agent import requested_measurement_period
    assert requested_measurement_period('Plot rainfall in January 2026', date(2026, 12, 6)) == (
        date(2026, 1, 1), date(2026, 1, 31))
    planner(monkeypatch, ['precipitation'], omit_dates=omit_dates)  # Missing or wrong model period.
    client = MeasurementClient()
    answer = immediate(VisualizationAgent(client)._ainvoke(f'Draw a {style} of rainfall at Aasu in January 2026'))
    assert answer.start_date == date(2026, 1, 1) and answer.end_date == date(2026, 1, 31)
    assert not any(name == 'get_latest_observation' for name, _ in client.calls)
    args = next(args for name, args in client.calls if name == 'get_observations')
    assert args['end'].startswith('2026-02-02')  # Timestamp envelope; data filtered by local reporting day.
