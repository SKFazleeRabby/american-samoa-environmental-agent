"""Range/staging correctness, network budgets, restart safety, and chunk transactions."""
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import download_gap_data as daily
from gap_pipeline import (RawCache, RequestBudget, RequestLimitReached, fetch_window,
                          insert_batch, load_floors, plan, series_key, windows)

DAY = date(2026, 8, 1)
SOURCE = dict(station_id=1, variable_id=2, station_code='Aasu Uh', variable_code='precipitation',
              source_station_code='1312', source_variable_code='RF_1_Tot300s', aggregation='sum')


def observations(day, value=1., count=288):
    begin, _ = daily.utc_bounds(day)
    return [dict(station_id='1312', var_id='RF_1_Tot300s',
                 timestamp=(begin + timedelta(seconds=300*i)).isoformat(), value=value) for i in range(count)]


def test_windows_group_only_contiguous_days_and_honor_size():
    days = [DAY + timedelta(days=i) for i in [0, 1, 2, 4, 5]]
    assert list(windows(days, 2)) == [days[:2], days[2:3], days[3:]]


def test_range_results_equal_daily_math_and_cache_survives_repartition(tmp_path):
    days = [DAY + timedelta(days=i) for i in range(14)]
    client = MagicMock()
    raw = {day: observations(day, value=i / 10) for i, day in enumerate(days)}
    client.fetch_range.return_value = [row for rows in raw.values() for row in rows]
    cache = RawCache(tmp_path)
    result, hits, fetched = fetch_window(client, cache, SOURCE, days)
    client.fetch_range.assert_called_once_with('1312', 'RF_1_Tot300s', days[0], days[-1])
    assert (hits, fetched) == (0, 14)
    for day in days:
        assert daily.aggregate(result[day], '1312', 'RF_1_Tot300s', day, 300, 'sum', 95) == \
               daily.aggregate(raw[day], '1312', 'RF_1_Tot300s', day, 300, 'sum', 95)
    assert result[days[0]][0]['value'] == 0
    client.fetch_range.reset_mock()
    _, hits, fetched = fetch_window(client, cache, SOURCE, days[3:7])
    assert (hits, fetched) == (4, 0)
    client.fetch_range.assert_not_called()


def test_empty_days_are_cached_and_refresh_replaces_them(tmp_path):
    client = MagicMock()
    client.fetch_range.return_value = []
    cache = RawCache(tmp_path)
    assert fetch_window(client, cache, SOURCE, [DAY])[0] == {DAY: []}
    fetch_window(client, cache, SOURCE, [DAY])
    assert client.fetch_range.call_count == 1
    client.fetch_range.return_value = observations(DAY)
    result, _, _ = fetch_window(client, RawCache(tmp_path, refresh=True), SOURCE, [DAY])
    assert len(result[DAY]) == 288


def test_capped_range_splits_and_never_aggregates_truncated_rows(tmp_path):
    client = MagicMock()
    client.fetch_range.side_effect = [daily.RecordLimitReached('cap'), observations(DAY), observations(DAY + timedelta(days=1))]
    result, _, _ = fetch_window(client, RawCache(tmp_path), SOURCE, [DAY, DAY + timedelta(days=1)])
    assert client.fetch_range.call_count == 3
    assert len(result[DAY]) == 288
    client.fetch_range.side_effect = daily.RecordLimitReached('cap')
    with pytest.raises(daily.RecordLimitReached):
        fetch_window(client, RawCache(tmp_path, refresh=True), SOURCE, [DAY])


def test_completed_split_is_durable_when_second_half_fails(tmp_path):
    client = MagicMock()
    client.fetch_range.side_effect = [daily.RecordLimitReached('cap'), observations(DAY), RequestLimitReached('stop')]
    cache = RawCache(tmp_path)
    with pytest.raises(RequestLimitReached):
        fetch_window(client, cache, SOURCE, [DAY, DAY + timedelta(days=1)])
    assert len(cache.read(SOURCE, DAY)) == 288
    assert cache.read(SOURCE, DAY + timedelta(days=1)) is None


def test_cached_only_reads_expired_staging_without_network_and_rejects_misses(tmp_path):
    cache = RawCache(tmp_path)
    cache.write(SOURCE, DAY, [])
    path = cache.path(SOURCE, DAY)
    item = json.loads(path.read_text())
    item['fetched_utc'] = '2000-01-01T00:00:00+00:00'
    path.write_text(json.dumps(item))
    assert cache.read(SOURCE, DAY) is None
    client = MagicMock()
    offline = RawCache(tmp_path, offline=True)
    assert fetch_window(client, offline, SOURCE, [DAY])[0] == {DAY: []}
    client.fetch_range.assert_not_called()
    with pytest.raises(RuntimeError, match='No staged response'):
        fetch_window(client, offline, SOURCE, [DAY + timedelta(days=1)])


def test_wrong_series_never_published_and_request_budget_is_exact(tmp_path):
    client = MagicMock()
    client.fetch_range.return_value = [dict(observations(DAY)[0], station_id='999')]
    cache = RawCache(tmp_path)
    with pytest.raises(ValueError, match='unexpected'):
        fetch_window(client, cache, SOURCE, [DAY])
    assert cache.read(SOURCE, DAY) is None
    budget = RequestBudget(2)
    budget.reserve(); budget.reserve()
    with pytest.raises(RequestLimitReached):
        budget.reserve()
    assert budget.count == 2


def test_chunk_write_uses_one_transaction_and_preserves_committed_counts_on_failure():
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value.rowcount = 1
    report = dict(inserted=0, unchanged=0, remaining=2, commit_batches=0, database_seconds=0.,
                  sources=[dict(inserted=0, unchanged=0)])
    buffer = [(0, ('row1',)), (0, ('row2',))]
    insert_batch(conn, buffer, report)
    assert report['inserted'] == 1 and report['unchanged'] == 1 and report['remaining'] == 0
    assert report['commit_batches'] == 1 and buffer == []
    conn.transaction.assert_called_once()
    conn.cursor.return_value.__enter__.return_value.executemany.side_effect = RuntimeError('database failure')
    buffer = [(0, ('row3',))]
    with pytest.raises(RuntimeError):
        insert_batch(conn, buffer, report)
    assert report['inserted'] == 1 and len(buffer) == 1  # Nothing falsely acknowledged.


def test_scan_floor_keeps_older_holes_after_later_day_committed():
    conn = MagicMock()
    def execute(sql, params=None):
        result = MagicMock()
        if 'to_regclass' in sql:
            result.fetchone.return_value = {'ready': True}
        elif 'max(local_date)' in sql:
            result.fetchone.return_value = {'latest': DAY + timedelta(days=2)}
        else:
            result.__iter__.return_value = iter([{'local_date': DAY + timedelta(days=2)}])
        return result
    conn.execute.side_effect = execute
    report = dict(sources=[], skipped=[], remaining=0)
    args = SimpleNamespace(start=None, end=DAY + timedelta(days=2), window_days=14)
    tasks = plan(conn, [SOURCE], args, report, {}, 300, {series_key(SOURCE): str(DAY)})
    assert report['remaining'] == 2
    assert tasks[0][2] == [DAY, DAY + timedelta(days=1)]


def test_corrupt_scan_checkpoint_is_not_silently_ignored(tmp_path):
    path = tmp_path / 'scan-floors.json'
    assert load_floors(path) == {}
    path.write_text('garbled')
    with pytest.raises(RuntimeError, match='Invalid gap scan checkpoint'):
        load_floors(path)


def test_empty_history_gets_a_bounded_seed_and_explicit_start_wins():
    conn = MagicMock()
    def execute(sql, params=None):
        result = MagicMock()
        result.fetchone.return_value = {'ready': True} if 'to_regclass' in sql else {'latest': None}
        result.__iter__.return_value = iter([])
        return result
    conn.execute.side_effect = execute
    args = SimpleNamespace(start=None, end=DAY, window_days=14, initial_lookback_days=30)
    report = dict(sources=[], skipped=[], remaining=0)
    floors = {}
    tasks = plan(conn, [SOURCE], args, report, {}, 300, floors)
    assert report['remaining'] == 30 and report['sources'][0]['initial_seed']
    assert floors[series_key(SOURCE)] == str(DAY - timedelta(days=29))
    assert tasks[0][2][-1] == DAY  # Latest window first, with all older days still checkpointed.
    args.start = DAY - timedelta(days=2)
    report = dict(sources=[], skipped=[], remaining=0)
    plan(conn, [SOURCE], args, report, {}, 300, floors)
    assert report['remaining'] == 3 and not report['sources'][0]['initial_seed']
    args.start, args.initial_lookback_days = None, 0
    report = dict(sources=[], skipped=[], remaining=0)
    assert plan(conn, [SOURCE], args, report, {}, 300, {}) == []
    assert report['skipped']


def test_soil_moisture_native_fraction_is_converted_to_database_percent(tmp_path):
    source = {**SOURCE, 'source_variable_code': 'SM_1_Avg', 'unit': '%'}
    assert daily.database_value(.215, source) == 21.5
    assert daily.database_value(0., source) == 0.
    assert daily.database_value(None, source) is None
    assert daily.database_value(.215, {**source, 'unit': 'm³/m³'}) == .215
    with pytest.raises(ValueError, match='Unsupported target'):
        daily.database_value(.215, {**source, 'unit': 'unknown'})
    with pytest.raises(ValueError, match='unexpected'):
        fetch_window(MagicMock(fetch_range=MagicMock(return_value=[
            dict(observations(DAY)[0], variable='WRONG')])), RawCache(tmp_path), SOURCE, [DAY])
