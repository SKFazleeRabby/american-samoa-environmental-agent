"""Find missing daily weather observations and fill them from HCDP Mesonet.

Dates are inclusive American Samoa days (UTC-11). By default, download forward
from the latest usable daily value per station/variable. Use --start to backfill
older holes. Existing usable daily observations are preserved.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time as day_time, timedelta, timezone
import json
import logging
import math
from pathlib import Path
import tempfile
import time
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ingestion_common import ROOT, OBSERVATION_FILL, configure, connect, number, setting

LOCAL = timezone(timedelta(hours=-11))
UTC = timezone.utc
ENDPOINT = 'https://api.hcdp.ikewai.org/mesonet/db/measurements'
logger = logging.getLogger(__name__)

# Confirmed UH Samoa Mesonet sensor series. Register at worker startup so an
# existing database receives corrected mappings without reimporting history.
MESONET_SENSOR_STATIONS = ('1311', '1312', '1313', '1316', '1319')
MESONET_SENSOR_VARIABLES = {
    'soil_moisture': ('SM_1_Avg', 'Soil Moisture', '%'),
    'relative_humidity': ('RH_1_Avg', 'Relative Humidity', '%'),
    'solar_radiation': ('SWin_1_Avg', 'Solar Radiation', 'W/m²'),
}


def register_mesonet_sensors(conn):
    """Idempotently repair sensor sources for the five confirmed active stations.

    Existing observation values and variable units are preserved. Other station
    networks, inactive stations, and unsupported station IDs are not enabled.
    """
    for code, (remote, name, unit) in MESONET_SENSOR_VARIABLES.items():
        conn.execute('''INSERT INTO variables (code,name,unit,aggregation,mesonet_code,category,network)
            VALUES (%s,%s,%s,'mean',%s,'weather','synoptic')
            ON CONFLICT (code) DO UPDATE SET mesonet_code=EXCLUDED.mesonet_code''',
            (code, name, unit, remote))
        conn.execute('''INSERT INTO sources
            (station_id,variable_id,source,source_station_code,source_variable_code,api_endpoint,is_active)
            SELECT s.id,v.id,'mesonet',s.external_id,%s,%s,true
            FROM stations s CROSS JOIN variables v
            WHERE s.status='active' AND s.category='weather' AND s.source_network='mesonet'
              AND s.external_id=ANY(%s) AND v.code=%s
            ON CONFLICT (station_id,variable_id,source) DO UPDATE SET
                source_station_code=EXCLUDED.source_station_code,
                source_variable_code=EXCLUDED.source_variable_code,
                api_endpoint=EXCLUDED.api_endpoint,is_active=true''',
            (remote, ENDPOINT, list(MESONET_SENSOR_STATIONS), code))
    logger.info('Refreshed confirmed Mesonet soil moisture, humidity and solar radiation source mappings')


class RecordLimitReached(ValueError):
    """A range must be split before its observations can be trusted."""


def save_report(path, report, started):
    """Publish a complete snapshot so readers never see a partially written JSON file."""
    report['updated_utc'] = datetime.now(UTC).isoformat()
    report['elapsed_seconds'] = round(time.monotonic() - started, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, indent=2)
            handle.write('\n')
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def utc_bounds(day):
    begin = datetime.combine(day, day_time.min, LOCAL).astimezone(UTC)
    return begin, begin + timedelta(days=1)


def aggregate(records, station_id, variable_code, day, interval, method, minimum):
    """Deduplicate grid-aligned readings and never treat missing rain as zero."""
    slots = {}
    begin, end = utc_bounds(day)
    for row in records:
        if str(row.get('station_id', station_id)) != str(station_id):
            raise ValueError('HCDP returned an unexpected station')
        if any(row.get(key, variable_code) != variable_code for key in ('var_id', 'variable')):
            raise ValueError('HCDP returned an unexpected variable')
        stamp = datetime.fromisoformat(str(row['timestamp']).replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)  # local_tz deliberately omitted from request
        if not begin <= stamp < end:
            continue
        seconds = (stamp - begin).total_seconds()
        if seconds % interval:
            raise ValueError('Sampling interval mismatch; configure HCDP_INTERVAL_SECONDS or its overrides')
        value = number(row['value'])
        if method == 'sum' and value is not None and value < 0:
            value = None
        if stamp in slots and slots[stamp] is not None and value is not None and slots[stamp] != value:
            raise ValueError('Conflicting duplicate HCDP measurements')
        if stamp not in slots or value is not None:
            slots[stamp] = value
    values = [value for value in slots.values() if value is not None]
    expected = 86400 // interval
    completeness = len(values) / expected * 100
    if not values or len(values) < math.ceil(expected * minimum / 100):
        return None, completeness
    total = math.fsum(values)
    return (total if method == 'sum' else total / len(values)), completeness


def database_value(value, source):
    """HCDP SM_1_Avg is m³/m³; the application's soil-moisture unit is %."""
    if value is None or source['source_variable_code'] != 'SM_1_Avg':
        return value
    unit = source.get('unit')
    if unit == '%':
        converted = value * 100
        if not math.isfinite(converted):
            raise ValueError('Nonfinite converted soil moisture')
        return converted
    if unit in {'m³/m³', 'm^3/m^3', 'm3/m3'}:
        return value
    raise ValueError('Unsupported target soil-moisture unit')


class HCDPClient:
    def __init__(self, token, timeout=45, retries=3, budget=None):
        self.token, self.timeout, self.retries = token, timeout, retries
        self.budget = budget

    def fetch(self, station_id, variable_code, day):
        return self.fetch_range(station_id, variable_code, day, day)

    def fetch_range(self, station_id, variable_code, first_day, last_day):
        begin, _ = utc_bounds(first_day)
        _, end = utc_bounds(last_day)
        day = f'{first_day}..{last_day}'
        params = dict(station_ids=station_id, var_ids=variable_code,
                      start_date=begin.isoformat(), end_date=(end - timedelta(seconds=1)).isoformat(),
                      location='american_samoa', row_mode='json', limit=10000)
        request = Request(ENDPOINT + '?' + urlencode(params),
                          headers={'Authorization': 'Bearer ' + self.token,
                                   'Accept': 'application/json', 'User-Agent': 'ASDroughtIngestion/1.0'})
        for attempt in range(self.retries + 1):
            if self.budget is not None:
                self.budget.reserve()
            attempt_started = time.monotonic()
            logger.info('HCDP station=%s variable=%s date=%s attempt=%d/%d timeout=%.1fs',
                        station_id, variable_code, day, attempt + 1, self.retries + 1, self.timeout)
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = json.load(response)
                if isinstance(payload, dict):
                    payload = payload.get('data', payload.get('measurements'))
                if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
                    raise ValueError('HCDP returned an unexpected JSON schema')
                if len(payload) >= 10000:
                    raise RecordLimitReached('HCDP record limit reached; refusing potentially truncated data')
                logger.info('HCDP response station=%s variable=%s date=%s records=%d elapsed=%.1fs',
                            station_id, variable_code, day, len(payload), time.monotonic() - attempt_started)
                return payload
            except HTTPError as exc:
                if exc.code not in {429, 500, 502, 503, 504} or attempt == self.retries:
                    raise RuntimeError(f'HCDP HTTP {exc.code}') from None
                retry_after = exc.headers.get('Retry-After', '')
                wait = min(float(retry_after), 60) if retry_after.isdigit() else min(2 ** attempt, 30)
                detail = f'HTTP {exc.code}'
            except (URLError, TimeoutError, OSError) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                detail = f'{type(reason).__name__}: {reason}'
                if self.token:
                    detail = detail.replace(self.token, '[REDACTED]')
                detail = detail.replace('\n', ' ')[:240]
                if attempt == self.retries:
                    raise RuntimeError(f'HCDP connection failed after retries ({detail})') from None
                wait = min(2 ** attempt, 30)
            logger.warning('HCDP retry station=%s variable=%s date=%s attempt=%d/%d error=%s '
                           'elapsed=%.1fs retry_in=%.1fs', station_id, variable_code, day,
                           attempt + 1, self.retries + 1, detail, time.monotonic() - attempt_started, wait)
            time.sleep(wait)
        raise RuntimeError('No response from HCDP')


def source_rows(conn, stations, variables):
    rows = conn.execute('''SELECT s.code AS station_code, s.name, src.station_id, src.variable_id,
        src.source_station_code, src.source_variable_code, src.source, src.api_endpoint,
        v.code AS variable_code, v.aggregation, v.unit
        FROM sources src JOIN stations s ON s.id=src.station_id
        JOIN variables v ON v.id=src.variable_id
        WHERE s.status='active' AND s.category='weather' AND src.is_active
        AND src.source IN ('mesonet','noaa_awc','noaa_gml') AND src.source_station_code IS NOT NULL
        AND src.source_variable_code IS NOT NULL ORDER BY s.code,v.code''').fetchall()
    return [r for r in rows if (not stations or r['station_code'] in stations)
            and (not variables or r['variable_code'] in variables)]


def missing_days(conn, source, start, end):
    rows = conn.execute('''SELECT local_date FROM observations
        WHERE station_id=%s AND variable_id=%s AND interval_seconds=86400
        AND local_date BETWEEN %s AND %s AND quality_flag NOT IN ('invalid','missing')
        AND value > '-Infinity'::float8 AND value < 'Infinity'::float8''',
        (source['station_id'], source['variable_id'], start, end)).fetchall()
    present = {row['local_date'] for row in rows}
    return [start + timedelta(days=n) for n in range((end - start).days + 1)
            if start + timedelta(days=n) not in present]


def download_start(conn, source, explicit_start=None):
    """Keep independent station/variable watermarks so lagging variables are updated."""
    if explicit_start is not None:
        return explicit_start, None
    latest = conn.execute('''SELECT max(local_date) AS latest FROM observations
        WHERE station_id=%s AND variable_id=%s AND interval_seconds=86400
        AND quality_flag NOT IN ('invalid','missing')
        AND value > '-Infinity'::float8 AND value < 'Infinity'::float8''',
        (source['station_id'], source['variable_id'])).fetchone()['latest']
    return (latest + timedelta(days=1) if latest is not None else None), latest


def legacy_main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--start', type=date.fromisoformat,
                        help='Override forward updates and backfill from this date; default: day after latest usable daily value per station/variable')
    parser.add_argument('--end', type=date.fromisoformat, help='Default: yesterday in American Samoa')
    parser.add_argument('--stations', nargs='+', help='Canonical CSV station codes, e.g. "Aasu Uh"')
    parser.add_argument('--variables', nargs='+', help='Variable codes, e.g. precipitation air_temp')
    parser.add_argument('--dry-run', action='store_true', help='Report gaps without API requests or writes')
    parser.add_argument('--max-requests', type=int, default=0, help='0 = unlimited; bounded runs are resumable')
    parser.add_argument('--report', type=Path, default=ROOT / 'outputs/ingestion/gap-report.json')
    args = parser.parse_args(argv)
    configure(args.env_file)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s',
                        datefmt='%Y-%m-%dT%H:%M:%S%z')
    yesterday = datetime.now(LOCAL).date() - timedelta(days=1)
    end = args.end or yesterday
    if end > yesterday or (args.start and args.start > end) or args.max_requests < 0:
        parser.error('Use a valid completed-day range and nonnegative --max-requests')
    interval = int(setting('HCDP_INTERVAL_SECONDS', '300'))
    overrides = json.loads(setting('HCDP_INTERVAL_OVERRIDES', '{}') or '{}')
    if not isinstance(overrides, dict):
        parser.error('HCDP_INTERVAL_OVERRIDES must be a JSON object')
    minimum = float(setting('HCDP_MIN_COMPLETENESS', '95'))
    timeout, retries = float(setting('HCDP_TIMEOUT_SECONDS', '45')), int(setting('HCDP_RETRIES', '3'))
    if not 0 <= minimum <= 100 or timeout <= 0 or not 0 <= retries <= 10:
        parser.error('Invalid HCDP completeness, timeout or retry settings')
    for cadence in [interval, *overrides.values()]:
        if not isinstance(cadence, int) or cadence <= 0 or 86400 % cadence:
            parser.error('Sampling intervals must be positive integer divisors of 86400')
    token = setting('HCDP_API', setting('HCDP_API_TOKEN')).strip()
    if not args.dry_run and not token:
        parser.error('Set HCDP_API in .env, or use --dry-run')
    client = HCDPClient(token, timeout, retries)
    started = time.monotonic()
    report = dict(generated_utc=datetime.now(UTC).isoformat(), timezone='Pacific/Pago_Pago',
                  dry_run=args.dry_run, requested=0, inserted=0, insufficient=0, remaining=0,
                  processed=0, unchanged=0, completed_sources=0, current=None,
                  status='running', phase='scanning', sources=[], skipped=[], errors=[],
                  mode='backfill' if args.start else 'forward_update',
                  remaining_scope='Discovered source gaps; sources not scanned yet are excluded')
    save_report(args.report, report, started)
    logger.info('Gap fill started start=%s end=%s dry_run=%s max_requests=%s '
                'minimum_completeness=%.1f%% report=%s', args.start or 'day after latest usable day per series',
                end, args.dry_run, args.max_requests or 'unlimited', minimum, args.report)
    with connect() as conn:
        if not args.dry_run:
            register_mesonet_sensors(conn)
        sources = [s for s in source_rows(conn, args.stations, args.variables) if s.get('source','mesonet') == 'mesonet']
        report['source_count'] = len(sources)
        logger.info('Selected %d station-variable sources; mode=%s; processing requested dates in order',
                    len(sources), report['mode'])
        mapped_stations = {s['station_code'] for s in sources}
        if args.stations and set(args.stations) - mapped_stations:
            parser.error('Requested station has no active HCDP mapping: ' + ', '.join(set(args.stations) - mapped_stations))
        if args.variables and set(args.variables) - {s['variable_code'] for s in sources}:
            parser.error('Requested variable has no active HCDP mapping')
        for row in conn.execute("SELECT code FROM stations WHERE status='active' AND category='weather'"):
            if row['code'] not in mapped_stations and not args.stations:
                report['skipped'].append(dict(station=row['code'], reason='No selected active HCDP Mesonet mapping'))
                logger.info('Skipped station=%s: no selected active HCDP Mesonet mapping', row['code'])
        for source_index, source in enumerate(sources, 1):
            report['phase'] = 'scanning'
            report['current'] = dict(station=source['station_code'], variable=source['variable_code'],
                                     source_index=source_index, date=None)
            save_report(args.report, report, started)
            logger.info('Source %d/%d station=%s variable=%s: scanning missing daily values',
                        source_index, len(sources), source['station_code'], source['variable_code'])
            start, latest = download_start(conn, source, args.start)
            if start is None:
                report['skipped'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                              reason='No usable daily history; supply --start to seed this variable'))
                logger.info('Skipped station=%s variable=%s: no usable daily history; supply --start',
                            source['station_code'], source['variable_code'])
                report['completed_sources'] += 1
                save_report(args.report, report, started)
                continue
            if latest is not None:
                logger.info('Forward update station=%s variable=%s latest_usable_date=%s next_date=%s end=%s',
                            source['station_code'], source['variable_code'], latest, start, end)
            if start > end:
                logger.info('Up to date station=%s variable=%s latest_usable_date=%s requested_end=%s',
                            source['station_code'], source['variable_code'], latest, end)
            gaps = missing_days(conn, source, start, end) if start <= end else []
            summary = dict(station=source['station_code'], variable=source['variable_code'],
                           start=str(start), end=str(end), missing_days=len(gaps),
                           latest_usable_date=str(latest) if latest is not None else None,
                           processed=0, inserted=0, insufficient=0, unchanged=0, failed=0)
            report['sources'].append(summary)
            report['remaining'] += len(gaps)
            logger.info('Source %d/%d station=%s variable=%s range=%s..%s gaps=%d',
                        source_index, len(sources), source['station_code'], source['variable_code'],
                        start, end, len(gaps))
            save_report(args.report, report, started)
            if args.dry_run:
                report['completed_sources'] += 1
                continue
            cadence = overrides.get(source['source_variable_code'], interval)
            # Release read transaction before performing network IO.
            conn.commit()
            for day_index, day in enumerate(gaps, 1):
                if args.max_requests and report['requested'] >= args.max_requests:
                    logger.info('Request limit %d reached; remaining gaps will be retried on the next run',
                                args.max_requests)
                    break
                report['requested'] += 1
                report['phase'] = 'downloading'
                report['current'].update(date=str(day), gap_index=day_index, source_gaps=len(gaps))
                save_report(args.report, report, started)
                day_started = time.monotonic()
                logger.info('Downloading source=%d/%d station=%s variable=%s date=%s gap=%d/%d '
                            'request=%d inserted=%d insufficient=%d errors=%d',
                            source_index, len(sources), source['station_code'], source['variable_code'], day,
                            day_index, len(gaps), report['requested'], report['inserted'],
                            report['insufficient'], len(report['errors']))
                try:
                    records = client.fetch(source['source_station_code'], source['source_variable_code'], day)
                    value, completeness = aggregate(records, source['source_station_code'],
                        source['source_variable_code'], day, cadence, source['aggregation'], minimum)
                    value = database_value(value, source)
                    if value is None:
                        report['insufficient'] += 1
                        summary['insufficient'] += 1
                        report['phase'] = 'insufficient_data'
                        logger.info('Unfilled station=%s variable=%s date=%s records=%d completeness=%.2f%% '
                                    'required=%.2f%% reason=%s elapsed=%.1fs',
                                    source['station_code'], source['variable_code'], day, len(records),
                                    completeness, minimum, 'empty response' if not records else 'insufficient valid readings',
                                    time.monotonic() - day_started)
                        continue
                    # Repair missing/invalid rows without replacing a usable measurement.
                    with conn.transaction():
                        cursor = conn.execute(OBSERVATION_FILL,
                            (source['station_id'], source['variable_id'], 86400, utc_bounds(day)[0],
                             day, value, 'unreviewed', completeness, 'hcdp_mesonet'))
                    report['inserted'] += cursor.rowcount
                    summary['inserted'] += cursor.rowcount
                    if cursor.rowcount == 0:
                        report['unchanged'] += 1
                        summary['unchanged'] += 1
                    report['remaining'] -= 1
                    report['phase'] = 'committed' if cursor.rowcount else 'existing_value_preserved'
                    logger.info('%s station=%s variable=%s date=%s value=%s completeness=%.2f%% '
                                'elapsed=%.1fs total_inserted=%d',
                                'Committed' if cursor.rowcount else 'Existing value preserved',
                                source['station_code'], source['variable_code'], day, value,
                                completeness, time.monotonic() - day_started, report['inserted'])
                except (RuntimeError, ValueError, KeyError) as exc:
                    report['errors'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                                 date=str(day), error=str(exc)))
                    summary['failed'] += 1
                    report['phase'] = 'source_failed'
                    logger.error('Source failed station=%s variable=%s date=%s error=%s; '
                                 'moving to the next source; unprocessed gaps remain for a future run',
                                 source['station_code'], source['variable_code'], day, exc)
                    break  # Avoid repeating auth/schema failures for this source.
                finally:
                    report['processed'] += 1
                    summary['processed'] += 1
                    save_report(args.report, report, started)
                    time.sleep(0.25)
            report['completed_sources'] += 1
            logger.info('Source finished station=%s variable=%s processed=%d/%d inserted=%d '
                        'insufficient=%d unchanged=%d failed=%d', summary['station'], summary['variable'],
                        summary['processed'], len(gaps), summary['inserted'], summary['insufficient'],
                        summary['unchanged'], summary['failed'])
            save_report(args.report, report, started)
    report['status'] = 'partial_failure' if report['errors'] else ('gaps_remaining' if report['remaining'] else 'complete')
    report['phase'] = 'finished'
    report['current'] = None
    save_report(args.report, report, started)
    logger.info('Gap fill finished status=%s requested=%d inserted=%d insufficient=%d unchanged=%d '
                'errors=%d remaining=%d elapsed=%.1fs report=%s', report['status'], report['requested'],
                report['inserted'], report['insufficient'], report['unchanged'], len(report['errors']),
                report['remaining'], report['elapsed_seconds'], args.report)
    print(json.dumps(report, indent=2))
    return 1 if report['errors'] else 0


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if '--legacy-daily' in arguments:
        arguments.remove('--legacy-daily')
        return legacy_main(arguments)
    from gap_pipeline import main as pipeline_main
    return pipeline_main(arguments)


if __name__ == '__main__':
    raise SystemExit(main())
