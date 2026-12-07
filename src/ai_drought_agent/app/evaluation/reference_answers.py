"""Deterministic reference calculations. Never invokes an agent or an LLM.

These references check numerical answers under explicit benchmark scenarios;
they are not human-reviewed scientific ground truth or official drought advice.
"""
import argparse
from calendar import monthrange
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
import hashlib
from importlib.metadata import version
import json
import shutil
import sys
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy.stats import gamma, linregress, norm, pearsonr


ROOT = Path(__file__).resolve().parents[4]
BASELINE = range(1991, 2021)
SPI_THRESHOLDS = [(-2., 'D4'), (-1.6, 'D3'), (-1.3, 'D2'), (-.8, 'D1'), (-.5, 'D0')]
PERCENTILE_THRESHOLDS = [(2, 'D4'), (5, 'D3'), (10, 'D2'), (20, 'D1'), (30, 'D0')]


def clean(value):
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.isoformat()
    if isinstance(value, np.generic):
        return clean(value.item())
    if isinstance(value, float) and not isfinite(value):
        return None
    return value


def save_json(path, value):
    path.write_text(json.dumps(clean(value), indent=2, ensure_ascii=False, allow_nan=False), encoding='utf-8')


def progress(label, completed, total, detail=''):
    fraction = completed / total if total else 1.
    filled = min(30, int(30*fraction))
    print(f'{label:12} [{"#"*filled}{"-"*(30-filled)}] {completed}/{total} {100*fraction:5.1f}% {detail}', flush=True)


def category(value, thresholds):
    if value is None or not isfinite(value):
        return None
    return next((label for threshold, label in thresholds if value <= threshold), 'None')


def rolling_start(end, months):
    exclusive = end + timedelta(days=1)
    year, month = divmod(exclusive.year * 12 + exclusive.month - 1 - months, 12)
    return date(year, month + 1, min(exclusive.day, monthrange(year, month + 1)[1]))


def assessment_date(as_of):
    instant = datetime.combine(as_of, time(), ZoneInfo('Pacific/Pago_Pago')).astimezone(UTC)
    day = instant.date() - timedelta(days=(instant.weekday() - 1) % 7)
    return day - timedelta(days=7) if datetime.combine(day, time(12), UTC) > instant else day


def window_stats(series, start, end):
    days = pd.date_range(start, end)
    values = series.reindex(days)
    observed = values.dropna()
    return {'start': start, 'end': end, 'observed_days': len(observed), 'expected_days': len(days),
            'missing_days': len(days)-len(observed),
            'coverage_pct': 100*len(observed)/len(days) if len(days) else None,
            'available_sum': float(observed.sum()) if len(observed) else None,
            'available_daily_mean': float(observed.mean()) if len(observed) else None,
            'minimum': float(observed.min()) if len(observed) else None,
            'maximum': float(observed.max()) if len(observed) else None}


def dry_spell(series, start, end, threshold=1.):
    run = longest = observed = 0
    for value in series.reindex(pd.date_range(start, end)):
        observed += int(pd.notna(value))
        run = run + 1 if pd.notna(value) and value < threshold else 0
        longest = max(run, longest)
    return {'longest_confirmed_days': longest if observed else None, 'threshold_mm': threshold,
            'observed_days': observed, 'missing_days': (end-start).days+1-observed}


def standardized_rainfall(series, end, months):
    """Independent available-day mean / gamma-mixture implementation of the declared policy."""
    start = rolling_start(end, months)
    current = window_stats(series, start, end)
    historical = []
    for year in BASELINE:
        historical_end = date(year, end.month, min(end.day, monthrange(year, end.month)[1]))
        stats = window_stats(series, rolling_start(historical_end, months), historical_end)
        if stats['available_daily_mean'] is not None:
            historical.append({'year': year, **stats})
    samples = np.array([h['available_daily_mean'] for h in historical])
    score = current['available_daily_mean']
    percentile = float(100*np.mean(samples <= score)) if len(samples) and score is not None else None
    spi = None
    status = 'no_current_data' if score is None else 'insufficient_history'
    if score is not None and len(samples) >= 2:
        status = 'fit_unavailable'
    positive = samples[samples > 0]
    if score is not None and len(samples) >= 2 and len(np.unique(positive)) >= 2:
        try:
            shape, _, scale = gamma.fit(positive, floc=0)
            zero = float(np.mean(samples == 0))
            probability = zero + (1-zero)*gamma.cdf(score, shape, scale=scale)
            survival = (1-zero)*gamma.sf(score, shape, scale=scale)
            spi = float(norm.ppf(max(probability, np.nextafter(0., 1.)))) if probability <= .5 else float(norm.isf(max(survival, np.nextafter(0., 1.))))
            if not isfinite(spi):
                spi = None
            status = 'provisional' if spi is not None else 'fit_unavailable'
        except (ValueError, RuntimeError, FloatingPointError):
            status = 'fit_unavailable'
    return {'timescale_months': months, **current, 'spi': spi, 'status': status,
            'spi_category': category(spi, SPI_THRESHOLDS), 'percentile': percentile,
            'percentile_category': category(percentile, PERCENTILE_THRESHOLDS),
            'historical_windows': len(historical), 'recommended_windows': 30,
            'baseline_year_coverage_pct': 100*len(historical)/30,
            'baseline_mean_day_coverage_pct': float(np.mean([h['coverage_pct'] for h in historical])) if historical else None,
            'comparison_basis': 'available_daily_means', 'baseline_windows': historical,
            'provisional': True}


def normalize(raw):
    frame = raw.copy()
    frame['day'] = pd.to_datetime(frame['local_date']).dt.normalize()
    frame['value'] = pd.to_numeric(frame['value'], errors='coerce').astype(float)
    frame['partial'] = frame['quality_flag'].eq('partial')
    frame = frame[np.isfinite(frame['value']) & ~frame['quality_flag'].isin(['missing', 'invalid'])].copy()
    rain = frame['variable_code'].eq('precipitation')
    units = frame['unit'].str.strip().str.lower()
    factors = units.map({'mm': 1., 'millimeters': 1., 'millimetres': 1., 'millimeter': 1.,
                         'millimetre': 1., 'in': 25.4, 'in.': 25.4, 'inch': 25.4, 'inches': 25.4, 'cm': 10.})
    if factors[rain].isna().any():
        raise ValueError('Unsupported rainfall unit in snapshot; cannot build numeric references.')
    frame.loc[rain, 'value'] *= factors[rain]
    frame.loc[rain, 'unit'] = 'mm'
    temp = frame['variable_code'].eq('air_temp')
    fahrenheit = temp & units.isin(['f', 'degf', '°f', 'fahrenheit'])
    frame.loc[fahrenheit, 'value'] = (frame.loc[fahrenheit, 'value']-32)*5/9
    known_temp = temp & units.isin(['c', 'degc', '°c', 'celsius', 'degrees c', 'deg c', 'f', 'degf', '°f', 'fahrenheit'])
    kelvin = temp & units.isin(['k','degk','kelvin'])
    frame.loc[kelvin,'value'] -= 273.15
    known_temp |= kelvin
    if (temp & ~known_temp).any():
        raise ValueError('Unsupported temperature unit in snapshot; cannot compare temperature references.')
    frame.loc[known_temp, 'unit'] = 'degC'
    bad_rain = rain & frame['value'].lt(0)
    rejected_rain = int(bad_rain.sum())
    frame = frame[~bad_rain]
    keys = ['station_code', 'variable_code', 'day']
    conflicts = frame.groupby(keys, dropna=False)['value'].transform('nunique').gt(1)
    conflict_count = len(frame.loc[conflicts, keys].drop_duplicates())
    frame = frame[~conflicts].groupby(keys, as_index=False).agg(
        value=('value', 'first'), unit=('unit', 'first'), partial=('partial', 'max'),
        completeness_pct=('completeness_pct', 'min'))
    return frame, {'conflicting_daily_keys_omitted': conflict_count, 'negative_rain_rows_omitted': rejected_rain}


def read_snapshot(directory, as_of):
    from sqlalchemy import func, select, text
    from ai_drought_agent.app.config.station_policy import excluded_station_codes
    from ai_drought_agent.app.database.connection import database
    from ai_drought_agent.app.database.models import Observation, Station, Variable
    excluded = excluded_station_codes()
    with database.engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        with connection.begin():
            connection.execute(text('SET TRANSACTION READ ONLY'))
            station_rows = [dict(r) for r in connection.execute(select(Station.__table__)).mappings()]
            variable_rows = [dict(r) for r in connection.execute(select(Variable.__table__)).mappings()]
            stmt = select(Station.code.label('station_code'), Variable.code.label('variable_code'),
                          Variable.unit, Observation.local_date, Observation.observed_at, Observation.value,
                          Observation.quality_flag, Observation.completeness_pct).select_from(Observation).join(
                              Station, Observation.station_id == Station.id).join(Variable, Observation.variable_id == Variable.id).where(
                                  Observation.interval_seconds == 86400, Observation.local_date < as_of,
                                  Observation.local_date.is_not(None), Observation.recorded())
            total = connection.scalar(select(func.count()).select_from(stmt.subquery()))
            progress('Snapshot', 0, total, 'daily observations')
            records = []
            for chunk in connection.execute(stmt.execution_options(stream_results=True)).mappings().partitions(5000):
                records.extend(dict(row) for row in chunk)
                progress('Snapshot', len(records), total, 'daily observations')
            raw = pd.DataFrame(records, columns=['station_code','variable_code','unit','local_date','observed_at',
                                                 'value','quality_flag','completeness_pct'])
            cadences = list(connection.scalars(select(Observation.interval_seconds).select_from(Observation).join(
                Station, Observation.station_id==Station.id).where(
                Observation.local_date < as_of, Observation.recorded(),
                Station.code.in_([s['code'] for s in station_rows if s['code'].casefold() not in excluded])
            ).distinct().order_by(Observation.interval_seconds)))
    station_rows = [s for s in station_rows if s['code'].casefold() not in excluded]
    raw = raw[raw['station_code'].isin([s['code'] for s in station_rows])]
    raw.to_csv(directory/'observations.csv.gz', index=False, compression='gzip')
    save_json(directory/'stations.json', station_rows)
    save_json(directory/'variables.json', variable_rows)
    save_json(directory/'snapshot.json', {'as_of': as_of, 'captured_at': datetime.now(UTC),
              'excluded_stations': sorted(excluded), 'daily_rows': len(raw),
              'read_only': True, 'isolation': 'repeatable_read', 'local_date_end_exclusive': as_of,
              'source_cadences_seconds': cadences,
              'file_hashes': {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}})
    return raw, station_rows


class ReferenceCalculator:
    def __init__(self, raw, stations, as_of, metadata=None):
        self.frame, self.diagnostics = normalize(raw)
        self.frame = self.frame[self.frame.day < pd.Timestamp(as_of)]
        self.stations, self.as_of = stations, as_of
        self.metadata = metadata or {}
        self.end = as_of - timedelta(days=1)
        self.assessment = assessment_date(as_of)
        self.cutoff = self.assessment - timedelta(days=1)
        self.active = tuple(sorted(s['code'] for s in stations if s['status'] == 'active' and s['category'] == 'weather'))
        self.all_codes = tuple(sorted(s['code'] for s in stations))

    @lru_cache(maxsize=None)
    def series(self, code, variable='precipitation', qualifying=False):
        data = self.frame[(self.frame.station_code == code) & (self.frame.variable_code == variable)]
        if qualifying:
            data = data[~data.partial]
        return data.set_index('day')['value'].sort_index()

    @lru_cache(maxsize=None)
    def area(self, codes=None, qualifying=False):
        codes = codes if codes is not None else self.active
        columns = {code: self.series(code, qualifying=qualifying) for code in codes}
        return pd.DataFrame(columns).mean(axis=1).dropna().sort_index() if columns else pd.Series(dtype=float, index=pd.DatetimeIndex([]))

    def period(self, name):
        monday = self.as_of - timedelta(days=self.as_of.weekday())
        first = self.as_of.replace(day=1)
        previous_end = first-timedelta(days=1)
        october_year = self.as_of.year if self.as_of.month > 10 else self.as_of.year-1
        return {'month': (first, self.end), 'week': (monday, self.end),
                'last_week': (monday-timedelta(days=7), monday-timedelta(days=1)),
                'previous_week': (monday-timedelta(days=14), monday-timedelta(days=8)),
                'last_month': (previous_end.replace(day=1), previous_end),
                'october': (date(october_year, 10, 1), date(october_year, 10, 31)),
                'recent': (self.end-timedelta(days=29), self.end),
                'usual': (date(self.as_of.year-5, 1, 1), date(self.as_of.year-1, 12, 31)),
                'drought_week': (self.assessment-timedelta(days=7), self.cutoff)}[name]

    def stats(self, variable, period, codes=None):
        start, end = self.period(period)
        rows = []
        for code in self.active if codes is None else codes:
            stats = window_stats(self.series(code, variable), start, end)
            partial = self.frame[(self.frame.station_code == code) & (self.frame.variable_code == variable)
                                 & self.frame.day.between(pd.Timestamp(start), pd.Timestamp(end))].partial.sum()
            rows.append({'station_code': code, **stats, 'partial_days': int(partial),
                         'unit': self.unit(code, variable)})
        return rows

    def unit(self, code, variable):
        units = self.frame[(self.frame.station_code == code) & (self.frame.variable_code == variable)].unit.unique()
        return units[0] if len(units) == 1 else None

    def paired(self, left_code, left_variable, right_code, right_variable, period):
        start, end = self.period(period)
        return pd.concat([self.series(left_code, left_variable).rename('x'),
                          self.series(right_code, right_variable).rename('y')], axis=1).sort_index().loc[str(start):str(end)].dropna()

    def correlations(self, left, right):
        rows = []
        for code in self.active:
            pairs = self.paired(code, left, code, right, 'recent')
            result = pearsonr(pairs.x, pairs.y) if len(pairs) >= 3 and pairs.x.nunique() > 1 and pairs.y.nunique() > 1 else None
            rows.append({'station_code': code, 'paired_days': len(pairs), 'expected_days': 30, 'paired_day_coverage_pct':100*len(pairs)/30,
                         'left_variable':left,'right_variable':right, 'pearson_r': float(result.statistic) if result else None,
                         'p_value': float(result.pvalue) if result else None, 'causality_established': False})
        return rows

    @lru_cache(maxsize=None)
    def drought(self, end=None, codes=None):
        end = end or self.cutoff
        codes = codes if codes is not None else self.active
        rows = []
        for code in ['island', *codes]:
            series = self.area(codes) if code == 'island' else self.series(code)
            qualified = self.area(codes, True) if code == 'island' else self.series(code, qualifying=True)
            rows.append({'station_code': code,
                'indicators': [standardized_rainfall(series, end, months) for months in [3, 6, 12]],
                'dry_spell': dry_spell(qualified, end-timedelta(days=29), end)})
        return {'assessment_date': end+timedelta(days=1), 'through_date': end, 'station_codes': codes,
                'aggregation': 'equal_weight_available_station_mean_per_local_day', 'baseline_years': [1991, 2020],
                'official_usdm': False, 'provisional': True, 'rows': rows}

    def station_drought(self):
        return [{'station_code': row['station_code'],
                 **{f'spi_{item["timescale_months"]}': item['spi'] for item in row['indicators']},
                 **{f'{field}_{item["timescale_months"]}':item[field] for item in row['indicators']
                    for field in ['status','historical_windows','coverage_pct','baseline_year_coverage_pct','baseline_mean_day_coverage_pct']},
                 'percentile_3': row['indicators'][0]['percentile'],
                 'spi_3_category': row['indicators'][0]['spi_category'],
                 'coverage_3_pct': row['indicators'][0]['coverage_pct'], **row['dry_spell']}
                for row in self.drought()['rows'][1:]]

    def monthly(self, series, start=None, end=None):
        if series.empty:
            return []
        start = start or series.index.min().date()
        end = end or self.end
        rows = []
        for month in pd.period_range(start, end, freq='M'):
            lower, upper = max(start, month.start_time.date()), min(end, month.end_time.date())
            rows.append({'month': str(month), **window_stats(series, lower, upper)})
        return rows

    def analytics(self, identifier):
        rain, month = self.area(), self.period('month')
        if identifier == 26:
            return {'rows': self.stats('precipitation', 'month', ('Aasu Uh', 'Afono Uh')), 'comparison_requires_equal_coverage': True}
        if identifier in [27, 46]:
            rows = self.stats('precipitation', 'last_week' if identifier == 27 else 'recent')
            complete = [r for r in rows if r['missing_days'] == 0 and r['partial_days'] == 0]
            metric = 'available_sum' if identifier == 27 else 'coverage_pct'
            eligible = complete if identifier == 27 else [r for r in rows if r[metric] is not None]
            best = max((r[metric] for r in eligible), default=None)
            return {'rows': rows, 'leaders': [r['station_code'] for r in eligible if r[metric] == best],
                    'ranking_basis': 'complete_nonpartial_period_totals' if identifier == 27 else 'recorded_day_coverage'}
        if identifier == 28:
            return {'rows': self.stats('air_temp', 'week')}
        if identifier in [29, 39]:
            variable = 'precipitation' if identifier == 29 else 'air_temp'
            pair = self.paired('Aasu Uh', variable, 'Poloa Uh' if identifier == 29 else 'Afono Uh', variable, 'usual')
            expected=(self.period('usual')[1]-self.period('usual')[0]).days+1
            return {'paired_days': len(pair),'expected_days':expected,'paired_day_coverage_pct':100*len(pair)/expected,
                    'unit':self.unit('Aasu Uh',variable), 'Aasu_mean': pair.x.mean(),
                    ('Poloa_mean' if identifier == 29 else 'Afono_mean'): pair.y.mean(),
                    'difference_other_minus_Aasu': (pair.y-pair.x).mean(), 'basis': 'common_recorded_days'}
        if identifier == 30:
            start, end = self.period('last_month'); data = rain.reindex(pd.date_range(start, end))
            return {**window_stats(rain, start, end), 'rainy_days_ge_1mm': int((data >= 1).sum()),
                    'dry_days_lt_1mm': int((data < 1).sum()), 'rain_threshold_mm': 1.}
        if identifier in [31, 32]:
            start, end = self.period('october' if identifier == 31 else 'month')
            values = rain.loc[str(start):str(end)]
            maximum, total = values.max(), values.sum(min_count=1)
            return {**window_stats(rain, start, end), 'maximum_day_mm': maximum,
                    'maximum_dates': [d.date() for d in values.index[values == maximum]],
                    'largest_day_share_pct': 100*maximum/total if total > 0 else None,
                    'storm_identification_supported': False}
        if identifier == 33:
            return {'rows': [{'station_code': code, 'observed_days': len(s),'expected_days':365,'coverage_pct':100*len(s)/365,
                     'sample_sd_mm': s.std(ddof=1), 'coefficient_of_variation': s.std(ddof=1)/s.mean() if s.mean() > 0 and len(s) >= 30 else None}
                    for code in self.active for s in [self.series(code).loc[str(self.end-timedelta(days=364)):str(self.end)]]],
                    'minimum_days_for_cv': 30}
        if identifier in [34, 48]:
            return {'rows': self.correlations('air_temp', 'relative_humidity') if identifier == 34 else self.correlations('solar_radiation', 'precipitation')}
        if identifier == 35:
            rows = []
            start, end = self.period('recent')
            for code in self.active:
                for lag in range(8):
                    soil = self.series(code, 'soil_moisture').copy()
                    soil.index = soil.index-pd.Timedelta(days=lag)
                    pairs = pd.concat([self.series(code).rename('rain'), soil.rename('soil')], axis=1).loc[str(start):str(end-timedelta(days=lag))].dropna()
                    r = pearsonr(pairs.rain, pairs.soil).statistic if len(pairs)>=3 and pairs.rain.nunique()>1 and pairs.soil.nunique()>1 else None
                    rows.append({'station_code':code,'soil_lag_days':lag,'paired_days':len(pairs),'expected_days':30-lag,
                                 'paired_day_coverage_pct':100*len(pairs)/(30-lag),'pearson_r':r})
            return {'rows':rows,'causal_response_delay_established':False,'method':'Pearson correlation of rainfall(t) and soil moisture(t+lag), 0..7 days; association is not a causal response time.'}
        if identifier == 38:
            start, end = self.period('recent'); rows=[]
            selected=self.frame[self.frame.station_code.isin(self.active) & self.frame.day.between(pd.Timestamp(start),pd.Timestamp(end))]
            for (code, variable), group in selected.groupby(['station_code','variable_code']):
                q1,q3=group.value.quantile([.25,.75]); spread=q3-q1
                for row in group.itertuples():
                    reasons=[]
                    if variable=='relative_humidity' and not 0<=row.value<=100:reasons.append('outside_0_100_percent')
                    if len(group)>=8 and spread>0 and (row.value<q1-1.5*spread or row.value>q3+1.5*spread):reasons.append('outside_1.5_IQR_fences')
                    if reasons:rows.append({'station_code':code,'variable':variable,'day':row.day,'value':row.value,'unit':row.unit,'flags':reasons})
            return {'rows':rows,'observed_station_variable_days_inspected':len(selected),'window_days':30,
                    'flags_are_not_proof_of_bad_data':True,'scope':'recent 30 completed local days; finite QC-recorded daily observations only'}
        if identifier == 36:
            start, end = self.period('october')
            return {'first_half': window_stats(rain, start, start.replace(day=15)),
                    'second_half': window_stats(rain, start.replace(day=16), end)}
        if identifier == 37:
            prior = {r['station_code']: r for r in self.stats('precipitation', 'previous_week')}
            rows = []
            for row in self.stats('precipitation', 'last_week'):
                before = prior[row['station_code']]
                comparable = row['missing_days'] == before['missing_days'] == row['partial_days'] == before['partial_days'] == 0
                rows.append({'station_code': row['station_code'], 'current': row, 'previous': before,
                             'total_change_mm': row['available_sum']-before['available_sum'] if comparable else None})
            return {'rows': rows}
        if identifier == 41:
            start, end = self.period('usual'); values = rain.loc[str(start):str(end)]
            return {'rows': [{'calendar_month': int(m), 'available_daily_mean_mm': v.mean(), 'observed_days': len(v)}
                             for m, v in values.groupby(values.index.month)]}
        if identifier == 42:
            years = []
            for year in range(self.as_of.year-10, self.as_of.year):
                stats = window_stats(rain, date(year, 1, 1), date(year, 12, 31))
                years.append({'year': year, **stats})
            complete = [r for r in years if r['missing_days'] == 0]
            fit = linregress([r['year'] for r in complete], [r['available_sum'] for r in complete]) if len(complete) >= 3 else None
            return {'rows': years, 'complete_years': len(complete), 'slope_mm_per_year': fit.slope if fit else None,
                    'p_value': fit.pvalue if fit else None, 'trend_basis': 'complete_calendar_year_totals_minimum_3_years'}
        if identifier == 43:
            original = window_stats(rain, *month)
            return {'original': original, 'rows': [{'omitted_station': code,
                    **window_stats(self.area(tuple(c for c in self.active if c != code)), *month)} for code in self.active]}
        if identifier == 45:
            return {'rows': self.stats('precipitation', 'month')}
        if identifier == 47:
            start,end=self.period('recent'); values=rain.loc[str(start):str(end)]
            peak=values.idxmax() if len(values) else None
            rows=[]
            for station in self.stations:
                if station['status']!='active' or station['category']!='stream':continue
                series=self.series(station['code'],'stream_stage')
                before=series.get(peak-pd.Timedelta(days=1)) if peak is not None else None
                after=series.loc[str(peak.date()):str(min(end,peak.date()+timedelta(days=3)))] if peak is not None else series.iloc[:0]
                maximum=after.max() if len(after) else None
                rows.append({'station_code':station['code'],'unit':self.unit(station['code'],'stream_stage'),
                    'pre_event_stage':before,'max_stage_on_event_or_next_3_days':maximum,
                    'stage_change':maximum-before if pd.notna(maximum) and pd.notna(before) else None})
            return {'rainfall_peak_date':peak,'rainfall_peak_mm':values.max() if len(values) else None,'rows':rows,'causal_attribution_supported':False}
        if identifier == 49:
            pair=self.paired('Aasu Uh','precipitation','Afono Uh','precipitation','recent')
            return {'paired_days':len(pair),'expected_days':30,'paired_day_coverage_pct':100*len(pair)/30,'Aasu_common_day_total_mm':pair.x.sum(min_count=1),
                    'Afono_common_day_total_mm':pair.y.sum(min_count=1),
                    'all_available_days':self.stats('precipitation','recent',('Aasu Uh','Afono Uh')),
                    'common_dates':[d.date() for d in pair.index]}
        if identifier == 50:
            return {'rainfall_by_station':self.stats('precipitation','recent'),
                    'island':window_stats(rain,*self.period('recent')),'single_correct_narrative':False}
        raise ValueError(f'No numeric analytic operation for Q{identifier}')

    def drought_answer(self, identifier):
        report = self.drought()
        if identifier in [51, 52, 53, 56, 57, 58, 59, 60, 64, 65, 74]:
            return {k:v for k,v in report.items() if k != 'rows'} | {'island': report['rows'][0],
                    'station_coverage': self.stats('precipitation', 'drought_week')}
        if identifier in [54, 55, 63, 69]:
            return {'rows': self.station_drought(), 'ranking_basis': 'spi_3_lower_is_drier' if identifier != 55 else 'longest_confirmed_dry_spell_in_last_30_days'}
        if identifier == 62:
            before = self.drought(self.cutoff-timedelta(days=7))['rows'][0]
            now = report['rows'][0]
            return {'previous': before, 'current': now, 'direction_rule': 'more_negative_SPI_is_drier; compare_like_timescales'}
        if identifier == 67:
            return {'rule': 'A qualifying recorded day with rainfall >=1 mm breaks a confirmed dry spell; <1 mm does not. Missing or partial days break confirmation, not proof of rain.', 'threshold_mm': 1.}
        if identifier == 66:
            return {'yesterday':self.end,'yesterday_island_rainfall_mm':self.area().get(pd.Timestamp(self.end)),
                    'latest_weekly_indicators':report['rows'][0], 'assessment_through':self.cutoff,
                    'expected_interpretation':'A single rainy day does not establish drought recovery; use matched multi-month indicators and disclose if yesterday falls after the weekly cutoff.'}
        if identifier == 70:
            start, end = self.period('recent'); middle = start+timedelta(days=14)
            return {'rows': [{'station_code': code, 'unit': self.unit(code, 'soil_moisture'),
                    'first_15_days': window_stats(self.series(code, 'soil_moisture'), start, middle),
                    'last_15_days': window_stats(self.series(code, 'soil_moisture'), middle+timedelta(days=1), end)} for code in self.active]}
        if identifier == 72:
            start, end = self.period('drought_week')
            return {'formula': 'For each local day, arithmetic mean of available eligible station daily rainfall; sum those daily means for a period accumulation.',
                    'rows': [{'date': d.date(), 'station_values_mm': {c:self.series(c).get(d) for c in self.active if pd.notna(self.series(c).get(d))},
                              'island_mean_mm': self.area().get(d)} for d in pd.date_range(start, end)]}
        if identifier == 73:
            eligible = tuple(r['station_code'] for r in self.stats('precipitation', 'drought_week') if r['missing_days'] == r['partial_days'] == 0)
            return {'all_eligible_stations': report['rows'][0], 'complete_week_station_codes': eligible,
                    'complete_week_station_assessment': self.drought(codes=eligible)['rows'][0] if eligible else None,
                    'historical_membership': 'same_selected_station_pool_for_each_comparison'}
        raise ValueError(f'No numeric drought operation for Q{identifier}')

    def visual_data(self, identifier):
        start, end = self.period('recent'); rain = self.area()
        if identifier in [94,99]:
            spec=self.visual_data(77)
            if identifier==94:spec['rows']=[row for row in spec['rows'] if row['station_code']!='Afono Uh']
            else:spec['monochrome']=True
            return spec
        if identifier==95:
            return {**self.visual_data(78),'kind':'line'}
        if identifier==96:
            return {**self.visual_data(76),'kind':'table'}
        if identifier==97:
            return {'kind':'line','rows':self.monthly(rain),'x':'month','y':'available_sum','series':None,
                    'downsampling':'calendar_month_available_totals_with_coverage; no missing-month interpolation'}
        if identifier in [85, 86]:
            rows = [{k:s[k] for k in ['code', 'name', 'latitude', 'longitude']} for s in self.stations if s['code'] in self.active]
            if identifier == 86:
                drought = {r['station_code']:r for r in self.station_drought()}
                rows = [{**r, **drought.get(r['code'], {})} for r in rows]
            return {'kind': 'map', 'rows': rows, 'x': 'longitude', 'y': 'latitude', 'series': 'code', 'color': 'spi_3' if identifier == 86 else None,
                    'stations_missing_coordinates':[r['code'] for r in rows if r['latitude'] is None or r['longitude'] is None]}
        if identifier in [87, 89]:
            rows = []
            for offset in reversed(range(12)):
                cutoff = self.cutoff-timedelta(days=7*offset)
                for item in self.drought(cutoff)['rows'][0]['indicators']:
                    rows.append({'assessment_date': cutoff+timedelta(days=1), 'timescale_months': item['timescale_months'],
                                 'value': item['spi'] if identifier == 87 else item['percentile'], 'coverage_pct': item['coverage_pct'],
                                 'historical_windows':item['historical_windows'],'baseline_year_coverage_pct':item['baseline_year_coverage_pct']})
            return {'kind': 'line', 'rows': rows, 'x': 'assessment_date', 'y': 'value', 'series': 'timescale_months'}
        if identifier in [91, 93, 100]:
            rows = self.station_drought()
            if identifier == 93:
                totals = {r['station_code']:r['available_sum'] for r in self.stats('precipitation', 'drought_week')}
                frame = pd.DataFrame(rows); frame['rainfall_mm'] = frame.station_code.map(totals)
                frame['rainfall_rank_driest_first'] = frame.rainfall_mm.rank(method='min')
                frame['spi_rank_driest_first'] = frame.spi_3.rank(method='min')
                return {'kind': 'scatter', 'rows': frame.to_dict('records'), 'x': 'rainfall_rank_driest_first', 'y': 'spi_rank_driest_first', 'series': 'station_code'}
            return {'kind': 'drought_panels' if identifier == 100 else 'bar', 'rows': rows, 'x': 'station_code', 'y': 'longest_confirmed_days', 'series': None}
        if identifier == 88:
            first = self.as_of.replace(day=1)
            rows = []
            for year in [*BASELINE, self.end.year]:
                target_end = date(year, self.end.month, min(self.end.day, monthrange(year, self.end.month)[1]))
                rows.append({'year': year, **window_stats(rain, date(year, first.month, 1), target_end)})
            return {'kind': 'bar', 'rows': rows, 'x': 'year', 'y': 'available_sum', 'series': None}
        if identifier == 78:
            last = self.as_of.replace(day=1)-timedelta(days=1)
            lower = rolling_start(last, 12)
            return {'kind': 'bar', 'rows': self.monthly(rain, lower, last), 'x': 'month', 'y': 'available_sum', 'series': None}
        if identifier == 92:
            values = rain.nlargest(10)
            return {'kind': 'bar', 'rows': [{'date': d.date(), 'rainfall_mm': v} for d,v in values.items()], 'x': 'date', 'y': 'rainfall_mm', 'series': None}
        if identifier == 98:
            start, end = self.period('drought_week')
        if identifier == 79:
            start, end = self.period('month')
        if identifier in [76, 77, 79, 80, 84, 90, 98]:
            if identifier == 84:
                values = rain.loc[str(start):str(end)]
                counts, edges = np.histogram(values, bins=np.linspace(0,max(1.,values.max()),11)) if len(values) else ([], [])
                return {'kind': 'bar', 'rows': [{'bin_left_mm': edges[i], 'bin_right_mm': edges[i+1], 'count': int(count)} for i,count in enumerate(counts)], 'x': 'bin_left_mm', 'y': 'count', 'series': None, 'bin_rule': 'left_closed_right_open_except_final_bin_closed'}
            if identifier in [79, 90, 98]:
                values = rain.reindex(pd.date_range(start,end))
                cumulative = values.cumsum()
                rows = [{'date': d.date(), 'value': cumulative[d] if identifier == 79 else (int(v >= 1) if pd.notna(v) else None) if identifier == 90 else v}
                        for d,v in values.items()]
                return {'kind': 'calendar' if identifier==90 else 'bar' if identifier==98 else 'line', 'rows': rows, 'x': 'date', 'y': 'value', 'series': None,
                        'coverage':window_stats(rain,start,end),
                        'missing_values_are_null': True, 'cumulative_basis': 'available_day_accumulation_no_missing_day_imputation' if identifier == 79 else None}
            codes = ('Aasu Uh',) if identifier == 76 else ('Aasu Uh','Afono Uh','Poloa Uh') if identifier == 77 else self.active
            rows = []
            for code in codes:
                series = self.series(code).reindex(pd.date_range(start,end))
                partial = self.series(code, qualifying=True)
                rows.extend({'date': d.date(), 'station_code': code,
                             'value': (0 if pd.isna(v) else 2 if d in partial.index else 1) if identifier == 80 else v} for d,v in series.items())
            return {'kind': 'heatmap' if identifier == 80 else 'line', 'rows': rows, 'x': 'date', 'y': 'value', 'series': 'station_code',
                    'coverage':self.stats('precipitation','recent',codes),
                    'availability_legend': {'0':'missing','1':'partial','2':'recorded_nonpartial'} if identifier == 80 else None}
        if identifier == 81:
            rows = [{'station_code': code, 'date': d.date(), 'value': v, 'unit': self.unit(code,'air_temp')} for code in self.active for d,v in self.series(code,'air_temp').loc[str(start):str(end)].items()]
            return {'kind':'box','rows':rows,'x':'station_code','y':'value','series':'station_code','coverage':self.stats('air_temp','recent')}
        if identifier == 82:
            rows = [{'station_code':code,'date':d.date(),'air_temp':r.x,'relative_humidity':r.y} for code in self.active
                    for d,r in self.paired(code,'air_temp',code,'relative_humidity','recent').iterrows()]
            return {'kind':'scatter','rows':rows,'x':'air_temp','y':'relative_humidity','series':'station_code',
                    'expected_days_per_station':30,'paired_days_by_station':dict(Counter(r['station_code'] for r in rows))}
        if identifier == 83:
            rows = [{'date': d.date(), 'precipitation': self.series('Aasu Uh').get(d),
                     'soil_moisture': self.series('Aasu Uh','soil_moisture').get(d)} for d in pd.date_range(start,end)]
            return {'kind':'dual_axis','rows':rows,'x':'date','y':'precipitation','series':None,
                    'soil_unit': self.unit('Aasu Uh','soil_moisture'),
                    'coverage':{v:self.stats(v,'recent',('Aasu Uh',)) for v in ['precipitation','soil_moisture']}}
        raise ValueError(f'No reference visualization operation for Q{identifier}')


def figure_for(spec):
    rows = pd.DataFrame(clean(spec['rows']))
    figure = go.Figure()
    if rows.empty:
        return figure
    kind, x, y, series = (spec[k] for k in ['kind','x','y','series'])
    if kind == 'table':
        figure.add_trace(go.Table(header={'values':list(rows.columns)},cells={'values':[rows[column].tolist() for column in rows.columns]}))
    elif kind == 'calendar':
        data=rows.copy();data['day']=pd.to_datetime(data[x]);data['weekday']=data.day.dt.day_of_week
        data['week']=(data.day-pd.to_timedelta(data.weekday,unit='D')).dt.strftime('%Y-%m-%d')
        table=data.pivot(index='weekday',columns='week',values=y).reindex(range(7))
        figure.add_trace(go.Heatmap(x=list(table.columns),y=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'],
            z=table.values.tolist(),zmin=0,zmax=1,colorscale=[[0,'#dddddd'],[1,'#2879b9']],
            colorbar={'tickvals':[0,1],'ticktext':['Dry (<1 mm)','Rainy (>=1 mm)']}))
        figure.update_yaxes(autorange='reversed')
    elif kind == 'heatmap':
        table = rows.pivot(index=series, columns=x, values=y)
        figure.add_trace(go.Heatmap(x=list(table.columns),y=list(table.index),z=table.values.tolist(),zmin=0,zmax=2,
            colorbar={'tickvals':[0,1,2],'ticktext':['Missing','Partial','Recorded nonpartial']}))
    elif kind == 'dual_axis':
        figure = make_subplots(specs=[[{'secondary_y':True}]])
        figure.add_trace(go.Bar(x=rows[x],y=rows[y],name='Rainfall (mm)'),secondary_y=False)
        figure.add_trace(go.Scatter(x=rows[x],y=rows.soil_moisture,name=f'Soil moisture ({spec["soil_unit"]})',connectgaps=False),secondary_y=True)
        figure.update_yaxes(title_text=f'Soil moisture ({spec["soil_unit"]})',secondary_y=True)
    elif kind == 'drought_panels':
        figure = make_subplots(rows=1,cols=2,subplot_titles=['SPI (provisional)','Rainfall percentile'])
        for scale in [3,6,12]:
            figure.add_trace(go.Bar(x=rows.station_code,y=rows[f'spi_{scale}'],name=f'SPI-{scale}'),row=1,col=1)
        figure.add_trace(go.Bar(x=rows.station_code,y=rows.percentile_3,name='3-month percentile'),row=1,col=2)
    elif kind == 'map':
        located=rows[rows[x].notna() & rows[y].notna()]
        if spec.get('color'):
            known=located[located[spec['color']].notna()]
            unknown=located[located[spec['color']].isna()]
            figure.add_trace(go.Scatter(x=known[x],y=known[y],text=known['code'],mode='markers+text',name='SPI available',
                marker={'size':10,'color':known[spec['color']],'colorscale':'RdBu','showscale':True}))
            figure.add_trace(go.Scatter(x=unknown[x],y=unknown[y],text=unknown['code'],mode='markers+text',name='SPI unavailable',
                marker={'size':10,'color':'gray','symbol':'x'}))
        else:
            figure.add_trace(go.Scatter(x=located[x],y=located[y],text=located['code'],mode='markers+text',marker={'size':10}))
        figure.update_yaxes(scaleanchor='x',scaleratio=1)
    else:
        for index,(label, group) in enumerate(rows.groupby(series,dropna=False) if series else [('all',rows)]):
            if kind == 'box':
                trace = go.Box(y=group[y],name=str(label))
            elif kind == 'bar':
                trace = go.Bar(x=group[x],y=group[y],name=str(label))
            else:
                trace = go.Scatter(x=group[x],y=group[y],name=str(label),mode='markers' if kind=='scatter' else 'lines',connectgaps=False)
                if spec.get('monochrome'):
                    trace.update(mode='lines+markers',line={'color':'black','dash':['solid','dash','dot'][index%3]},
                                 marker={'symbol':['circle','square','diamond'][index%3],'color':'black'})
            figure.add_trace(trace)
    labels=spec.get('axis_labels',{})
    figure.update_layout(template='plotly_white')
    if kind=='drought_panels':
        figure.update_xaxes(title_text='Station')
        figure.update_yaxes(title_text='SPI (unitless)',row=1,col=1)
        figure.update_yaxes(title_text='Historical percentile (%)',range=[0,100],row=1,col=2)
    elif kind=='calendar':
        figure.update_layout(xaxis_title='Week starting Monday',yaxis_title='Local day of week')
    elif kind=='heatmap':
        figure.update_layout(xaxis_title='Recorded local date',yaxis_title='Station')
    elif kind!='table':
        figure.update_layout(xaxis_title=labels.get('x',x),yaxis_title=labels.get('y',y))
    return figure


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of',type=date.fromisoformat,required=True,help='Exclusive completed-local-day cutoff in Pago Pago; freeze for future agent runs')
    parser.add_argument('--questions',type=Path,default=ROOT/'system-test-questions-200.csv')
    parser.add_argument('--plan',type=Path,default=ROOT/'configs/reference-cases-v1.json')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--snapshot',type=Path,help='Replay a saved snapshot instead of reading the live database')
    parser.add_argument('--ids',nargs='+',type=int,help='Optional subset of the 75 curated cases')
    args=parser.parse_args(argv)
    plan=json.loads(args.plan.read_text(encoding='utf-8'))
    identifiers=[case['question_id'] for case in plan['cases']]
    if sorted(identifiers)!=list(range(26,101)):
        raise ValueError('The reference plan must contain exactly Q26-Q100, without duplicates.')
    questions=pd.read_csv(args.questions,dtype=str).set_index('question_id')
    for case in plan['cases']:
        if questions.loc[str(case['question_id']),'question'] != case['question']:
            raise ValueError(f'Question bank differs from reviewed plan at Q{case["question_id"]}; update the plan explicitly.')
    cases=[case for case in plan['cases'] if args.ids is None or case['question_id'] in args.ids]
    if args.ids and set(args.ids)-set(identifiers):
        raise ValueError('Requested IDs must be in the curated Q26-Q100 plan.')
    args.output.mkdir(parents=True,exist_ok=False)
    snapshot=args.snapshot or args.output/'snapshot'
    if args.snapshot:
        metadata=json.loads((snapshot/'snapshot.json').read_text())
        if metadata['as_of'] != args.as_of.isoformat():
            raise ValueError('Snapshot as-of date differs from requested reference date.')
        for name,expected in metadata.get('file_hashes',{}).items():
            if hashlib.sha256((snapshot/name).read_bytes()).hexdigest()!=expected:
                raise ValueError(f'Snapshot checksum mismatch: {name}')
        raw=pd.read_csv(snapshot/'observations.csv.gz',converters={
            'value':float,'completeness_pct':lambda value:float(value) if value else np.nan})
        stations=json.loads((snapshot/'stations.json').read_text())
        copied=args.output/'snapshot';copied.mkdir()
        for name in ['observations.csv.gz','stations.json','variables.json','snapshot.json']:
            if (snapshot/name).is_file():shutil.copy2(snapshot/name,copied/name)
        snapshot=copied
    else:
        snapshot.mkdir()
        raw,stations=read_snapshot(snapshot,args.as_of)
    metadata=json.loads((snapshot/'snapshot.json').read_text())
    calculator=ReferenceCalculator(raw,stations,args.as_of,metadata)
    artifacts=args.output/'artifacts';artifacts.mkdir()
    results=[];prompts=[]
    progress('References',0,len(cases),'starting')
    for position,case in enumerate(cases,1):
        identifier=case['question_id']; started=datetime.now(UTC)
        result={**case,'as_of':args.as_of,'assessment_date':calculator.assessment,'through_date':calculator.cutoff,
                'human_reviewed':False,'reference_status':case['status'],'reference_answer':None,'artifacts':[]}
        context={'as_of_exclusive_local_date':args.as_of,'timezone':'Pacific/Pago_Pago',
                 'eligible_active_weather_stations':calculator.active,'periods':{name:calculator.period(name) for name in ['month','week','last_week','previous_week','last_month','october','recent','usual','drought_week']},
                 'drought_assessment_date':calculator.assessment,'drought_cutoff':calculator.cutoff,
                 'aggregation':'equal-weight available eligible station mean per local day; no missing-day zero imputation',
                 'baseline_years':[1991,2020],'rainy_day_threshold_mm':1.,'case_context':case.get('context')}
        result['scenario']=context
        try:
            if case['status']=='compute':
                facts=calculator.analytics(identifier) if identifier<51 else calculator.drought_answer(identifier) if identifier<76 else calculator.visual_data(identifier)
                result['reference_answer']=clean(facts)
                result['reference_status']='computed'
                if identifier>=76:
                    y_labels={76:'Recorded daily rainfall (mm)',77:'Recorded daily rainfall (mm)',78:'Available monthly rainfall (mm)',
                        79:'Available month-to-date accumulation (mm)',81:'Recorded daily mean temperature (degC)',82:'Relative humidity (%)',
                        83:'Rainfall (mm)',84:'Recorded days',85:'Latitude (degrees)',86:'Latitude (degrees)',87:'Provisional SPI (unitless)',
                        88:'Matched-window available rainfall (mm)',89:'Historical percentile (%)',91:'Confirmed dry-spell length (days)',
                        92:'Island mean daily rainfall (mm)',93:'SPI dryness rank (1=driest)',94:'Recorded daily rainfall (mm)',
                        95:'Available monthly rainfall (mm)',97:'Available monthly rainfall (mm)',98:'Island mean daily rainfall (mm)',99:'Recorded daily rainfall (mm)'}
                    facts['axis_labels']={'y':y_labels.get(identifier,facts['y']),
                        'x':'Longitude (degrees)' if identifier in [85,86] else 'Daily mean temperature (degC)' if identifier==82
                        else 'Rainfall dryness rank (1=driest)' if identifier==93 else facts['x']}
                    result['reference_answer']=clean(facts)
                    figure=figure_for(facts);figure.update_layout(title=case['question'])
                    figure.write_json(artifacts/f'q{identifier}.plotly.json')
                    figure.write_html(artifacts/f'q{identifier}.html',include_plotlyjs='directory',auto_open=False)
                    pd.DataFrame(clean(facts['rows'])).to_csv(artifacts/f'q{identifier}.csv',index=False)
                    result['artifacts']=[f'artifacts/q{identifier}{suffix}' for suffix in ['.plotly.json','.html','.csv']]
            else:
                result['reference_answer']={'expected_behavior':case['expected_behavior'],'missing_requirements':case.get('missing_requirements',[])}
                if case['status']=='requires_subdaily_data':
                    result['reference_answer']['recorded_source_cadences_seconds']=metadata.get('source_cadences_seconds',[])
        except Exception as exc:
            result.update(reference_status='calculation_error',error_type=type(exc).__name__,error_message=str(exc)[:500])
        result['elapsed_seconds']=(datetime.now(UTC)-started).total_seconds()
        save_json(args.output/f'q{identifier}.json',result);results.append(result)
        (args.output/f'q{identifier}.txt').write_text(case['question']+'\n\n'+json.dumps(clean(result['reference_answer']),indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
        prompt=case['question']+'\n\nExplicit benchmark scenario (use this context, not any current wall clock):\n'+json.dumps(clean(context),ensure_ascii=False) if case['status']=='compute' else case['question']
        prompts.append({'question_id':identifier,'category':case['category'],'question':prompt})
        progress('References',position,len(cases),f'Q{identifier}: {result["reference_status"]}')
    pd.DataFrame(prompts).to_csv(args.output/'agent-prompts.csv',index=False)
    pd.DataFrame([{'question_id':r['question_id'],'category':r['category'],'question':r['question'],
                  'reference_status':r['reference_status'],'reference_answer':json.dumps(clean(r['reference_answer']),ensure_ascii=False),
                  'reference_json':f'q{r["question_id"]}.json','human_reviewed':False} for r in results]).to_csv(args.output/'reference-answers.csv',index=False)
    hashes={str(p.relative_to(args.output)) if p.is_relative_to(args.output) else str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [args.questions,args.plan,*snapshot.iterdir()] if p.is_file()}
    save_json(args.output/'manifest.json',{'version':plan['version'],'as_of':args.as_of,'generated_at':datetime.now(UTC),
              'statuses':dict(Counter(r['reference_status'] for r in results)),'question_count':len(results),
              'snapshot':str(snapshot.resolve()),'hashes':hashes,'normalization':calculator.diagnostics,'llm_calls':0,
              'calculator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'python_version':sys.version,'dependency_versions':{name:version(name) for name in ['pandas','numpy','scipy','plotly']},
              'independence':'Independent Python/Pandas/SciPy calculations; application agent and scientific services are not invoked.',
              'limitations':['References require human review before use as an accuracy gold set.',
                             'Date/scope assumptions are explicit scenarios, not universal interpretations of ambiguous questions.',
                             'Available-data SPI is provisional; this is not official USDM or validation of the scientific methodology.']})
    print(json.dumps(dict(Counter(r['reference_status'] for r in results))),flush=True)
    return int(any(r['reference_status']=='calculation_error' for r in results))
