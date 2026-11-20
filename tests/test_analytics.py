from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ai_drought_agent.app.database.sql_validator import SQLValidator
from ai_drought_agent.app.services.analysis_service import AnalysisService


@pytest.mark.parametrize('sql', ['DELETE FROM observations', 'SELECT 1; SELECT 2', 'SELECT * INTO backup FROM observations', 'SELECT 1 -- comment', 'SELECTED 1'])
def test_reject_unsafe_sql(sql):
    with pytest.raises(ValueError):
        SQLValidator().validate(sql)


def test_allow_select():
    SQLValidator().validate('SELECT value FROM observations;')


@pytest.mark.parametrize('daily', [False, True])
def test_metadata_and_alias_drive_query(daily):
    service = AnalysisService()
    service.variables = Mock()
    service.variables.get_by_code.return_value = SimpleNamespace(aggregation='sum')
    service.analytics = Mock()
    start, end = datetime(2026, 1, 1), datetime(2026, 2, 1)
    service.analytical_query(['A'], 'rainfall', start, end, daily=daily)
    service.variables.get_by_code.assert_called_once_with('precipitation')
    query = service.analytics.daily_series if daily else service.analytics.aggregate
    args = (['A'], 'precipitation', start, end)
    query.assert_called_once_with(*args, *(() if daily else ('sum',)))


def test_daily_series_preserves_stored_values(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from ai_drought_agent.app.database.models import Base
    from ai_drought_agent.app.database.repositories import analytics_query_repository as module

    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        from sqlalchemy import text
        connection.execute(text("INSERT INTO stations (id, code, name, timezone, category, status) VALUES (1, 'A', 'A', 'UTC', 'test', 'active')"))
        connection.execute(text("INSERT INTO variables (id, code, name, unit) VALUES (1, 'precipitation', 'Rain', 'mm')"))
        connection.execute(text("INSERT INTO observations (station_id, variable_id, interval_seconds, observed_at, local_date, value, quality_flag) VALUES (1, 1, 86400, '2026-01-02 00:00:00', '2026-01-01', 12, 'valid'), (1, 1, 86400, '2026-01-03 00:00:00', '2026-01-02', 99, 'invalid')"))
    monkeypatch.setattr(module, 'database', SimpleNamespace(session=lambda: Session(engine)))
    rows = module.AnalyticsQueryRepository().daily_series(['A'], 'precipitation', datetime(2026, 1, 1), datetime(2026, 2, 1))
    assert len(rows) == 1
    assert str(rows[0]['day']) == '2026-01-01'
    assert rows[0]['value'] == 12
    assert rows[0]['unit'] == 'mm'

def test_variable_summary_exposes_chart_rows():
    service = AnalysisService()
    service.observations = Mock()
    service.observations.get_series.return_value = [
        {"observed_at": "2026-01-02", "value": None},
        {"observed_at": "2026-01-01", "value": 5.0},
    ]
    service.variables = Mock()
    service.variables.get_by_code.return_value = SimpleNamespace(aggregation="sum", unit="mm")

    result = service.variable_summary(
        "Airport5101", "rainfall", datetime(2026, 1, 1), datetime(2026, 1, 3)
    )

    assert result.visualization_row == result.table_row == [
        {"observed_at": "2026-01-01T00:00:00", "value": 5.0},
        {"observed_at": "2026-01-02T00:00:00", "value": None},
    ]
