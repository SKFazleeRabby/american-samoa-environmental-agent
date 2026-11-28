from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from noaa_awc import AWCClient, daily_rainfall, oldest_available_day
from download_gap_data import utc_bounds, RecordLimitReached
from gap_pipeline import RequestBudget, plan

DAY=date(2026,11,27)

def reading(value, hour=1):
    return dict(station_id='NSTU',var_id='pcp24hr',timestamp=(utc_bounds(DAY)[0]+timedelta(hours=hour)).isoformat(),value=value)


def test_airport_follows_r_max_summary_inch_to_mm_and_percent_contract():
    assert daily_rainfall([reading(.1),reading(.2,2),reading(.2,3)],DAY)==(5.08,100.)
    assert daily_rainfall([reading(0)],DAY)==(0.,100.)
    assert daily_rainfall([reading(None)],DAY)==(None,0.)
    assert daily_rainfall([],DAY)==(None,0.)
    assert daily_rainfall([reading(float('nan')),reading(-1)],DAY)==(None,0.)


def test_noaa_uses_samoa_report_date_and_validates_station():
    midnight=utc_bounds(DAY)[0]
    before=reading(2);before['timestamp']=(midnight-timedelta(seconds=1)).isoformat()
    after=reading(3);after['timestamp']=(midnight+timedelta(days=1)).isoformat()
    assert daily_rainfall([before,reading(.1),after],DAY)==(2.54,100.)
    with pytest.raises(ValueError): daily_rainfall([dict(reading(.1),station_id='OTHER')],DAY)


def response(payload,status=200):
    result=MagicMock()
    result.__enter__.return_value=io.StringIO(json.dumps(payload))
    result.__enter__.return_value.status=status
    return result


def test_awc_public_request_has_custom_user_agent_date_bounds_and_retains_raw_report():
    stamp=(utc_bounds(DAY)[0]+timedelta(hours=1)).timestamp()
    data=[dict(icaoId='NSTU',obsTime=stamp,pcp24hr=.1,rawOb='METAR NSTU ...',precip=20)]
    budget=RequestBudget()
    with patch('noaa_awc.urlopen',return_value=response(data)) as request:
        rows=AWCClient(budget=budget).fetch_range('NSTU','pcp24hr',DAY,DAY)
    assert budget.count==1 and rows[0]['value']==.1
    assert rows[0]['raw_metar']=='METAR NSTU ...'
    sent=request.call_args.args[0]
    assert 'Authorization' not in sent.headers and sent.headers['User-agent']
    assert 'hours=24' in sent.full_url and 'ids=NSTU' in sent.full_url and 'date=' in sent.full_url
    assert daily_rainfall(rows,DAY)==(2.54,100.)  # Never uses/sums hourly precipitation.


def test_noaa_empty_and_capped_responses():
    with patch('noaa_awc.urlopen',return_value=response([],204)):
        assert AWCClient().fetch_range('NSTU','pcp24hr',DAY,DAY)==[]
    with patch('noaa_awc.urlopen',return_value=response([{}]*400)):
        with pytest.raises(RecordLimitReached): AWCClient().fetch_range('NSTU','pcp24hr',DAY,DAY)


def test_noaa_retention_is_whole_samoa_days_not_an_unbounded_historical_request():
    now=datetime(2026,11,28,22,tzinfo=timezone.utc)
    assert oldest_available_day(now)==date(2026,10,30)
