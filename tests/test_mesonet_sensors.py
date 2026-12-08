import csv
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import time

import pytest

from test_gap_pipeline import DAY, SOURCE
import download_gap_data as daily
import gap_pipeline


def test_sensor_registration_repairs_sources_without_reimporting_or_changing_units():
    conn = MagicMock()
    daily.register_mesonet_sensors(conn)
    calls = conn.execute.call_args_list
    assert len(calls) == 6
    expected = {'soil_moisture': 'SM_1_Avg', 'relative_humidity': 'RH_1_Avg', 'solar_radiation': 'SWin_1_Avg'}
    for variable_call, source_call in zip(calls[::2], calls[1::2], strict=True):
        code = variable_call.args[1][0]
        assert variable_call.args[1][3] == expected[code]
        update = variable_call.args[0].split('DO UPDATE SET')[1]
        assert 'unit=' not in update
        sql, params = source_call.args
        assert params == (expected[code], daily.ENDPOINT, ['1311', '1312', '1313', '1316', '1319'], code)
        assert "s.source_network='mesonet'" in sql and "s.status='active'" in sql
        assert "s.category='weather'" in sql and 's.external_id=ANY' in sql
    assert all('observations' not in call.args[0] for call in calls)


def test_import_inventory_uses_verified_sensor_codes():
    root = Path(__file__).resolve().parents[1]
    with (root / 'database/sources/variables.csv').open(encoding='utf-8-sig') as handle:
        variables = {row['Code']: row for row in csv.DictReader(handle)}
    for code, (remote, _, unit) in daily.MESONET_SENSOR_VARIABLES.items():
        assert variables[code]['Mesonet Code'] == remote
        assert variables[code]['Unit'] == unit


@pytest.mark.parametrize('code,native,expected,count', [
    ('soil_moisture', .215, 21.5, 288),
    ('relative_humidity', 82.5, 82.5, 288),
    ('solar_radiation', 150., 150., 288),
    ('soil_moisture', 0., 0., 200),
    ('relative_humidity', 0., 0., 200),
    ('solar_radiation', 0., 0., 200),
    ('soil_moisture', None, None, 0),
    ('relative_humidity', None, None, 0),
])
def test_sensor_readings_use_daily_mean_units_and_partial_quality(tmp_path, code, native, expected, count):
    remote, _, unit = daily.MESONET_SENSOR_VARIABLES[code]
    source = {**SOURCE, 'variable_code': code, 'source_variable_code': remote, 'unit': unit, 'aggregation': 'mean'}
    begin, _ = daily.utc_bounds(DAY)
    raw = [dict(station_id='1312', variable=remote, value=native,
                timestamp=(begin + timedelta(seconds=300*i)).isoformat()) for i in range(count)]
    cache = gap_pipeline.RawCache(tmp_path / 'raw')
    client = SimpleNamespace(token='', budget=SimpleNamespace(count=1),
                             fetch_range=MagicMock(return_value=raw))
    report = dict(sources=[dict(processed=0, cached_days=0, downloaded_days=0, insufficient=0, inserted=0, unchanged=0, failed=0)],
                  cached_days=0, downloaded_days=0, processed=0, insufficient=0, missing_days=0,
                  partial_days=0, complete_days=0, finished_windows=0, planned_windows=1,
                  inserted=0, unchanged=0, remaining=1, commit_batches=0, database_seconds=0., errors=[])
    args = SimpleNamespace(workers=1, download_only=False, insert_batch_size=1, report=tmp_path/'report.json')
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.rowcount = 1
    gap_pipeline.run(conn, [(0, source, [DAY], 300)], client, cache, args, report, time.monotonic(), 95)
    sql, payload = conn.cursor.return_value.__enter__.return_value.executemany.call_args.args
    stored = payload[0]
    assert stored[5] == (pytest.approx(expected) if expected is not None else None)
    assert stored[6] == ('missing' if not count else 'partial' if count < 274 else 'unreviewed')
    assert stored[7] == pytest.approx(count / 288 * 100)
    assert stored[8] == 'hcdp_mesonet'
    assert 'DO UPDATE' in sql and report['errors'] == []
