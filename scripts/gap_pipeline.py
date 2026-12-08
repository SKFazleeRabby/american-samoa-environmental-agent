"""Resumable range downloads, durable raw staging, and batched daily ingestion."""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta
import hashlib
import json
import logging
import math
from pathlib import Path
from threading import Lock
import time

import download_gap_data as daily
from ingestion_common import OBSERVATION_GAP_FILL, ROOT, configure, connect, setting
from noaa_awc import AWCClient, ProviderClient, register_source, oldest_available_day, daily_rainfall, daily_sensor
from noaa_gml import GMLClient, register_source as register_gml

logger = logging.getLogger(__name__)


class RequestLimitReached(RuntimeError):
    pass


class RequestBudget:
    def __init__(self, limit=0):
        self.limit, self.count, self.lock = limit, 0, Lock()

    def reserve(self):
        with self.lock:
            if self.limit and self.count >= self.limit:
                raise RequestLimitReached('HTTP request budget reached; resume from staged days')
            self.count += 1


class RawCache:
    """One atomic file per series/day, so changing window sizes cannot lose resume progress."""
    def __init__(self, root, ttl=86400, refresh=False, offline=False):
        self.root, self.ttl, self.refresh, self.offline = Path(root), ttl, refresh, offline

    def path(self, source, day):
        identity = [source.get('api_endpoint') or daily.ENDPOINT, str(source['source_station_code']), source['source_variable_code'], str(day), 'utc-day-v1']
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        return self.root / key[:2] / (key + '.json')

    def read(self, source, day, staged=False):
        if self.refresh and not staged:
            return None
        try:
            item = json.loads(self.path(source, day).read_text(encoding='utf-8'))
            if (item['version'] != 1 or item['day'] != str(day)
                    or str(item['station']) != str(source['source_station_code'])
                    or item['variable'] != source['source_variable_code']
                    or not isinstance(item['records'], list)):
                return None
            age = (datetime.now(daily.UTC) - datetime.fromisoformat(item['fetched_utc'])).total_seconds()
            if not (self.offline or staged) and (age < 0 or age > self.ttl):
                return None
            return item['records']
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write(self, source, day, records):
        payload = dict(version=1, station=str(source['source_station_code']), variable=source['source_variable_code'],
                       day=str(day), fetched_utc=datetime.now(daily.UTC).isoformat(), records=records)
        daily.save_report(self.path(source, day), payload, time.monotonic())


def windows(days, size):
    group = []
    for day in sorted(set(days)):
        if group and (day != group[-1] + timedelta(days=1) or len(group) >= size):
            yield group
            group = []
        group.append(day)
    if group:
        yield group


def partition(records, source, first, last):
    """Validate series identity and UTC timestamps before publishing any range cache."""
    groups = defaultdict(list)
    begin, _ = daily.utc_bounds(first)
    _, end = daily.utc_bounds(last)
    for row in records:
        if (str(row.get('station_id', source['source_station_code'])) != str(source['source_station_code'])
                or any(row.get(key, source['source_variable_code']) != source['source_variable_code']
                       for key in ('var_id', 'variable'))):
            raise ValueError('HCDP returned an unexpected station or variable')
        stamp = datetime.fromisoformat(str(row['timestamp']).replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=daily.UTC)
        if begin <= stamp < end:
            groups[stamp.astimezone(daily.LOCAL).date()].append(row)
    return groups


def stage_range(client, cache, source, days):
    """Split capped responses; persist each successful half even if its sibling fails."""
    first, last = days[0], days[-1]
    try:
        records = client.fetch_range(source['source_station_code'], source['source_variable_code'], first, last)
    except daily.RecordLimitReached:
        if len(days) == 1:
            raise  # A capped day cannot be aggregated safely.
        middle = len(days) // 2
        stage_range(client, cache, source, days[:middle])
        stage_range(client, cache, source, days[middle:])
        return
    groups = partition(records, source, first, last)
    for day in days:
        cache.write(source, day, groups.get(day, []))


def fetch_window(client, cache, source, days):
    cached = {day: cache.read(source, day) for day in days}
    missing = [day for day, records in cached.items() if records is None]
    if missing and cache.offline:
        raise RuntimeError(f'No staged response for {missing[0]}; run download-only first')
    for group in windows(missing, len(days)):
        stage_range(client, cache, source, group)
    results = {day: cached[day] if cached[day] is not None else cache.read(source, day, staged=True) for day in days}
    if any(records is None for records in results.values()):
        raise RuntimeError('Staged response disappeared or is invalid')
    return results, len(days) - len(missing), len(missing)


def insert_batch(conn, pending, report):
    """One transaction per chunk, pipelined statements, existing usable values preserved."""
    if not pending:
        return
    grouped = defaultdict(list)
    for index, values in pending:
        grouped[index].append(values)
    outcomes = {}
    started = time.monotonic()
    with conn.transaction():
        with conn.cursor() as cursor:
            for index, rows in grouped.items():
                cursor.executemany(OBSERVATION_GAP_FILL, rows)
                outcomes[index] = (cursor.rowcount, len(rows) - cursor.rowcount)
    for index, (inserted, unchanged) in outcomes.items():
        report['inserted'] += inserted
        report['unchanged'] += unchanged
        report['sources'][index]['inserted'] += inserted
        report['sources'][index]['unchanged'] += unchanged
    report['remaining'] -= len(pending)
    report['commit_batches'] += 1
    report['database_seconds'] += time.monotonic() - started
    logger.info('Committed batch days=%d inserted=%d unchanged=%d elapsed=%.3fs', len(pending),
                sum(i for i, _ in outcomes.values()), sum(u for _, u in outcomes.values()), time.monotonic() - started)
    pending.clear()


def series_key(source):
    return json.dumps([str(source['source_station_code']), source['source_variable_code']])


def load_floors(path):
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
        if payload.get('version') != 1 or not isinstance(payload.get('floors'), dict):
            raise ValueError('Invalid scan checkpoint')
        for value in payload['floors'].values():
            date.fromisoformat(value)
        return payload['floors']
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError('Invalid gap scan checkpoint; restore it or supply a separate cache directory and explicit --start') from exc


def plan(conn, sources, args, report, overrides, interval, floors=None):
    floors = floors if floors is not None else {}
    available = conn.execute("SELECT to_regclass('dashboard_daily_observations') IS NOT NULL AS ready").fetchone()['ready']
    tasks = []
    for source in sources:
        if available:
            latest = conn.execute('SELECT max(local_date) AS latest FROM dashboard_daily_observations '
                                  'WHERE station_id=%s AND variable_id=%s',
                                  (source['station_id'], source['variable_id'])).fetchone()['latest']
            start = args.start or (latest + timedelta(days=1) if latest else None)
        else:
            start, latest = daily.download_start(conn, source, args.start)
        key = series_key(source)
        previous = date.fromisoformat(floors[key]) if key in floors else None
        if not args.start and previous is not None:
            start = min(start, previous) if start else previous
        initial_seed = start is None and getattr(args, 'initial_lookback_days', 0) > 0
        if initial_seed:
            start = args.end - timedelta(days=args.initial_lookback_days - 1)
        if source.get('source') == 'noaa_awc' and start is not None and start < oldest_available_day():
            report.setdefault('unavailable_ranges', []).append(dict(station=source['station_code'],
                variable=source['variable_code'], start=str(start),
                end=str(min(args.end,oldest_available_day()-timedelta(days=1))),
                reason='NOAA METAR recent-history retention; older archive required'))
            start = oldest_available_day()
        if start is None:
            report['skipped'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                          reason='No usable daily history; supply --start to seed this variable'))
            continue
        gaps = []
        if start <= args.end:
            if available:
                present = {r['local_date'] for r in conn.execute(
                    'SELECT local_date FROM dashboard_daily_observations WHERE station_id=%s '
                    'AND variable_id=%s AND local_date BETWEEN %s AND %s',
                    (source['station_id'], source['variable_id'], start, args.end))}
                gaps = [start + timedelta(days=n) for n in range((args.end - start).days + 1)
                        if start + timedelta(days=n) not in present]
            else:
                gaps = daily.missing_days(conn, source, start, args.end)
        index = len(report['sources'])
        report['sources'].append(dict(station=source['station_code'], variable=source['variable_code'],
            start=str(start), end=str(args.end), latest_usable_date=str(latest) if latest else None,
            initial_seed=initial_seed,
            missing_days=len(gaps), processed=0, inserted=0, unchanged=0, insufficient=0, failed=0,
            downloaded_days=0, cached_days=0))
        report['remaining'] += len(gaps)
        if start <= args.end:
            floors[key] = str(min(start, previous) if previous else start)
        cadence = overrides.get(source['source_variable_code'], interval)
        if source.get('source') in {'noaa_gml', 'noaa_awc'}:
            cadence = 3600
        size = min(args.window_days, max(1, 9000 // (86400 // cadence)))
        if source.get('source') == 'noaa_awc':
            size = min(size,2)
        tasks.extend((index, source, group, cadence) for group in windows(gaps, size))
        logger.info('Planned station=%s variable=%s gaps=%d window_days=%d',
                    source['station_code'], source['variable_code'], len(gaps), size)
    report['source_count'] = len(report['sources'])
    report['planned_windows'] = len(tasks)
    # Current conditions arrive first. Persisted scan floors keep older holes
    # discoverable if a later day is committed before a crash or request limit.
    return sorted(tasks, key=lambda task: task[2][-1], reverse=True)


def run(conn, tasks, client, cache, args, report, started, minimum):
    iterator, active, buffer = iter(tasks), {}, []
    failed_sources, budget_exhausted = set(), False
    last_commit = time.monotonic()
    report['phase'] = 'downloading'
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        def submit():
            for task in iterator:
                index, source, days, cadence = task
                if index in failed_sources:
                    continue
                active[pool.submit(fetch_window, client, cache, source, days)] = task
                return True
            return False
        for _ in range(args.workers * 2):
            if not submit():
                break
        while active:
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                index, source, days, cadence = active.pop(future)
                summary = report['sources'][index]
                report['current'] = dict(station=source['station_code'], variable=source['variable_code'],
                                         start=str(days[0]), end=str(days[-1]))
                try:
                    records, hits, downloaded = future.result()
                    report['cached_days'] += hits
                    report['downloaded_days'] += downloaded
                    summary['cached_days'] += hits
                    summary['downloaded_days'] += downloaded
                    for day, rows in records.items():
                        if args.download_only:
                            continue
                        if source.get('source') == 'noaa_awc':
                            if source['variable_code'] == 'precipitation':
                                if source['unit'] != 'mm':
                                    raise ValueError('NOAA rainfall target unit must be mm')
                                value, completeness = daily_rainfall(rows, day)
                            else:
                                value, completeness = daily_sensor(rows, day)
                        else:
                            value, completeness = daily.aggregate(rows, source['source_station_code'],
                                source['source_variable_code'], day, cadence, source['aggregation'], 0)
                        value = daily.database_value(value, source)
                        report['processed'] += 1
                        summary['processed'] += 1
                        quality = 'missing' if value is None else 'partial' if completeness < minimum else 'unreviewed'
                        if quality != 'unreviewed':
                            report['insufficient'] += 1
                            summary['insufficient'] += 1
                        report['missing_days' if value is None else 'partial_days' if quality == 'partial' else 'complete_days'] += 1
                        provenance = ('noaa_gml_hourly' if source.get('source') == 'noaa_gml' else
                            'noaa_awc_metar_24h_max' if source.get('source') == 'noaa_awc' and source['variable_code'] == 'precipitation' else
                            'noaa_awc_rh_derived' if source.get('source') == 'noaa_awc' and source['variable_code'] == 'relative_humidity' else
                            'noaa_awc_hourly_mean' if source.get('source') == 'noaa_awc' else 'hcdp_mesonet')
                        buffer.append((index, (source['station_id'], source['variable_id'], 86400,
                            daily.utc_bounds(day)[0], day, value, quality, completeness, provenance)))
                        if len(buffer) >= args.insert_batch_size:
                            insert_batch(conn, buffer, report)
                            last_commit = time.monotonic()
                except RequestLimitReached:
                    budget_exhausted = True
                except (RuntimeError, ValueError, KeyError, OSError) as exc:
                    failed_sources.add(index)
                    summary['failed'] += 1
                    message = str(exc).replace(client.token, '[REDACTED]') if client.token else str(exc)
                    report['errors'].append(dict(station=source['station_code'], variable=source['variable_code'],
                        start=str(days[0]), end=str(days[-1]), error=message[:500]))
                    logger.error('Window failed station=%s variable=%s range=%s..%s error=%s',
                                 source['station_code'], source['variable_code'], days[0], days[-1], message)
                if buffer and time.monotonic() - last_commit >= 2:
                    insert_batch(conn, buffer, report)
                    last_commit = time.monotonic()
                report['requested'] = client.budget.count
                report['finished_windows'] += 1
                daily.save_report(args.report, report, started)
                logger.info('Progress windows=%d/%d requests=%d downloaded_days=%d cached_days=%d '
                            'inserted=%d insufficient=%d errors=%d', report['finished_windows'], len(tasks),
                            report['requested'], report['downloaded_days'], report['cached_days'], report['inserted'],
                            report['insufficient'], len(report['errors']))
                if not budget_exhausted:
                    submit()
    insert_batch(conn, buffer, report)
    report['request_budget_reached'] = budget_exhausted


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--start', type=date.fromisoformat)
    parser.add_argument('--end', type=date.fromisoformat)
    parser.add_argument('--stations', nargs='+')
    parser.add_argument('--variables', nargs='+')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--max-requests', type=int, default=0, help='Maximum HTTP attempts, including retries/splits; 0=unlimited')
    parser.add_argument('--report', type=Path, default=ROOT / 'outputs/ingestion/gap-report.json')
    parser.add_argument('--cache-dir', type=Path, default=ROOT / 'outputs/ingestion/hcdp-cache')
    parser.add_argument('--workers', type=int)
    parser.add_argument('--window-days', type=int)
    parser.add_argument('--insert-batch-size', type=int)
    parser.add_argument('--initial-lookback-days', type=int,
                        help='Seed a series with no history from recent completed days; default 30, 0 disables')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--download-only', action='store_true', help='Stage raw responses without inserting observations')
    mode.add_argument('--cached-only', action='store_true', help='Clean/insert staged responses without network calls, including expired cache')
    parser.add_argument('--refresh-cache', action='store_true')
    args = parser.parse_args(argv)
    configure(args.env_file)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    args.end = args.end or datetime.now(daily.LOCAL).date() - timedelta(days=1)
    args.workers = args.workers if args.workers is not None else int(setting('HCDP_WORKERS', '4'))
    args.window_days = args.window_days if args.window_days is not None else int(setting('HCDP_WINDOW_DAYS', '14'))
    args.insert_batch_size = args.insert_batch_size if args.insert_batch_size is not None else int(setting('HCDP_INSERT_BATCH_SIZE', '250'))
    args.initial_lookback_days = (args.initial_lookback_days if args.initial_lookback_days is not None
                                 else int(setting('HCDP_INITIAL_LOOKBACK_DAYS', '30')))
    interval = int(setting('HCDP_INTERVAL_SECONDS', '300'))
    overrides = json.loads(setting('HCDP_INTERVAL_OVERRIDES', '{}') or '{}')
    minimum = float(setting('HCDP_MIN_COMPLETENESS', '95'))
    ttl = float(setting('HCDP_CACHE_TTL_SECONDS', '86400'))
    timeout, retries = float(setting('HCDP_TIMEOUT_SECONDS', '45')), int(setting('HCDP_RETRIES', '3'))
    if (args.end >= datetime.now(daily.LOCAL).date() or args.start and args.start > args.end
            or args.max_requests < 0 or not 1 <= args.workers <= 8 or not 1 <= args.window_days <= 31
            or not 1 <= args.insert_batch_size <= 5000 or args.cached_only and args.refresh_cache
            or not 0 <= args.initial_lookback_days <= 366
            or not 0 <= minimum <= 100 or not math.isfinite(ttl) or ttl <= 0
            or not math.isfinite(timeout) or timeout <= 0 or not 0 <= retries <= 10):
        parser.error('Invalid date range, concurrency, batch size, cache, completeness, or HTTP settings')
    if not isinstance(overrides, dict) or any(not isinstance(n, int) or n <= 0 or 86400 % n for n in [interval, *overrides.values()]):
        parser.error('Sampling intervals must be positive integer divisors of 86400')
    token = setting('HCDP_API', setting('HCDP_API_TOKEN')).strip()
    budget = RequestBudget(args.max_requests)
    client = ProviderClient(daily.HCDPClient(token, timeout, retries, budget), AWCClient(timeout,retries,budget),
        GMLClient(args.cache_dir.parent / 'noaa-gml', timeout, retries, budget))
    cache = RawCache(args.cache_dir, ttl, args.refresh_cache, args.cached_only)
    started = time.monotonic()
    report = dict(generated_utc=datetime.now(daily.UTC).isoformat(), timezone='Pacific/Pago_Pago',
        status='running', phase='scanning', current=None, mode='backfill' if args.start else 'forward_update',
        pipeline='partial-and-noaa-v2', dry_run=args.dry_run, download_only=args.download_only,
        cached_only=args.cached_only, workers=args.workers, window_days=args.window_days,
        insert_batch_size=args.insert_batch_size, requested=0, inserted=0, unchanged=0, processed=0,
        initial_lookback_days=args.initial_lookback_days,
        insufficient=0, remaining=0, completed_sources=0, downloaded_days=0, cached_days=0,
        partial_days=0, missing_days=0, complete_days=0,
        finished_windows=0, commit_batches=0, database_seconds=0., sources=[], skipped=[], errors=[])
    floors_path = args.cache_dir / 'scan-floors.json'
    floors = load_floors(floors_path)
    previous_summaries = []
    if args.report.exists() and not floors:
        try:
            previous_summaries = json.loads(args.report.read_text(encoding='utf-8')).get('sources', [])
        except (ValueError, OSError):
            pass
    with connect() as conn:
        conn.autocommit = True
        if not args.dry_run and not conn.execute("SELECT pg_try_advisory_lock(hashtext('hcdp-gap-fill')) AS acquired").fetchone()['acquired']:
            raise RuntimeError('Another gap-fill worker is already active')
        if not args.dry_run:
            daily.register_mesonet_sensors(conn)
            register_source(conn)
            register_gml(conn)
        sources = daily.source_rows(conn, args.stations, args.variables)
        if not token and not (args.dry_run or args.cached_only) and any(s.get('source','mesonet') == 'mesonet' for s in sources):
            parser.error('Set HCDP_API for Mesonet, or select Airport5101/use cached-only')
        client.configure(sources)
        mapped = {source['station_code'] for source in sources}
        if not args.stations:
            for station in conn.execute("SELECT code FROM stations WHERE status='active' AND category='weather'"):
                if station['code'] not in mapped:
                    report['skipped'].append(dict(station=station['code'], reason='No selected active HCDP Mesonet mapping'))
        # Adopt the previous daily worker's discovered backlog on first upgrade.
        for source in sources:
            for previous in previous_summaries:
                if (previous.get('station') == source['station_code']
                        and previous.get('variable') == source['variable_code'] and previous.get('start')):
                    floors[series_key(source)] = str(date.fromisoformat(previous['start']))
        if args.stations and set(args.stations) - {s['station_code'] for s in sources}:
            parser.error('Requested station has no active HCDP mapping')
        if args.variables and set(args.variables) - {s['variable_code'] for s in sources}:
            parser.error('Requested variable has no active HCDP mapping')
        try:
            tasks = plan(conn, sources, args, report, overrides, interval, floors)
            if not args.dry_run:
                daily.save_report(floors_path, dict(version=1, floors=floors), started)
            report['planning_seconds'] = time.monotonic() - started
            daily.save_report(args.report, report, started)
            if not args.dry_run:
                run(conn, tasks, client, cache, args, report, started, minimum)
            report['completed_sources'] = sum(
                (s['downloaded_days'] + s['cached_days'] if args.download_only else s['processed']) == s['missing_days']
                for s in report['sources'])
        except Exception as exc:
            # Raw responses and scan floors remain durable after a DB rollback.
            report['errors'].append(dict(error=type(exc).__name__, reason='Pipeline stopped; staged responses retained'))
            report['status'], report['phase'] = 'failed', 'finished'
            daily.save_report(args.report, report, started)
            logger.error('Gap fill stopped: %s; staged responses retained for resume', type(exc).__name__)
            return 1
    report['status'] = ('partial_failure' if report['errors'] else 'dry_run' if args.dry_run
                        else 'request_limit' if report.get('request_budget_reached')
                        else 'staged' if args.download_only else 'gaps_remaining' if report['remaining']
                        else 'complete_with_missing' if report['partial_days'] or report['missing_days'] else 'complete')
    report['phase'], report['current'] = 'finished', None
    report['gml_annual_files'] = list(client.gml.files.values())
    daily.save_report(args.report, report, started)
    logger.info('Gap fill finished status=%s requests=%d inserted=%d cached_days=%d batches=%d elapsed=%.1fs',
        report['status'], report['requested'], report['inserted'], report['cached_days'], report['commit_batches'], report['elapsed_seconds'])
    return 1 if report['errors'] else 0
