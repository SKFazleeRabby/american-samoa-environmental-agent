"""Opt-in PostgreSQL test: staged download, offline cleanup, safe upserts, and rollback."""
import json
from datetime import date, timedelta
from types import SimpleNamespace

import psycopg
import pytest

from test_dashboard_postgres import read_models
from test_gap_pipeline import SOURCE, observations
from gap_pipeline import main, insert_batch, RawCache
import gap_pipeline
from download_gap_data import utc_bounds


def test_staging_offline_insert_zero_repair_preservation_and_rollback(read_models, monkeypatch, tmp_path):
    engine, _ = read_models
    url = engine.url.set(drivername='postgresql').render_as_string(hide_password=False)
    monkeypatch.setattr(gap_pipeline, 'connect', lambda: psycopg.connect(url, row_factory=psycopg.rows.dict_row))
    source = {**SOURCE, 'station_code': 'A', 'variable_id': 1}
    monkeypatch.setattr(gap_pipeline.daily, 'source_rows', lambda *args: [source])
    monkeypatch.setattr(gap_pipeline, 'configure', lambda _: None)
    monkeypatch.setattr(gap_pipeline, 'setting', lambda name, default='': 'fake-token' if name == 'HCDP_API' else default)
    first = date(2026, 8, 1)
    def fetched(self, station, variable, begin, end):
        self.budget.reserve()
        return [row for i in range((end - begin).days + 1) for row in observations(
            begin + timedelta(days=i), value=0 if begin + timedelta(days=i) == first else 1,
            count=200 if begin + timedelta(days=i) == first + timedelta(days=1) else 288)]
    monkeypatch.setattr(gap_pipeline.daily.HCDPClient, 'fetch_range', fetched)
    cache_dir, report = tmp_path / 'cache', tmp_path / 'report.json'
    args = ['--start', str(first), '--end', str(first + timedelta(days=2)), '--cache-dir', str(cache_dir),
            '--report', str(report), '--window-days', '2', '--workers', '2', '--insert-batch-size', '2']
    assert main([*args, '--download-only']) == 0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT count(*) FROM observations WHERE local_date >= %s', (first,)).fetchone()[0] == 0
    def no_network(*args):
        pytest.fail('Offline ingestion must not call the API')
    monkeypatch.setattr(gap_pipeline.daily.HCDPClient, 'fetch_range', no_network)
    assert main([*args, '--cached-only']) == 0
    result = json.loads(report.read_text())
    assert result['requested'] == 0 and result['inserted'] == 2
    assert result['insufficient'] == 1 and result['commit_batches'] == 1
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT local_date,value FROM observations WHERE local_date >= %s ORDER BY local_date',
                            (first,)).fetchall() == [(first, 0.), (first + timedelta(days=2), 288.)]
        assert conn.execute('SELECT count(*) FROM dashboard_daily_observations WHERE local_date >= %s',
                            (first,)).fetchone()[0] == 2
        conn.execute('UPDATE observations SET value=55,quality_flag=\'valid\' WHERE local_date=%s', (first + timedelta(days=2),))
        day = first + timedelta(days=1)
        conn.execute('INSERT INTO observations (station_id,variable_id,interval_seconds,observed_at,local_date,value,quality_flag) '
                     "VALUES (1,1,86400,%s,%s,NULL,'missing')", (utc_bounds(day)[0], day))
    RawCache(cache_dir).write(source, day, observations(day))
    assert main([*args, '--cached-only']) == 0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT value FROM observations WHERE local_date=%s', (day,)).fetchone()[0] == 288
        assert conn.execute('SELECT value FROM observations WHERE local_date=%s', (first + timedelta(days=2),)).fetchone()[0] == 55
        conn.execute("INSERT INTO variables (id,code,name,unit,aggregation) VALUES (2,'soil_moisture','Soil moisture','%','mean')")
    soil = {**source, 'variable_id': 2, 'variable_code': 'soil_moisture',
            'source_variable_code': 'SM_1_Avg', 'unit': '%', 'aggregation': 'mean'}
    monkeypatch.setattr(gap_pipeline.daily, 'source_rows', lambda *args: [soil])
    for i in range(3):
        soil_day = first + timedelta(days=i)
        soil_rows = [dict(timestamp=row['timestamp'], station_id='1312', variable='SM_1_Avg', value=.215)
                     for row in observations(soil_day)]
        RawCache(cache_dir).write(soil, soil_day, soil_rows)
    assert main([*args, '--cached-only']) == 0
    assert main([*args, '--cached-only']) == 0  # Database percentages must not be converted a second time.
    with psycopg.connect(url) as conn:
        values = conn.execute('SELECT value FROM observations WHERE variable_id=2 ORDER BY local_date').fetchall()
        assert [row[0] for row in values] == pytest.approx([21.5, 21.5, 21.5])
    with psycopg.connect(url, autocommit=True) as conn:
        new_day = first + timedelta(days=3)
        values = (1, 1, 86400, utc_bounds(new_day)[0], new_day, 10., 'unreviewed', 100., 'hcdp_mesonet')
        pending = [(0, values), (0, (999, *values[1:]))]
        counters = dict(inserted=0, unchanged=0, remaining=2, commit_batches=0, database_seconds=0.,
                        sources=[dict(inserted=0, unchanged=0)])
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            insert_batch(conn, pending, counters)
        assert counters['inserted'] == 0 and len(pending) == 2
        assert conn.execute('SELECT count(*) FROM observations WHERE local_date=%s', (new_day,)).fetchone()[0] == 0
