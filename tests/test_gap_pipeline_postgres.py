"""Opt-in PostgreSQL test: staged download, offline cleanup, safe upserts, and rollback."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import psycopg
import pytest

from test_dashboard_postgres import read_models
from test_gap_pipeline import SOURCE, observations
from gap_pipeline import main, insert_batch, RawCache
import gap_pipeline
from download_gap_data import utc_bounds, LOCAL, source_rows as sql_source_rows
from noaa_awc import AWCClient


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
    assert result['requested'] == 0 and result['inserted'] == 3
    assert result['partial_days'] == 1 and result['missing_days'] == 0
    assert result['insufficient'] == 1 and result['commit_batches'] == 2
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT local_date,value FROM observations WHERE local_date >= %s ORDER BY local_date',
                            (first,)).fetchall() == [(first, 0.), (first + timedelta(days=1), 200.), (first + timedelta(days=2), 288.)]
        assert conn.execute('SELECT count(*) FROM dashboard_daily_observations WHERE local_date >= %s',
                            (first,)).fetchone()[0] == 2
        conn.execute('UPDATE observations SET value=55,quality_flag=\'valid\' WHERE local_date=%s', (first + timedelta(days=2),))
        day = first + timedelta(days=1)
        partial=conn.execute('SELECT quality_flag,completeness_pct FROM observations WHERE local_date=%s',(day,)).fetchone()
        assert partial[0]=='partial' and partial[1]==pytest.approx(200/288*100)
    RawCache(cache_dir).write(source,day,observations(day,count=100))
    assert main([*args,'--cached-only'])==0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT value FROM observations WHERE local_date=%s',(day,)).fetchone()[0]==200
    RawCache(cache_dir).write(source, day, observations(day))
    assert main([*args, '--cached-only']) == 0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT value FROM observations WHERE local_date=%s', (day,)).fetchone()[0] == 288
        assert conn.execute('SELECT value FROM observations WHERE local_date=%s', (first + timedelta(days=2),)).fetchone()[0] == 55
        conn.execute("UPDATE observations SET value=NULL,quality_flag='missing',completeness_pct=0 WHERE local_date=%s",(day,))
    assert main([*args,'--cached-only'])==0  # NULL placeholders are repaired as well.
    with psycopg.connect(url) as conn:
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
    # Persist an explicit empty outcome instead of omitting the date or inventing rain.
    monkeypatch.setattr(gap_pipeline.daily,'source_rows',lambda *args:[source])
    RawCache(cache_dir).write(source,new_day,[])
    empty_args=['--start',str(new_day),'--end',str(new_day),'--cache-dir',str(cache_dir),
                '--report',str(report),'--cached-only']
    assert main(empty_args)==0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT value,completeness_pct,quality_flag FROM observations WHERE variable_id=1 AND local_date=%s',
                            (new_day,)).fetchone()==(None,0.,'missing')
        conn.execute("INSERT INTO stations (id,code,name,category,timezone,status) VALUES (5,'Airport5101','Airport5101','weather','Pacific/Pago_Pago','active')")
    # Airport uses the actual provider dispatch and DB registration, without a token.
    monkeypatch.setattr(gap_pipeline.daily,'source_rows',sql_source_rows)
    monkeypatch.setattr(gap_pipeline,'setting',lambda name,default='': '' if name=='HCDP_API' else default)
    def metars(self,station,variable,begin,end):
        self.budget.reserve()
        return [dict(timestamp=(utc_bounds(begin+timedelta(days=i))[0]+timedelta(hours=hour)).isoformat(),
            station_id='NSTU',var_id='pcp24hr',value=value if i==0 else 0.)
            for i in range((end-begin).days+1) for hour,value in [(1,.1),(2,.2)]]
    monkeypatch.setattr(AWCClient,'fetch_range',metars)
    last=datetime.now(LOCAL).date()-timedelta(days=1)
    assert main(['--stations','Airport5101','--start',str(last-timedelta(days=1)), '--end',str(last),
                 '--cache-dir',str(tmp_path/'airport-cache'),'--report',str(tmp_path/'airport-report.json')])==0
    with psycopg.connect(url) as conn:
        assert conn.execute('SELECT value,completeness_pct,ingestion_source FROM observations WHERE station_id=5 ORDER BY local_date').fetchall()==[
            (5.08,100.,'noaa_awc_metar_24h_max'),(0.,100.,'noaa_awc_metar_24h_max')]
        assert conn.execute('SELECT external_id,source_network FROM stations WHERE id=5').fetchone()==('NSTU','noaa_awc')
