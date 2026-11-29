"""NSTU acquisition following AS_NWS_yesterday_acquisition.R's METAR algorithm."""
from datetime import datetime, timedelta
import json
import logging
import math
import re
from threading import Lock
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from download_gap_data import LOCAL, UTC, RecordLimitReached, utc_bounds
from ingestion_common import number

ENDPOINT = 'https://aviationweather.gov/api/data/metar'
logger = logging.getLogger(__name__)
VARIABLES = {'precipitation': 'pcp24hr', 'air_temp': 'temp', 'relative_humidity': 'rh_derived'}


def sensor_values(report):
    # The AWC schema gives temp a default of zero. Require the actual METAR
    # temperature group before accepting a numeric field as a measurement.
    group = next((m for token in (report.get('rawOb') or '').split()
        if (m := re.fullmatch(r'(M?\d{2})/(M?\d{2})?', token))), None)
    if group is None:
        return None, None
    def verified(field, encoded):
        value = number(report.get(field))
        if encoded is None or value is None:
            return None
        raw = -int(encoded[1:]) if encoded.startswith('M') else int(encoded)
        return value if abs(value - raw) <= 1 else None
    return verified('temp', group[1]), verified('dewp', group[2])


def relative_humidity(temperature, dewpoint):
    """August-Roche-Magnus approximation; explicitly derived, not measured RH."""
    t, td = number(temperature), number(dewpoint)
    if t is None or td is None or not (0 <= t < 60 and 0 <= td < 50) or td > t:
        return None
    return 100 * math.exp(17.625 * td / (243.04 + td) - 17.625 * t / (243.04 + t))


def daily_sensor(records, day):
    """Mean of hourly means; extra METARs never inflate hourly completeness."""
    begin, end = utc_bounds(day)
    unique = {}
    for row in records:
        if row.get('station_id') != 'NSTU' or row.get('var_id') not in {'temp', 'rh_derived'}:
            raise ValueError('Unexpected Airport sensor identity')
        stamp = datetime.fromisoformat(row['timestamp'])
        value = number(row.get('value'))
        if begin <= stamp < end and value is not None:
            if stamp in unique and unique[stamp] != value:
                raise ValueError('Conflicting Airport sensor report')
            unique[stamp] = value
    hours = {}
    for stamp, value in unique.items():
        hours.setdefault(stamp.replace(minute=0, second=0, microsecond=0), []).append(value)
    return (math.fsum(math.fsum(v) / len(v) for v in hours.values()) / len(hours),
            100 * len(hours) / 24) if hours else (None, 0.)


def oldest_available_day(now=None):
    # Only request entire Samoa days inside the documented 30-day window.
    return ((now or datetime.now(UTC)) - timedelta(days=30)).astimezone(LOCAL).date() + timedelta(days=1)


def daily_rainfall(records, day):
    values = {}
    begin, end = utc_bounds(day)
    for row in records:
        if row.get('station_id') != 'NSTU' or row.get('var_id') != 'pcp24hr':
            raise ValueError('Unexpected NOAA station or variable')
        stamp = datetime.fromisoformat(row['timestamp'])
        if not begin <= stamp < end:
            continue
        value = number(row.get('value'))
        if value is None or value < 0:
            continue
        values[stamp] = max(values.get(stamp,value),value)
    # As in the supplied R script: max 24-hour report, not a sum of overlapping
    # summaries; missing is never inferred to be zero. Script's 0/1 becomes 0/100%.
    return (round(max(values.values()) * 25.4, 2), 100.) if values else (None, 0.)


def register_source(conn):
    conn.execute("""UPDATE stations SET external_id='NSTU',source_network='noaa_awc'
        WHERE code='Airport5101' AND status='active'""")
    conn.execute("""INSERT INTO sources (station_id,variable_id,source,source_station_code,
        source_variable_code,api_endpoint,is_active)
        SELECT s.id,v.id,'noaa_awc','NSTU','pcp24hr',%s,true FROM stations s CROSS JOIN variables v
        WHERE s.code='Airport5101' AND s.status='active' AND v.code='precipitation'
        ON CONFLICT (station_id,variable_id,source) DO UPDATE SET
        source_station_code=EXCLUDED.source_station_code,source_variable_code=EXCLUDED.source_variable_code,
        api_endpoint=EXCLUDED.api_endpoint,is_active=true""", (ENDPOINT,))
    for code, remote in VARIABLES.items():
        if code == 'precipitation':
            continue
        conn.execute('''INSERT INTO sources (station_id,variable_id,source,source_station_code,
            source_variable_code,api_endpoint,is_active)
            SELECT s.id,v.id,'noaa_awc','NSTU',%s,%s,true FROM stations s CROSS JOIN variables v
            WHERE s.code='Airport5101' AND s.status='active' AND v.code=%s
            ON CONFLICT (station_id,variable_id,source) DO UPDATE SET
            source_station_code=EXCLUDED.source_station_code,source_variable_code=EXCLUDED.source_variable_code,
            api_endpoint=EXCLUDED.api_endpoint,is_active=true''', (remote, ENDPOINT, code))


class AWCClient:
    def __init__(self, timeout=45, retries=3, budget=None):
        self.timeout, self.retries, self.budget = timeout, retries, budget
        self.lock, self.next_request = Lock(), 0.

    def fetch_range(self, station, variable, first, last):
        if station != 'NSTU' or variable not in VARIABLES.values():
            raise ValueError('Unsupported NSTU METAR variable')
        begin, _ = utc_bounds(first)
        _, end = utc_bounds(last)
        query = dict(ids=station, format='json', hours=int((end-begin).total_seconds()/3600),
                     date=(end-timedelta(seconds=1)).strftime('%Y-%m-%dT%H:%M:%SZ'))
        request = Request(ENDPOINT+'?'+urlencode(query), headers={
            'User-Agent': 'AmericanSamoaEnvironmentalAgent/1.0', 'Accept': 'application/json'})
        for attempt in range(self.retries+1):
            with self.lock:
                pause = self.next_request-time.monotonic()
                if pause > 0:
                    time.sleep(pause)
                self.next_request = time.monotonic()+1.  # Under NOAA's 100 requests/minute bound.
            if self.budget:
                self.budget.reserve()
            logger.info('NOAA NSTU range=%s..%s attempt=%d', first, last, attempt+1)
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = [] if response.status == 204 else json.load(response)
                if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
                    raise ValueError('Unexpected NOAA METAR response')
                if len(payload) >= 400:
                    raise RecordLimitReached('NOAA response cap reached')
                result = []
                for row in payload:
                    if row.get('icaoId') != station:
                        raise ValueError('NOAA returned the wrong station')
                    stamp = datetime.fromtimestamp(float(row['obsTime']), UTC)
                    if begin <= stamp < end:
                        temperature, dewpoint = sensor_values(row)
                        value = relative_humidity(temperature, dewpoint) if variable == 'rh_derived' else temperature if variable == 'temp' else row.get(variable)
                        result.append(dict(timestamp=stamp.isoformat(), station_id=station,
                            var_id=variable, value=value, temperature_c=row.get('temp'), dewpoint_c=row.get('dewp'), raw_metar=row.get('rawOb'),
                            report_time=row.get('reportTime')))
                return result
            except HTTPError as exc:
                if exc.code not in {429,500,502,503,504} or attempt == self.retries:
                    raise RuntimeError(f'NOAA HTTP {exc.code}') from None
                retry_after = exc.headers.get('Retry-After','')
                delay = float(retry_after) if retry_after.isdigit() else min(2**attempt,30)
            except (URLError, TimeoutError, OSError):
                if attempt == self.retries:
                    raise RuntimeError('NOAA request failed after retries') from None
                delay = min(2**attempt,30)
            time.sleep(delay)


class ProviderClient:
    def __init__(self, hcdp, awc, gml=None):
        self.hcdp, self.awc, self.gml = hcdp, awc, gml
        self.token, self.budget = hcdp.token, hcdp.budget
        self.mapping = {}

    def configure(self, sources):
        self.mapping = {(str(s['source_station_code']),s['source_variable_code']):s.get('source','mesonet') for s in sources}

    def fetch_range(self, station, variable, first, last):
        provider = self.mapping.get((str(station),variable))
        client = self.awc if provider == 'noaa_awc' else self.gml if provider == 'noaa_gml' else self.hcdp
        return client.fetch_range(station,variable,first,last)
