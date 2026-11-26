"""Find missing daily weather observations and fill them from HCDP Mesonet.

Dates are inclusive American Samoa days (UTC-11). Existing daily observations
are preserved. No-data days remain gaps and are retried on subsequent runs.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time as day_time, timedelta, timezone
import json
import logging
import math
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ingestion_common import ROOT, OBSERVATION_FILL, configure, connect, number, setting

LOCAL = timezone(timedelta(hours=-11))
UTC = timezone.utc
ENDPOINT = 'https://api.hcdp.ikewai.org/mesonet/db/measurements'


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
        if row.get('var_id', variable_code) != variable_code:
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


class HCDPClient:
    def __init__(self, token, timeout=45, retries=3):
        self.token, self.timeout, self.retries = token, timeout, retries

    def fetch(self, station_id, variable_code, day):
        begin, end = utc_bounds(day)
        params = dict(station_ids=station_id, var_ids=variable_code,
                      start_date=begin.isoformat(), end_date=(end - timedelta(seconds=1)).isoformat(),
                      location='american_samoa', row_mode='json', limit=10000)
        request = Request(ENDPOINT + '?' + urlencode(params),
                          headers={'Authorization': 'Bearer ' + self.token,
                                   'Accept': 'application/json', 'User-Agent': 'ASDroughtIngestion/1.0'})
        for attempt in range(self.retries + 1):
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = json.load(response)
                if isinstance(payload, dict):
                    payload = payload.get('data', payload.get('measurements'))
                if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
                    raise ValueError('HCDP returned an unexpected JSON schema')
                if len(payload) >= 10000:
                    raise ValueError('HCDP record limit reached; refusing potentially truncated data')
                return payload
            except HTTPError as exc:
                if exc.code not in {429, 500, 502, 503, 504} or attempt == self.retries:
                    raise RuntimeError(f'HCDP HTTP {exc.code}') from None
                retry_after = exc.headers.get('Retry-After', '')
                wait = min(float(retry_after), 60) if retry_after.isdigit() else min(2 ** attempt, 30)
            except (URLError, TimeoutError, OSError):
                if attempt == self.retries:
                    raise RuntimeError('HCDP connection failed after retries') from None
                wait = min(2 ** attempt, 30)
            time.sleep(wait)
        raise RuntimeError('No response from HCDP')


def source_rows(conn, stations, variables):
    rows = conn.execute('''SELECT s.code AS station_code, s.name, src.station_id, src.variable_id,
        src.source_station_code, src.source_variable_code, v.code AS variable_code, v.aggregation
        FROM sources src JOIN stations s ON s.id=src.station_id
        JOIN variables v ON v.id=src.variable_id
        WHERE s.status='active' AND s.category='weather' AND src.is_active
        AND src.source='mesonet' AND src.source_station_code IS NOT NULL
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--start', type=date.fromisoformat,
                        help='Default: earliest daily observation for each station/variable')
    parser.add_argument('--end', type=date.fromisoformat, help='Default: yesterday in American Samoa')
    parser.add_argument('--stations', nargs='+', help='Canonical CSV station codes, e.g. "Aasu Uh"')
    parser.add_argument('--variables', nargs='+', help='Variable codes, e.g. precipitation air_temp')
    parser.add_argument('--dry-run', action='store_true', help='Report gaps without API requests or writes')
    parser.add_argument('--max-requests', type=int, default=0, help='0 = unlimited; bounded runs are resumable')
    parser.add_argument('--report', type=Path, default=ROOT / 'outputs/ingestion/gap-report.json')
    args = parser.parse_args(argv)
    configure(args.env_file)
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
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
    report = dict(generated_utc=datetime.now(UTC).isoformat(), timezone='Pacific/Pago_Pago',
                  dry_run=args.dry_run, requested=0, inserted=0, insufficient=0, remaining=0,
                  sources=[], skipped=[], errors=[])
    with connect() as conn:
        sources = source_rows(conn, args.stations, args.variables)
        mapped_stations = {s['station_code'] for s in sources}
        if args.stations and set(args.stations) - mapped_stations:
            parser.error('Requested station has no active HCDP mapping: ' + ', '.join(set(args.stations) - mapped_stations))
        if args.variables and set(args.variables) - {s['variable_code'] for s in sources}:
            parser.error('Requested variable has no active HCDP mapping')
        for row in conn.execute("SELECT code FROM stations WHERE status='active' AND category='weather'"):
            if row['code'] not in mapped_stations and not args.stations:
                report['skipped'].append(dict(station=row['code'], reason='No selected active HCDP Mesonet mapping'))
        for source in sources:
            start = args.start
            if start is None:
                start = conn.execute('''SELECT min(local_date) AS first FROM observations
                    WHERE station_id=%s AND variable_id=%s AND interval_seconds=86400''',
                    (source['station_id'], source['variable_id'])).fetchone()['first']
            if start is None:
                report['skipped'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                              reason='No daily history; supply --start to seed this variable'))
                continue
            gaps = missing_days(conn, source, start, end)
            report['sources'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                           start=str(start), end=str(end), missing_days=len(gaps)))
            report['remaining'] += len(gaps)
            if args.dry_run:
                continue
            cadence = overrides.get(source['source_variable_code'], interval)
            # Release read transaction before performing network IO.
            conn.commit()
            for day in gaps:
                if args.max_requests and report['requested'] >= args.max_requests:
                    break
                report['requested'] += 1
                try:
                    records = client.fetch(source['source_station_code'], source['source_variable_code'], day)
                    value, completeness = aggregate(records, source['source_station_code'],
                        source['source_variable_code'], day, cadence, source['aggregation'], minimum)
                    if value is None:
                        report['insufficient'] += 1
                        continue
                    # Repair missing/invalid rows without replacing a usable measurement.
                    with conn.transaction():
                        cursor = conn.execute(OBSERVATION_FILL,
                            (source['station_id'], source['variable_id'], 86400, utc_bounds(day)[0],
                             day, value, 'unreviewed', completeness, 'hcdp_mesonet'))
                    report['inserted'] += cursor.rowcount
                    report['remaining'] -= 1
                except (RuntimeError, ValueError, KeyError) as exc:
                    report['errors'].append(dict(station=source['station_code'], variable=source['variable_code'],
                                                 date=str(day), error=str(exc)))
                    logging.error('%s/%s %s: %s', source['station_code'], source['variable_code'], day, exc)
                    break  # Avoid repeating auth/schema failures for this source.
                finally:
                    time.sleep(0.25)
    report['status'] = 'partial_failure' if report['errors'] else ('gaps_remaining' if report['remaining'] else 'complete')
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
