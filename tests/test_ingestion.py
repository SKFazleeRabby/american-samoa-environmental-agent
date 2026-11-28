"""Offline ingestion checks: real CSV compatibility, daily math, gaps and API validation."""
import csv
from datetime import date, datetime, timedelta
import io
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
# The daily reference path remains available for differential regression checks.
from download_gap_data import HCDPClient, aggregate, download_start, legacy_main as download_gaps, missing_days, utc_bounds
from import_historical import import_data
from ingestion_common import ROOT, database_url, number, station_code

DAY = date(2026, 8, 1)


def test_initial_table_creation_includes_rag_schema():
    import create_tables

    connection = MagicMock()
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value = connection
    with patch.object(create_tables, 'database_url', return_value='postgresql+psycopg://test'), \
            patch.object(create_tables, 'create_engine', return_value=engine), \
            patch.object(create_tables.Base.metadata, 'create_all'):
        create_tables.create_tables()
    ddl = '\n'.join(call.args[0] for call in connection.exec_driver_sql.call_args_list)
    assert 'CREATE EXTENSION IF NOT EXISTS vector' in ddl
    assert 'CREATE TABLE IF NOT EXISTS rag_documents' in ddl
    assert 'CREATE TABLE IF NOT EXISTS rag_chunks' in ddl
    engine.dispose.assert_called_once()


def readings(value=1.0, count=288):
    begin, _ = utc_bounds(DAY)
    return [dict(station_id=1312, var_id='RF_1_Tot300s',
                 timestamp=(begin + timedelta(minutes=5 * i)).isoformat(), value=value)
            for i in range(count)]


def daily(rows, method='sum', minimum=95):
    return aggregate(rows, '1312', 'RF_1_Tot300s', DAY, 300, method, minimum)


def test_samoa_utc_day_and_rainfall_units():
    start, end = utc_bounds(DAY)
    assert start.hour == 11 and start.date() == DAY
    assert end - start == timedelta(days=1)
    assert daily(readings(0.5)) == (144, 100)
    assert daily(readings(0)) == (0, 100)


def test_mean_negative_temperature_and_duplicate_handling():
    rows = readings(-2)
    assert daily(rows + rows, method='mean') == (-2, 100)
    assert daily(rows)[0] is None  # negative rainfall is missing
    rows.append(dict(rows[0], value=5))
    with pytest.raises(ValueError, match='Conflicting'):
        daily(rows, method='mean')


def test_missing_is_not_zero_and_completeness_threshold():
    assert daily([]) == (None, 0)
    assert daily(readings(count=273))[0] is None
    value, completeness = daily(readings(count=274))
    assert value == 274
    assert completeness == pytest.approx(274 / 288 * 100)
    rows = readings()
    rows[0]['value'] = 'nan'
    assert daily(rows, minimum=100)[0] is None


@pytest.mark.parametrize('change', [dict(station_id=999), dict(var_id='wrong'),
                                   dict(timestamp='2026-08-01T11:00:01Z')])
def test_reject_wrong_series_or_sampling_grid(change):
    rows = readings()
    rows[0].update(change)
    with pytest.raises(ValueError):
        daily(rows)


def test_outside_day_does_not_inflate_completeness():
    rows = readings()
    rows.append(dict(rows[-1], timestamp=utc_bounds(DAY)[1].isoformat(), value=999))
    assert daily(rows) == (288, 100)


def test_gap_detection_includes_internal_and_trailing_holes():
    conn = MagicMock()
    conn.execute.return_value.fetchall.return_value = [{'local_date': DAY + timedelta(days=1)}]
    assert missing_days(conn, dict(station_id=1, variable_id=2), DAY, DAY + timedelta(days=3)) == [
        DAY, DAY + timedelta(days=2), DAY + timedelta(days=3)]
    assert conn.execute.call_args.args[1] == (1, 2, DAY, DAY + timedelta(days=3))


@pytest.mark.parametrize('payload', [{'error': 'bad'}, [dict()] * 10000, 'bad'])
def test_hcdp_rejects_invalid_or_truncated_payloads(payload):
    response = MagicMock()
    response.__enter__.return_value = io.StringIO(json.dumps(payload))
    with patch('download_gap_data.urlopen', return_value=response):
        with pytest.raises(ValueError):
            HCDPClient('secret').fetch('1312', 'RF_1_Tot300s', DAY)


def test_api_auth_and_utc_contract():
    response = MagicMock()
    response.__enter__.return_value = io.StringIO('[]')
    with patch('download_gap_data.urlopen', return_value=response) as request:
        assert HCDPClient('secret').fetch('1312', 'RF_1_Tot300s', DAY) == []
        sent = request.call_args.args[0]
        assert sent.headers['Authorization'] == 'Bearer secret'
        assert 'local_tz' not in sent.full_url
        assert 'station_ids=1312' in sent.full_url


def test_config_handles_password_characters_and_legacy_user(monkeypatch):
    for name in ['DATABASE_URL', 'database_url', 'DB_USER', 'db_user', 'DB_UUSER']:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('db_uuser', 'legacy')
    monkeypatch.setenv('DB_PASSWORD', 'a@b:$#')
    url = database_url()
    assert url.username == 'legacy' and url.password == 'a@b:$#'
    monkeypatch.setenv('DATABASE_URL', 'postgresql://other:pw@host/otherdb')
    assert database_url().database == 'otherdb'


def test_supplied_csvs_have_matching_metadata_and_valid_timestamps():
    source = ROOT / 'database/sources'
    if not source.exists():
        pytest.skip('Local historical inputs not present')
    with (source / 'stations.csv').open(encoding='utf-8-sig', newline='') as handle:
        stations = list(csv.DictReader(handle))
    assert len({station_code(r['Station']) for r in stations}) == len(stations)
    names = {r['Station'] for r in stations}
    with (source / 'historical_data_combined.csv').open(encoding='utf-8-sig', newline='') as handle:
        count = 0
        for row in csv.DictReader(handle):
            assert row['station'] in names
            stamp = datetime.fromisoformat(row['timestamp'])
            assert stamp.utcoffset() == timedelta(hours=-11)
            for key, value in row.items():
                if key.endswith('_completeness_pct'):
                    parsed = number(value)
                    assert parsed is None or 0 <= parsed <= 100
            count += 1
    assert count > 0


def test_import_missing_values_batch_and_preservation(tmp_path):
    (tmp_path / 'stations.csv').write_text('Station,Station ID,Observer,Elevetaion,Latitude,Longitude,Category,Status,API source\nAasu Uh,1312,UH,10,-14,-170,weather,active,mesonet\n')
    (tmp_path / 'variables.csv').write_text('Variable Name,Code,Mesonet Code,Synoptic Code,Type,Unit,Network\nPrecipitation,precipitation,RF_1_Tot300s,precipitation,weather,mm,synoptic\n')
    (tmp_path / 'historical_data_combined.csv').write_text('station,timestamp,precipitation,precipitation_completeness_pct\nAasu Uh,2026-08-01T00:00:00-11:00,0,100\nAasu Uh,2026-08-02T00:00:00-11:00,nan,nan\n')
    conn = MagicMock()
    cursor = conn.__enter__.return_value.cursor.return_value.__enter__.return_value
    def execute(sql, params=None):
        if sql == 'SELECT id,name FROM stations':
            return [dict(id=1, name='Aasu Uh')]
        if sql == 'SELECT id,code FROM variables':
            return [dict(id=2, code='precipitation')]
        return []
    cursor.execute.side_effect = execute
    with patch('import_historical.connect', return_value=conn):
        counts = import_data(tmp_path)
    assert counts == dict(input_rows=2, observations=1, missing_values=1)
    sql, batch = cursor.executemany.call_args.args
    assert 'observations.value IS NULL' in sql
    assert batch[0][2] == 86400 and batch[0][5] == 0 and batch[0][7] == 100
    assert batch[1][5] is None and batch[1][6] == 'missing'


def test_dry_run_reports_gaps_without_token_or_writes(tmp_path):
    connection = MagicMock()
    connection.__enter__.return_value.execute.return_value = []
    source = dict(station_code='aasu_uh', station_id=1, variable_id=2,
                  variable_code='precipitation', source_station_code='1312',
                  source_variable_code='RF_1_Tot300s', aggregation='sum')
    report = tmp_path / 'report.json'
    with patch('download_gap_data.configure'), patch('download_gap_data.setting', side_effect=lambda name, default='': default), \
         patch('download_gap_data.connect', return_value=connection), \
         patch('download_gap_data.source_rows', return_value=[source]), \
         patch('download_gap_data.missing_days', return_value=[DAY]), \
         patch.object(HCDPClient, 'fetch') as fetch:
        assert download_gaps(['--dry-run', '--start', '2026-08-01', '--end', '2026-08-02',
                              '--report', str(report)]) == 0
    fetch.assert_not_called()
    result = json.loads(report.read_text())
    assert result['remaining'] == 1 and result['requested'] == 0 and result['dry_run']


def test_hcdp_retries_transient_error_without_leaking_token():
    from urllib.error import HTTPError
    response = MagicMock()
    response.__enter__.return_value = io.StringIO('[]')
    failure = HTTPError('https://api.hcdp.ikewai.org', 503, 'Unavailable', {}, None)
    with patch('download_gap_data.urlopen', side_effect=[failure, response]) as request, \
         patch('download_gap_data.time.sleep'):
        assert HCDPClient('secret', retries=1).fetch('1312', 'RF_1_Tot300s', DAY) == []
        assert request.call_count == 2


def test_historical_models_and_analytical_queries_exclude_missing(monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from ai_drought_agent.app.database.models import Base, Observation, Station, Variable
    from ai_drought_agent.app.database.repositories import observation_repository, analytics_query_repository

    assert 'api_keys' not in Base.metadata.tables
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Station(id=1, code='Aasu Uh', name='Aasu Uh', category='weather',
                            timezone='Pacific/Pago_Pago', source_network='mesonet'))
        session.add(Variable(id=1, code='precipitation', name='Rainfall', unit='mm',
                             category='weather', mesonet_code='RF_1_Tot300s'))
        for day, value, flag in [(1, 0, 'unreviewed'), (2, None, 'missing'),
                                  (3, 100, 'invalid'), (4, 10, 'missing'), (5, float('inf'), 'valid')]:
            session.add(Observation(station_id=1, variable_id=1, interval_seconds=86400,
                                    observed_at=datetime(2026, 8, day, 11), local_date=date(2026, 8, day),
                                    value=value, quality_flag=flag, completeness_pct=0 if value is None else 100,
                                    ingestion_source='historical_csv'))
        session.commit()
    database = SimpleNamespace(session=lambda: Session(engine))
    monkeypatch.setattr(observation_repository, 'database', database)
    monkeypatch.setattr(analytics_query_repository, 'database', database)
    observations = observation_repository.ObservationRepository()
    availability = observations.data_availability(['Aasu Uh'], 'precipitation')
    assert availability[0]['record_count'] == 1
    assert observations.get_latest('Aasu Uh', 'precipitation')['local_date'] == date(2026, 8, 1)
    assert len(observations.get_daily_observations('Aasu Uh', 'precipitation', DAY, date(2026, 8, 5))) == 1
    assert analytics_query_repository.AnalyticsQueryRepository().extrema('Aasu Uh', 'precipitation',
        datetime(2026, 8, 1), datetime(2026, 8, 6))['count'] == 1
    engine.dispose()


def test_fill_repairs_nulls_and_preserves_measured_zero():
    from sqlalchemy import create_engine
    from ai_drought_agent.app.database.models import Base
    from ingestion_common import OBSERVATION_FILL

    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    sql = OBSERVATION_FILL.replace('%s', '?')
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO stations (id,code,name,timezone,category,status) VALUES (1,'A','A','UTC','weather','active')")
        connection.exec_driver_sql("INSERT INTO variables (id,code,name,unit) VALUES (1,'precipitation','Rain','mm')")
        def insert(value, flag):
            connection.exec_driver_sql(sql, (1, 1, 86400, '2026-08-01 11:00:00', '2026-08-01',
                                             value, flag, None, 'test'))
        insert(None, 'missing')
        insert(0, 'unreviewed')
        insert(99, 'unreviewed')
        insert(None, 'missing')
        assert connection.exec_driver_sql('SELECT value FROM observations').scalar() == 0
        assert connection.exec_driver_sql('SELECT count(*) FROM observations').scalar() == 1
    engine.dispose()


def test_database_settings_build_url_without_model_credentials_leaking(monkeypatch):
    from ai_drought_agent.app.config.settings import Settings
    from sqlalchemy.engine import make_url
    monkeypatch.delenv('DATABASE_URL', raising=False)
    config = Settings(_env_file=None, database_url='', db_name='historical', db_user='loader',
                      db_password='pass:@$', db_host='db', db_port=5432,
                      jetstream_api='', openai_api='', claude_api='', gemini_api='',
                      model_provider='jetstream', low_model='', medium_model='', high_model='')
    url = make_url(config.database_url)
    assert url.database == 'historical' and url.username == 'loader'
    assert url.password == 'pass:@$' and url.host == 'db'


def test_bootstrap_downloads_after_import_by_default(monkeypatch):
    import bootstrap_database
    calls = []
    monkeypatch.setattr(bootstrap_database, 'configure', lambda _: None)
    monkeypatch.setattr(bootstrap_database, 'create_tables', lambda: calls.append('schema'))
    monkeypatch.setattr(bootstrap_database, 'import_data', lambda _: calls.append('import'))
    monkeypatch.setattr(bootstrap_database, 'download_gaps', lambda _: calls.append('api') or 0)
    monkeypatch.setattr(sys, 'argv', ['bootstrap_database.py'])
    assert bootstrap_database.main() == 0
    assert calls == ['schema', 'import', 'api']
    calls.clear()
    monkeypatch.setattr(sys, 'argv', ['bootstrap_database.py', '--skip-gap-download'])
    assert bootstrap_database.main() == 0
    assert calls == ['schema', 'import']


def test_live_report_and_logs_cover_commits_insufficient_data_and_failure(tmp_path, caplog):
    import logging
    report = tmp_path / 'progress.json'
    connection = MagicMock()
    connection.__enter__.return_value.execute.return_value.rowcount = 1
    source = dict(station_code='Aasu Uh', station_id=1, variable_id=2,
                  variable_code='precipitation', source_station_code='1312',
                  source_variable_code='RF_1_Tot300s', aggregation='sum')
    snapshots = []

    def fetch(station, variable, day):
        snapshots.append(json.loads(report.read_text()))
        assert snapshots[-1]['status'] == 'running'
        assert snapshots[-1]['phase'] == 'downloading'
        assert snapshots[-1]['current']['date'] == str(day)
        if day == DAY:
            return readings()
        if day == DAY + timedelta(days=1):
            assert snapshots[-1]['inserted'] == 1  # First day's committed snapshot is already available.
            return []
        raise RuntimeError('test connection failure')

    caplog.set_level(logging.INFO, logger='download_gap_data')
    with patch('download_gap_data.configure'), \
         patch('download_gap_data.setting', side_effect=lambda name, default='': 'token' if name == 'HCDP_API' else default), \
         patch('download_gap_data.connect', return_value=connection), \
         patch('download_gap_data.source_rows', return_value=[source]), \
         patch('download_gap_data.missing_days', return_value=[DAY + timedelta(days=n) for n in range(3)]), \
         patch.object(HCDPClient, 'fetch', side_effect=fetch), patch('download_gap_data.time.sleep'):
        assert download_gaps(['--start', '2026-08-01', '--end', '2026-08-03', '--report', str(report)]) == 1
    result = json.loads(report.read_text())
    assert result['status'] == 'partial_failure' and result['phase'] == 'finished'
    assert result['processed'] == 3 and result['inserted'] == 1 and result['insufficient'] == 1
    assert result['remaining'] == 2 and result['current'] is None
    assert result['sources'][0]['failed'] == 1
    for message in ('gaps=3', 'gap=1/3', 'Committed', 'empty response', 'Source failed', 'Gap fill finished'):
        assert message in caplog.text
    assert not list(tmp_path.glob('*.tmp'))


def test_retry_logs_and_final_errors_redact_token(caplog):
    import logging
    from urllib.error import URLError
    caplog.set_level(logging.INFO, logger='download_gap_data')
    with patch('download_gap_data.urlopen', side_effect=URLError('TLS error secret-token')), \
         patch('download_gap_data.time.sleep'):
        with pytest.raises(RuntimeError) as caught:
            HCDPClient('secret-token', retries=1).fetch('1312', 'RF_1_Tot300s', DAY)
    assert 'retry_in=1.0s' in caplog.text and 'attempt=2/2' in caplog.text
    assert 'secret-token' not in caplog.text and 'secret-token' not in str(caught.value)
    assert '[REDACTED]' in caplog.text and 'TLS error' in str(caught.value)


def test_forward_start_uses_latest_usable_daily_value():
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {'latest': date(2026, 8, 8)}
    assert download_start(conn, {'station_id': 1, 'variable_id': 2}) == (date(2026, 8, 9), date(2026, 8, 8))
    sql, params = conn.execute.call_args.args
    assert 'max(local_date)' in sql and 'interval_seconds=86400' in sql
    assert "quality_flag NOT IN ('invalid','missing')" in sql
    assert "value > '-Infinity'" in sql and "value < 'Infinity'" in sql
    assert params == (1, 2)
    conn.execute.return_value.fetchone.return_value = {'latest': None}
    assert download_start(conn, {'station_id': 1, 'variable_id': 2}) == (None, None)


def test_explicit_start_preserves_historical_backfill():
    conn = MagicMock()
    assert download_start(conn, {'station_id': 1, 'variable_id': 2}, DAY) == (DAY, None)
    conn.execute.assert_not_called()


def test_default_update_keeps_variable_watermarks_separate_and_skips_current_series(tmp_path):
    connection = MagicMock()
    conn = connection.__enter__.return_value
    latest = {1: date(2026, 8, 8), 2: date(2026, 8, 1), 3: date(2026, 8, 10)}

    def execute(sql, params=None):
        if 'max(local_date)' in sql:
            result = MagicMock()
            result.fetchone.return_value = {'latest': latest[params[1]]}
            return result
        return []

    conn.execute.side_effect = execute
    sources = [dict(station_code='Aasu Uh', station_id=1, variable_id=i,
                    variable_code=code, source_station_code='1312',
                    source_variable_code=code, aggregation='mean')
               for i, code in enumerate(('air_temp', 'precipitation', 'solar_radiation'), 1)]
    report = tmp_path / 'forward.json'
    with patch('download_gap_data.configure'), \
         patch('download_gap_data.setting', side_effect=lambda name, default='': default), \
         patch('download_gap_data.connect', return_value=connection), \
         patch('download_gap_data.source_rows', return_value=sources), \
         patch('download_gap_data.missing_days', return_value=[]) as missing, \
         patch.object(HCDPClient, 'fetch') as fetch:
        assert download_gaps(['--dry-run', '--end', '2026-08-10', '--report', str(report)]) == 0
    assert [call.args[2] for call in missing.call_args_list] == [date(2026, 8, 9), date(2026, 8, 2)]
    fetch.assert_not_called()
    result = json.loads(report.read_text())
    assert result['mode'] == 'forward_update'
    assert [source['latest_usable_date'] for source in result['sources']] == ['2026-08-08', '2026-08-01', '2026-08-10']
    assert result['sources'][-1]['missing_days'] == 0
