"""Atomically import station/variable metadata and daily CSV observations. Reruns preserve existing observations."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ingestion_common import ROOT, OBSERVATION_FILL, configure, connect, number, station_code

LOCAL = timezone(timedelta(hours=-11))
HCDP_ENDPOINT = 'https://api.hcdp.ikewai.org/mesonet/db/measurements'
AWC_ENDPOINT = 'https://aviationweather.gov/api/data/metar'
GML_ENDPOINT = 'https://gml.noaa.gov/aftp/data/meteorology/in-situ/smo/'


def csv_rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        yield from csv.DictReader(handle)


def import_data(directory: Path, historical: Path | None = None):
    station_rows = list(csv_rows(directory / 'stations.csv'))
    variable_rows = list(csv_rows(directory / 'variables.csv'))
    with connect() as conn:
        with conn.cursor() as cursor:
            for row in station_rows:
                cursor.execute('''INSERT INTO stations
                    (code,name,external_id,operator,latitude,longitude,elevation_m,timezone,category,status,source_network)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (code) DO UPDATE SET name=EXCLUDED.name,external_id=EXCLUDED.external_id,
                    operator=EXCLUDED.operator,latitude=EXCLUDED.latitude,longitude=EXCLUDED.longitude,
                    elevation_m=EXCLUDED.elevation_m,timezone=EXCLUDED.timezone,
                    category=EXCLUDED.category,status=EXCLUDED.status,source_network=EXCLUDED.source_network''',
                    (station_code(row['Station']), row['Station'].strip(), row['Station ID'].strip() or None,
                     row['Observer'].strip() or None, number(row['Latitude']), number(row['Longitude']),
                     number(row.get('Elevation', row.get('Elevetaion'))), 'Pacific/Pago_Pago',
                     row['Category'].strip(), row['Status'].strip(), row['API source'].strip() or None))
            for row in variable_rows:
                cursor.execute('''INSERT INTO variables (code,name,unit,synoptic_code,aggregation,mesonet_code,category,network)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (code) DO UPDATE SET
                    name=EXCLUDED.name,unit=EXCLUDED.unit,synoptic_code=EXCLUDED.synoptic_code,
                    aggregation=EXCLUDED.aggregation,mesonet_code=EXCLUDED.mesonet_code,
                    category=EXCLUDED.category,network=EXCLUDED.network''',
                    (row['Code'], row['Variable Name'], row['Unit'], row['Synoptic Code'] or None,
                     'sum' if row['Code'] == 'precipitation' else 'mean', row['Mesonet Code'] or None,
                     row['Type'], row['Network'] or None))
            stations = {r['name']: r['id'] for r in cursor.execute('SELECT id,name FROM stations')}
            variables = {r['code']: r['id'] for r in cursor.execute('SELECT id,code FROM variables')}
            station_categories = {row['Station'].strip(): row['Category'].strip() for row in station_rows}
            variable_categories = {row['Code']: row['Type'].strip() for row in variable_rows}
            for station in station_rows:
                source = station['API source'].strip()
                for variable in variable_rows:
                    if station['Category'] != variable['Type'] or not source:
                        continue
                    special = {'noaa_awc': {'precipitation': 'pcp24hr', 'air_temp': 'temp', 'relative_humidity': 'rh_derived'},
                               'noaa_gml': {'precipitation': 'precipitation', 'air_temp': 'temperature_2m', 'relative_humidity': 'relative_humidity'}}
                    remote_var = special[source].get(variable['Code'], '') if source in special else variable.get({'mesonet': 'Mesonet Code', 'synoptic': 'Synoptic Code'}.get(source, ''), '')
                    remote_station = station['Station ID'].strip()
                    cursor.execute('''INSERT INTO sources
                        (station_id,variable_id,source,source_station_code,source_variable_code,api_endpoint,is_active)
                        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (station_id,variable_id,source)
                        DO UPDATE SET source_station_code=EXCLUDED.source_station_code,
                        source_variable_code=EXCLUDED.source_variable_code,api_endpoint=EXCLUDED.api_endpoint,
                        is_active=EXCLUDED.is_active''',
                        (stations[station['Station'].strip()], variables[variable['Code']], source,
                         remote_station or None, remote_var or None,
                         HCDP_ENDPOINT if source == 'mesonet' else AWC_ENDPOINT if source == 'noaa_awc' else GML_ENDPOINT if source == 'noaa_gml' else None,
                         station['Status'] == 'active' and bool(remote_station and remote_var)))
            counts = dict(input_rows=0, observations=0, missing_values=0)
            batch = []
            for row in csv_rows(historical or directory / 'historical_data_combined.csv'):
                counts['input_rows'] += 1
                if row['station'] not in station_categories:
                    raise ValueError(f"Unknown station: {row['station']}")
                stamp = datetime.fromisoformat(row['timestamp'])
                if stamp.tzinfo is None:
                    raise ValueError('Historical timestamps must contain a timezone offset')
                for code, category in variable_categories.items():
                    if code not in row or category != station_categories[row['station']]:
                        continue
                    variable_id = variables[code]
                    value = number(row.get(code))
                    if value is None:
                        counts['missing_values'] += 1
                    completeness = number(row.get(code + '_completeness_pct'))
                    if completeness is not None and not 0 <= completeness <= 100:
                        raise ValueError(f'Invalid completeness at row {counts["input_rows"]}')
                    batch.append((stations[row['station']], variable_id, 86400, stamp,
                                  stamp.astimezone(LOCAL).date(), value,
                                  'missing' if value is None else 'unreviewed', completeness, 'historical_csv'))
                    counts['observations'] += int(value is not None)
                if len(batch) >= 5000:
                    cursor.executemany(OBSERVATION_FILL, batch)
                    batch.clear()
            if batch:
                cursor.executemany(OBSERVATION_FILL, batch)
    print(f'Import committed: {counts}. Existing observation keys preserved (counts include conflicts).')
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--source-dir', type=Path, default=ROOT / 'database/sources')
    parser.add_argument('--historical', type=Path, help='Alternate wide daily CSV')
    args = parser.parse_args()
    configure(args.env_file)
    import_data(args.source_dir, args.historical)


if __name__ == '__main__':
    main()
