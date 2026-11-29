"""Opt-in read-model integration tests; use a disposable PostgreSQL database."""
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
from ai_drought_agent.app.database.repositories.dashboard_repository import DashboardRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository


@pytest.fixture
def read_models(monkeypatch):
    url = os.getenv('DASHBOARD_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set DASHBOARD_TEST_DATABASE_URL to a disposable PostgreSQL database')
    engine = create_engine(url, connect_args={'connect_timeout': 5})
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql('CREATE EXTENSION IF NOT EXISTS timescaledb')
        connection.exec_driver_sql("SELECT create_hypertable('observations','observed_at',if_not_exists=>true)")
    factory = lambda: Session(engine)
    monkeypatch.setattr(database, 'session', factory)
    with factory() as session:
        session.add(Station(id=1, code='A', name='A', category='weather', timezone='Pacific/Pago_Pago'))
        session.add(Variable(id=1, code='precipitation', name='Rainfall', unit='mm'))
        session.flush()
        for day, value, quality in [(1, 0, 'valid'), (2, 10, 'valid'), (3, 99, 'invalid')]:
            session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                observed_at=datetime(2025, 1, day, 12, tzinfo=UTC), local_date=date(2025, 1, day),
                value=value, quality_flag=quality))
        session.commit()
    sql = Path('scripts/sql/003_dashboard_reads.sql').read_text()
    with engine.begin() as connection:
        connection.exec_driver_sql(sql)
        connection.exec_driver_sql(sql)  # Repeat startup must not duplicate data.
        explorer_sql = Path('scripts/sql/004_explorer_pairs.sql').read_text()
        connection.exec_driver_sql(explorer_sql)
        connection.exec_driver_sql(explorer_sql)
        partial_sql = Path('scripts/sql/005_partial_observations.sql').read_text()
        connection.exec_driver_sql(partial_sql)
        connection.exec_driver_sql(partial_sql)
        available_sql = Path('scripts/sql/006_available_daily.sql').read_text()
        connection.exec_driver_sql(available_sql)
        connection.exec_driver_sql(available_sql)
    try:
        yield engine, factory
    finally:
        # Each opt-in test owns its rows in the disposable test database.
        # Clear observations first so projection truncate triggers run normally.
        with engine.begin() as connection:
            connection.exec_driver_sql('TRUNCATE observations')
            connection.exec_driver_sql('DELETE FROM sources')
            connection.exec_driver_sql('DELETE FROM stations')
            connection.exec_driver_sql('DELETE FROM variables')
        engine.dispose()


def test_backfill_zero_and_live_insert_update_delete(read_models):
    engine, factory = read_models
    repo, dashboard = ObservationRepository(), DashboardRepository(factory)
    from ai_drought_agent.app.database.repositories.explorer_repository import ExplorerRepository
    explorer = ExplorerRepository(factory)
    assert explorer.supported_pairs(['A'], ['precipitation']) == {('A', 'precipitation')}
    assert explorer.latest_measurement(['A']).date() == date(2025, 1, 2)
    # Missing-only series still establish support, but cannot be the latest
    # usable measurement. Deleting their last row removes that support.
    with factory() as session:
        session.add(Variable(id=2, code='humidity', name='Humidity', unit='%'))
        session.flush()
        session.add(Observation(station_id=1, variable_id=2, interval_seconds=300,
            observed_at=datetime(2025, 1, 9, 12, tzinfo=UTC), local_date=date(2025, 1, 9), value=None, quality_flag='missing'))
        session.commit()
    assert explorer.supported_pairs(['A'], ['humidity']) == {('A', 'humidity')}
    assert explorer.latest_measurement(['A']).date() == date(2025, 1, 2)
    with engine.begin() as connection:
        connection.execute(text('DELETE FROM observations WHERE variable_id=2'))
    assert explorer.supported_pairs(['A'], ['humidity']) == set()
    def values():
        return repo.get_multi_station_daily_observations(['A'], 'precipitation', date(2025, 1, 1), date(2025, 1, 10))
    assert repo.list_daily_station_codes('precipitation') == ['A']
    assert sorted(r['value'] for r in values()) == [0, 10]
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 2)

    # Fill a formerly invalid day, as ingestion does, without an explicit refresh.
    with engine.begin() as connection:
        connection.execute(text("UPDATE observations SET quality_flag='valid',value=3 WHERE local_date='2025-01-03'"))
    assert sorted(r['value'] for r in values()) == [0, 3, 10]
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 3)
    with engine.begin() as connection:
        connection.execute(text("UPDATE observations SET quality_flag='missing',value=NULL WHERE local_date='2025-01-03'"))
    assert sorted(r['value'] for r in values()) == [0, 10]
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 2)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM observations WHERE local_date='2025-01-02'"))
    assert [r['value'] for r in values()] == [0]
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 1)
    # Preserve conflicting day totals as separate rows so scientific validation
    # can reject the day, rather than silently selecting one value.
    with factory() as session:
        session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
            observed_at=datetime(2025, 1, 1, 13, tzinfo=UTC), local_date=date(2025, 1, 1), value=7, quality_flag='valid'))
        session.commit()
    from ai_drought_agent.app.services.drought_service import DroughtService
    assert DroughtService().daily_rainfall(values()) == {}
    with factory() as session:
        session.get(Variable, 1).unit = 'inches'
        session.commit()
    assert all(row['unit'] == 'inches' for row in values())
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO observations(station_id,variable_id,interval_seconds,observed_at,local_date,value,quality_flag) VALUES (1,1,300,'2025-01-10 12:00+00','2025-01-10',1.5e308,'valid')"))
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 1)
    with engine.begin() as connection:
        connection.exec_driver_sql('TRUNCATE observations')
    assert values() == [] and dashboard.latest_updates(['A']) == []
    assert explorer.supported_pairs(['A'], ['precipitation']) == set()
    with factory() as session:
        session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
            observed_at=datetime(2025, 1, 2, 12, tzinfo=UTC), local_date=date(2025, 1, 2), value=3, quality_flag='valid'))
        session.commit()
    # Existing source foreign keys still prevent deletion of a station that
    # owns observations; a rejected write must leave both read models intact.
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.exec_driver_sql('DELETE FROM stations WHERE id=1')
    assert [r['value'] for r in values()] == [3]
    assert dashboard.latest_updates(['A'])[0]['latest_local_date'] == date(2025, 1, 2)


def test_recorded_projection_keeps_partial_values_without_changing_gap_planning_projection(read_models):
    engine, factory = read_models
    with factory() as session:
        session.add(Observation(station_id=1,variable_id=1,interval_seconds=86400,
            observed_at=datetime(2025,1,4,12,tzinfo=UTC),local_date=date(2025,1,4),
            value=2,completeness_pct=50,quality_flag='partial'))
        session.commit()
    rows = ObservationRepository().get_multi_station_daily_observations(['A'],'precipitation',date(2025,1,1),date(2025,1,4))
    partial = next(row for row in rows if row['local_date']==date(2025,1,4))
    assert partial['value']==2 and partial['completeness_pct']==50
    with engine.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM dashboard_daily_observations WHERE local_date='2025-01-04'")) == 0
        assert connection.scalar(text("SELECT count(*) FROM dashboard_recorded_daily_observations WHERE local_date='2025-01-04'")) == 1
        connection.exec_driver_sql(Path('scripts/sql/006_available_daily.sql').read_text())
        connection.exec_driver_sql("UPDATE observations SET quality_flag='missing',value=NULL WHERE local_date='2025-01-04'")
        assert connection.scalar(text("SELECT count(*) FROM dashboard_recorded_daily_observations WHERE local_date='2025-01-04'")) == 0
