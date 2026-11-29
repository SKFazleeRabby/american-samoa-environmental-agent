"""Fetch inclusive Samoa daily weather for a date range, or yesterday by default."""
import argparse
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sys

from download_gap_data import LOCAL, aggregate, utc_bounds
from ingestion_common import ROOT, OBSERVATION_GAP_FILL, configure, connect
from noaa_gml import GMLClient, VARIABLES as GML_VARIABLES, register_source as register_gml
from noaa_awc import AWCClient, VARIABLES as AWC_VARIABLES, daily_rainfall, daily_sensor, oldest_available_day, register_source as register_awc


def fetch_daily(station, start, end, *, variables=None, cache_dir=None, offline=False, refresh=False):
    """Return daily values, percentages, quality, provenance, and source limitations."""
    if start > end or end >= datetime.now(LOCAL).date() or start < date(1900, 1, 1):
        raise ValueError('Select inclusive completed Samoa dates, on or after 1900-01-01')
    if station not in {'Gml Smo', 'Airport5101'}:
        raise ValueError('Unsupported station')
    mapping = GML_VARIABLES if station == 'Gml Smo' else AWC_VARIABLES
    variables = list(mapping) if variables is None else list(dict.fromkeys(variables))
    result = dict(station=station, start_date=str(start), end_date=str(end), timezone='Pacific/Pago_Pago',
        records=[], unavailable_variables=[v for v in variables if v not in mapping], unavailable_ranges=[], source_files=[],
        notes=['Completeness is valid distinct hours / 24 ×100 for means and GML rainfall; partial rainfall is not extrapolated.',
               'Airport METAR relative humidity is derived from temperature/dew point; soil moisture is not available from METAR.'])
    if station == 'Gml Smo':
        client = GMLClient(cache_dir or ROOT / 'outputs/ingestion/noaa-gml', ttl=0 if refresh else 86400, offline=offline)
    else:
        if offline:
            raise ValueError('Offline annual files are supported only for Gml Smo')
        client = AWCClient()
    first = start
    if station == 'Airport5101' and start < oldest_available_day():
        result['unavailable_ranges'].append(dict(start=str(start), end=str(min(end, oldest_available_day()-timedelta(days=1))),
            reason='NOAA AWC 30-day retention; historical archive required'))
        first = oldest_available_day()
    for code in variables:
        if code not in mapping:
            continue
        remote = mapping[code]
        # METAR requests are capped; GML reuses one parsed annual file per UTC year.
        step = 2 if station == 'Airport5101' else 366
        current = first
        while current <= end:
            last = min(end, current + timedelta(days=step-1))
            raw = client.fetch_range('SMO' if station == 'Gml Smo' else 'NSTU', remote, current, last)
            groups = {}
            for row in raw:
                day = datetime.fromisoformat(row['timestamp']).astimezone(LOCAL).date()
                groups.setdefault(day, []).append(row)
            day = current
            while day <= last:
                rows = groups.get(day, [])
                if station == 'Gml Smo':
                    value, pct = aggregate(rows, 'SMO', remote, day, 3600, 'sum' if code == 'precipitation' else 'mean', 0)
                    source = 'noaa_gml_hourly'
                else:
                    value, pct = daily_rainfall(rows, day) if code == 'precipitation' else daily_sensor(rows, day)
                    source = 'noaa_awc_metar_24h_max' if code == 'precipitation' else 'noaa_awc_rh_derived' if code == 'relative_humidity' else 'noaa_awc_hourly_mean'
                result['records'].append(dict(station_code=station, local_date=str(day), variable_code=code,
                    value=value, unit='mm' if code == 'precipitation' else '°C' if code == 'air_temp' else '%',
                    completeness_pct=pct, quality_flag='missing' if value is None else 'partial' if pct < 95 else 'unreviewed',
                    ingestion_source=source))
                day += timedelta(days=1)
            current = last + timedelta(days=1)
    if station == 'Gml Smo':
        result['source_files'] = list(client.files.values())
        latest = [f['latest_utc'] for f in result['source_files'] if f.get('latest_utc')]
        if latest:
            result['latest_published_utc'] = max(latest)
            result['notes'].append('Latest published hour is ' + result['latest_published_utc'] + '; later missing days reflect provider publication lag, not zero rainfall.')
    result['records'].sort(key=lambda r: (r['local_date'], r['variable_code']))
    return result


def insert_daily(report):
    """Batch repairs/upgrades; never replace complete stored measurements."""
    written = 0
    with connect() as conn:
        register_gml(conn) if report['station'] == 'Gml Smo' else register_awc(conn)
        station = conn.execute('SELECT id FROM stations WHERE code=%s', (report['station'],)).fetchone()
        if station is None:
            raise ValueError('Station must exist before insertion')
        variables = {r['code']: r for r in conn.execute('SELECT id,code,unit FROM variables')}
        batch = []
        for row in report['records']:
            variable = variables[row['variable_code']]
            if variable['unit'] != row['unit']:
                raise ValueError('Database target unit differs from NOAA output unit')
            day = date.fromisoformat(row['local_date'])
            batch.append((station['id'], variable['id'], 86400, utc_bounds(day)[0], day,
                row['value'], row['quality_flag'], row['completeness_pct'], row['ingestion_source']))
        with conn.cursor() as cursor:
            for offset in range(0, len(batch), 250):
                cursor.executemany(OBSERVATION_GAP_FILL, batch[offset:offset+250])
                written += cursor.rowcount
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--station', choices=['Gml Smo', 'Airport5101'], default='Gml Smo')
    parser.add_argument('--start', type=date.fromisoformat)
    parser.add_argument('--end', type=date.fromisoformat)
    parser.add_argument('--yesterday', action='store_true')
    parser.add_argument('--variables', nargs='+', choices=['precipitation','air_temp','relative_humidity','soil_moisture'])
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--insert', action='store_true', help='Also fill missing/invalid database records and improve partial coverage')
    parser.add_argument('--output', type=Path, help='Write JSON instead of stdout')
    parser.add_argument('--env-file', type=Path)
    args = parser.parse_args(argv)
    if bool(args.start) != bool(args.end) or args.yesterday and args.start:
        parser.error('Supply both --start and --end, or use --yesterday (the default)')
    configure(args.env_file)
    yesterday = datetime.now(LOCAL).date() - timedelta(days=1)
    try:
        report = fetch_daily(args.station, args.start or yesterday, args.end or yesterday,
            variables=args.variables, cache_dir=args.cache_dir, offline=args.offline, refresh=args.refresh)
        if args.insert:
            report['database_written'] = insert_daily(report)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f'{exc}\n')
    text = json.dumps(report, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
        print(f"Saved {len(report['records'])} daily outcomes; {report.get('database_written',0)} database writes to {args.output}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
