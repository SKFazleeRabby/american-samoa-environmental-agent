from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from noaa_gml import GMLClient, parse_hourly
from noaa_awc import daily_sensor, relative_humidity, sensor_values
from download_gap_data import utc_bounds
from fetch_noaa_weather import fetch_daily


def line(stamp, t=25, rh=80, rain=1):
    return f'SMO {stamp:%Y %m %d %H} 100 2 -9 1000 {t} 26 -999.9 {rh} {rain}'


def test_gml_metadata_fields_missing_sentinels_and_real_zero():
    stamp = datetime(2026, 1, 1, 11)
    values = list(parse_hourly(line(stamp, 0, 0, 0), 2026).values())[0]
    assert values == dict(temperature_2m=0, relative_humidity=0, precipitation=0)
    values = list(parse_hourly(line(stamp, -999.9, -99, -99), 2026).values())[0]
    assert all(v is None for v in values.values())
    assert len(parse_hourly(line(stamp)+'\n'+line(stamp), 2026)) == 1
    with pytest.raises(ValueError, match='Conflicting'):
        parse_hourly(line(stamp)+'\n'+line(stamp, rain=2), 2026)
    for text in ['NOT DATA', line(stamp).replace('SMO', 'MLO'), line(stamp).replace('2026', '2025')]:
        with pytest.raises(ValueError):
            parse_hourly(text, 2026)


def test_gml_samoa_day_uses_next_utc_year_and_counts_distinct_hours(tmp_path):
    day = date(2025, 12, 31)
    begin, _ = utc_bounds(day)
    samples = [line(begin + timedelta(hours=h), t=20+h, rh=50, rain=0 if h else 2) for h in range(24)]
    for year in [2025, 2026]:
        (tmp_path / f'met_smo_insitu_1_obop_hour_{year}.txt').write_text('\n'.join(s for s in samples if f' {year} ' in s))
    with patch('noaa_gml.urlopen', side_effect=AssertionError('Offline mode must not request data')):
        report = fetch_daily('Gml Smo', day, day, cache_dir=tmp_path, offline=True)
    rows = {r['variable_code']: r for r in report['records']}
    assert rows['air_temp']['value'] == 31.5  # 2 m temperature, never the 10 m field.
    assert rows['precipitation']['value'] == 2  # Sum one-hour amounts; preserve measured zeros.
    assert rows['relative_humidity']['value'] == 50
    assert all(r['completeness_pct'] == 100 for r in rows.values())
    assert len(report['source_files']) == 2


def test_gml_partial_and_missing_days_are_returned_without_extrapolation(tmp_path):
    day = date(2026, 1, 1)
    begin, _ = utc_bounds(day)
    text = '\n'.join(line(begin+timedelta(hours=h), t=-999.9 if h else 25, rh=90, rain=1) for h in range(12))
    (tmp_path / 'met_smo_insitu_1_obop_hour_2026.txt').write_text(text)
    report = fetch_daily('Gml Smo', day, day+timedelta(days=1), cache_dir=tmp_path, offline=True)
    today = {r['variable_code']: r for r in report['records'] if r['local_date'] == str(day)}
    assert today['precipitation']['value'] == 12 and today['precipitation']['completeness_pct'] == 50
    assert today['air_temp']['value'] == 25 and today['air_temp']['completeness_pct'] == pytest.approx(100/24)
    assert all(r['value'] is None and r['completeness_pct'] == 0 and r['quality_flag']=='missing'
        for r in report['records'] if r['local_date'] != str(day))


def test_gml_annual_download_reused_across_variables(tmp_path):
    from io import BytesIO
    from unittest.mock import MagicMock
    response = MagicMock()
    response.__enter__.return_value = BytesIO(line(datetime(2026, 1, 1, 11)).encode())
    with patch('noaa_gml.urlopen', return_value=response) as request:
        client = GMLClient(tmp_path)
        for code in ['temperature_2m', 'relative_humidity', 'precipitation']:
            client.fetch_range('SMO', code, date(2026,1,1), date(2026,1,1))
    assert request.call_count == 1
    assert client.files[2026]['hours'] == 1


def test_airport_means_are_hour_weighted_and_rh_is_explicitly_derived():
    assert relative_humidity(30,20) == pytest.approx(55.07749010574444)
    assert relative_humidity(25,25) == 100
    assert relative_humidity(25,None) is None
    assert relative_humidity(25,30) is None
    day = date(2026, 1, 1)
    begin, _ = utc_bounds(day)
    def row(minutes, value):
        return dict(station_id='NSTU', var_id='temp', timestamp=(begin+timedelta(minutes=minutes)).isoformat(),value=value)
    value, pct = daily_sensor([row(0,20),row(30,24),row(60,30),row(60,30),row(120,None)],day)
    assert value == 26 and pct == pytest.approx(200/24)
    assert daily_sensor([row(0,0)],day)[0] == 0
    with pytest.raises(ValueError, match='Conflicting'):
        daily_sensor([row(0,20),row(0,30)],day)


def test_validation_and_unsupported_soil_do_not_invent_measurements(tmp_path):
    day = date(2026, 1, 1)
    report = fetch_daily('Airport5101', day, day, variables=['soil_moisture'])
    assert report['records'] == [] and report['unavailable_variables'] == ['soil_moisture']
    with pytest.raises(ValueError):
        fetch_daily('Gml Smo', day+timedelta(days=1), day)
    with pytest.raises(ValueError):
        fetch_daily('Other station', day, day)


def test_airport_default_zero_is_not_a_measurement_without_raw_temperature():
    assert sensor_values(dict(temp=0, dewp=0, rawOb='METAR NSTU ...')) == (None, None)
    assert sensor_values(dict(temp=0, dewp=0, rawOb='METAR NSTU 00/00')) == (0, 0)
    assert sensor_values(dict(temp=28.2, dewp=25.1, rawOb='METAR NSTU 28/25')) == (28.2, 25.1)
    assert sensor_values(dict(temp=0, dewp=None, rawOb='METAR NSTU 28/')) == (None, None)


def test_unpublished_gml_year_is_distinguished_from_provider_failure(tmp_path):
    from urllib.error import HTTPError
    with patch('noaa_gml.urlopen', side_effect=HTTPError('url',404,'Not Found',{},None)):
        client = GMLClient(tmp_path)
        assert client.fetch_range('SMO','precipitation',date(2026,1,1),date(2026,1,1)) == []
        assert client.files[2026]['available'] is False
    with patch('noaa_gml.urlopen', side_effect=HTTPError('url',503,'Unavailable',{},None)):
        with pytest.raises(RuntimeError, match='GML HTTP 503'):
            GMLClient(tmp_path,retries=0).annual(2026)
