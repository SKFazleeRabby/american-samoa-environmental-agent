"""Cache isolation, expiry, and lightweight response correctness."""
from datetime import date
from unittest.mock import Mock

from test_dashboard_api import api_db, PARAMS
from api.dependencies import get_dashboard_service
from ai_drought_agent.app.services.dashboard_service import DashboardService


def test_cache_is_bounded_expires_and_does_not_share_mutable_values():
    now = [0]
    service = DashboardService(cache_seconds=60, cache_max_entries=2, clock=lambda: now[0])
    load = Mock(return_value={'value': [1]})
    first = service.cached_input(('baseline', 'A'), load)
    first['value'].append(999)
    assert service.cached_input(('baseline', 'A'), load) == {'value': [1]}
    assert load.call_count == 1
    service.cached_input(('baseline', 'B'), load)
    service.cached_input(('baseline', 'C'), load)
    assert len(service._cache) == 2 and ('baseline', 'A') not in service._cache
    now[0] = 61
    service.cached_input(('baseline', 'B'), load)
    assert load.call_count == 4


def test_current_conditions_match_full_report_without_baseline_fetch(api_db):
    client, _, statements = api_db
    response = client.get('/api/v1/dashboard/current', params=PARAMS)
    assert response.status_code == 200
    current = response.json()
    assert 'drought_classification' not in {m['code'] for m in current['metrics']}
    # current inputs have no baseline date range, but retain sensor gaps/units.
    service = client.app.dependency_overrides[get_dashboard_service]()
    original = service.observations.get_multi_station_daily_observations
    calls = []
    def read(codes, variable, start, end):
        calls.append((start, end))
        return original(codes, variable, start, end)
    service.observations.get_multi_station_daily_observations = read
    client.get('/api/v1/dashboard/current', params=PARAMS)
    assert calls == [(date(2025, 1, 1), date(2025, 1, 3))]
    full = client.get('/api/v1/dashboard', params=PARAMS).json()
    expected = {m['code']: m for m in full['overview']['metrics']}
    assert all(metric == expected[metric['code']] for metric in current['metrics'])


def test_timestamp_envelope_preserves_local_day_and_excludes_distant_data(api_db):
    client, _, statements = api_db
    response = client.get('/api/v1/dashboard/current', params=PARAMS)
    assert response.status_code == 200
    sensor_queries = [sql for sql in statements if 'avg(observations.value)' in sql]
    assert sensor_queries and all('observations.observed_at >=' in sql and 'observations.observed_at <' in sql for sql in sensor_queries)
