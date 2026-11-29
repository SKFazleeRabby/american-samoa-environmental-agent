"""NOAA GML SMO hourly meteorology; field definitions follow the provider README."""
from datetime import datetime, timedelta
import math
from pathlib import Path
from threading import Lock
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from download_gap_data import UTC, utc_bounds

BASE = 'https://gml.noaa.gov/aftp/data/meteorology/in-situ/smo/'
README = 'https://gml.noaa.gov/aftp/data/meteorology/in-situ/README'
FIELDS = {'temperature_2m': (9, -999.9), 'relative_humidity': (12, -99), 'precipitation': (13, -99)}
VARIABLES = {'air_temp': 'temperature_2m', 'relative_humidity': 'relative_humidity', 'precipitation': 'precipitation'}


def parse_hourly(text, year):
    """Validate identities/dates and deduplicate hours before any aggregation."""
    records = {}
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        fields = line.split()
        if len(fields) != 14 or fields[0] != 'SMO':
            raise ValueError(f'Unexpected GML record at line {line_number}')
        stamp = datetime(*map(int, fields[1:5]), tzinfo=UTC)
        if stamp.year != year:
            raise ValueError(f'Unexpected GML year at line {line_number}')
        values = {}
        for code, (index, sentinel) in FIELDS.items():
            value = float(fields[index])
            valid = math.isfinite(value) and value != sentinel
            if code == 'relative_humidity':
                valid = valid and 0 <= value <= 100
            if code == 'precipitation':
                valid = valid and value >= 0
            values[code] = value if valid else None
        if stamp in records and records[stamp] != values:
            raise ValueError(f'Conflicting GML hour at line {line_number}')
        records[stamp] = values
    return records


class GMLClient:
    def __init__(self, cache_dir, timeout=60, retries=3, budget=None, ttl=86400, offline=False):
        self.root, self.timeout, self.retries = Path(cache_dir), timeout, retries
        self.budget, self.ttl, self.offline = budget, ttl, offline
        self.lock, self.years, self.files = Lock(), {}, {}

    def annual(self, year):
        # One request per UTC year, shared by all variables and download threads.
        with self.lock:
            if year in self.years:
                return self.years[year]
            name = f'met_smo_insitu_1_obop_hour_{year}.txt'
            path, url = self.root / name, BASE + name
            fresh = path.exists() and 0 <= time.time() - path.stat().st_mtime < self.ttl
            if self.offline or fresh:
                text = path.read_text(encoding='utf-8')
            else:
                for attempt in range(self.retries + 1):
                    if self.budget:
                        self.budget.reserve()
                    try:
                        with urlopen(Request(url, headers={'User-Agent': 'AmericanSamoaEnvironmentalAgent/1.0'}), timeout=self.timeout) as response:
                            text = response.read().decode('utf-8')
                        break
                    except HTTPError as exc:
                        if exc.code == 404:
                            self.files[year] = dict(url=url, available=False, reason='Annual file not published')
                            self.years[year] = {}
                            return {}
                        if exc.code not in {429, 500, 502, 503, 504} or attempt == self.retries:
                            raise RuntimeError(f'GML HTTP {exc.code} for {year}') from None
                    except (URLError, TimeoutError, OSError):
                        if attempt == self.retries:
                            raise RuntimeError(f'GML download failed for {year}') from None
                    time.sleep(min(2 ** attempt, 30))
            parsed = parse_hourly(text, year)
            if not (self.offline or fresh):
                self.root.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix('.tmp')
                temporary.write_text(text, encoding='utf-8')
                temporary.replace(path)
            self.years[year] = parsed
            self.files[year] = dict(url=url, available=True, hours=len(parsed),
                latest_utc=max(parsed).isoformat() if parsed else None)
            return parsed

    def fetch_range(self, station, variable, first, last):
        if station != 'SMO' or variable not in FIELDS:
            raise ValueError('Unsupported GML station/variable')
        begin, _ = utc_bounds(first)
        _, end = utc_bounds(last)
        rows = []
        for year in range(begin.year, (end - timedelta(seconds=1)).year + 1):
            for stamp, values in self.annual(year).items():
                if begin <= stamp < end:
                    rows.append(dict(station_id='SMO', var_id=variable,
                        timestamp=stamp.isoformat(), value=values[variable]))
        return rows


def register_source(conn):
    conn.execute("UPDATE stations SET external_id='SMO',source_network='noaa_gml' WHERE code='Gml Smo' AND status='active'")
    for code, remote in VARIABLES.items():
        conn.execute('''INSERT INTO sources (station_id,variable_id,source,source_station_code,
            source_variable_code,api_endpoint,is_active)
            SELECT s.id,v.id,'noaa_gml','SMO',%s,%s,true FROM stations s CROSS JOIN variables v
            WHERE s.code='Gml Smo' AND s.status='active' AND v.code=%s
            ON CONFLICT (station_id,variable_id,source) DO UPDATE SET
            source_station_code=EXCLUDED.source_station_code,source_variable_code=EXCLUDED.source_variable_code,
            api_endpoint=EXCLUDED.api_endpoint,is_active=true''', (remote, BASE, code))
