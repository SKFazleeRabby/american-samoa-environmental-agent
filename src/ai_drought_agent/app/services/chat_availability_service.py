"""Query-backed availability tables; never copy network bounds onto stations."""
import re
from typing import Literal

from langgraph.config import get_stream_writer
from langsmith import traceable
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from ai_drought_agent.app.services.chat_observation_service import VARIABLE_ALIASES, STATION_ALIASES, _mentions
from ai_drought_agent.app.services.station_analysis_service import StationAnalysisService
from ai_drought_agent.app.services.availability_metrics import (
    AvailabilityMetric, YEARLY_PATTERN, availability_metric, chart_kind as availability_chart_kind,
    year_bounds as availability_year_bounds, station_category, metric_notice, metric_value, chart_requested,
)


AVAILABILITY_CHART_ROW_LIMIT = 20000


def availability_detail(question):
    text = question.casefold()
    metadata = re.search(
        r'\b(availability|coverage|record counts?|cadence|missingness|completeness)\b|'
        r'\bmissing\b.{0,40}\bdata\b|date (range|bounds)|earliest|latest recorded|how far back|sampling frequency|hourly data or', text)
    available_chart = re.search(r'\bavailable\b', text) and (re.search(YEARLY_PATTERN, text) or chart_requested(question))
    if not metadata and not available_chart:
        return None
    if (re.search(YEARLY_PATTERN, text)
            or chart_requested(question) and (availability_metric(question) != 'records' or re.search(r'heat\s*map', text))
            or availability_metric(question) != 'records' and re.search(r'\b\d{4}\b', text)):
        return 'yearly'
    if re.search(r'cadence|sampling frequency|hourly data or', text):
        return 'cadence'
    if re.search(r'\bstations\b|per.station|each station|every station', text):
        return 'summary'
    if re.search(r'date (range|bounds)|earliest|latest recorded|how far back', text):
        return 'bounds'
    return 'summary'


def named_station_codes(question, catalog):
    text = question.casefold()
    named = []
    for station in catalog:
        aliases = [station.code, station.name, re.sub(r'\s+(uh|wrcc)$', '', station.name, flags=re.I)]
        aliases += [a for a, code in STATION_ALIASES.items() if code.casefold() == station.code.casefold()]
        if _mentions(text, aliases):
            named.append(station.code)
    return named


def resolve_availability_scope(question, catalog, variables, detail, previous=None):
    """Pure catalog selection shared by direct-DB tables and MCP-based charts."""
    text = question.casefold()
    named = named_station_codes(question, catalog)
    variable_codes = [v.code for v in variables if _mentions(text, [v.code, v.name, *VARIABLE_ALIASES.get(v.code, ())])]
    location_words = re.findall(r'\b(?:at|for|in|of)\s+([a-z][\w-]*)', text)
    allowed = {'all', 'active', 'inactive', 'every', 'each', 'the', 'this', 'those', 'these', 'same',
               'their', 'its', 'rainfall', 'precipitation', 'temperature', 'data', 'available',
               'recorded', 'stations', 'american', 'samoa', 'a', 'an', 'table', 'tabular',
               'percentage', 'percentages', 'percent', 'weather', 'meteorological', 'stream',
               'last', 'past', 'previous', 'current', 'complete', 'completed', 'full',
               'years', 'days', 'records', 'observations', 'missing', 'annual', 'yearly'}
    for variable in variables:
        if variable.code in variable_codes:
            allowed.update(re.findall(r'\w+', variable.name.casefold()))
            for alias in VARIABLE_ALIASES.get(variable.code, ()):
                allowed.update(re.findall(r'\w+', alias.casefold()))
    if not named and any(word not in allowed for word in location_words):
        raise ValueError('The station or variable could not be resolved. Use a catalog name.')
    if not variable_codes and any(_mentions(text, aliases) for aliases in VARIABLE_ALIASES.values()):
        raise ValueError('The requested variable is not in the catalog.')
    if len(variable_codes) > 1:
        raise ValueError('Choose one variable for this availability view.')
    all_requested = bool(re.search(r'all.*stations|each station|every station|per.station', text))
    if previous and not all_requested and re.search(r'\b(its|their|those|these|same)\b', text):
        named = named or previous['station_codes']
        variable_codes = variable_codes or previous['variable_codes']
    category = station_category(question)
    catalog = [s for s in catalog if category is None or getattr(s, 'category', None) == category]
    status = 'inactive' if re.search(r'\binactive\b|retired', text) else 'active' if 'active' in text else None
    if re.search(r'active and inactive|active or inactive|including inactive|regardless of status', text):
        status = None
    if named and not all_requested:
        codes = [s.code for s in catalog if s.code in named and (status is None or s.status == status)]
    else:
        status = status or ('active' if detail == 'summary' else None)
        codes = [s.code for s in catalog if (status is None or s.status == status)]
    return codes, variable_codes[0] if variable_codes else None


class AvailabilityResult(BaseModel):
    status: Literal['ok', 'empty', 'invalid_selection', 'query_failed', 'validation_failed']
    detail: Literal['summary', 'bounds', 'cadence', 'yearly'] = 'summary'
    station_codes: list[str] = Field(default_factory=list)
    variable_code: str | None = None
    metric: AvailabilityMetric = 'records'
    rows: list[dict] = Field(default_factory=list)
    stations_without_records: list[str] = Field(default_factory=list)
    notice: str = ''

    @model_validator(mode='after')
    def consistent_evidence(self):
        if self.status == 'ok' and not self.rows:
            raise ValueError('An ok availability result requires evidence rows.')
        if self.status != 'ok' and self.rows:
            raise ValueError('Only an ok result may expose availability rows.')
        return self


class ChatAvailabilityService:
    def __init__(self, stations, variables, observations):
        self.stations, self.variables = stations, variables
        self.analysis = StationAnalysisService(observations)

    def run(self, question, detail, previous=None, *, for_chart=False):
        text = question.casefold()
        result = AvailabilityResult(status='invalid_selection', detail=detail, metric=availability_metric(question))
        if detail != 'yearly' and re.search(r'\b\d{4}\b|\b(percent|percentage|since|until|between)\b|\b(?:last|past)\s+(?:\d+|week|month|year)|%', text):
            result.notice = 'This availability path reports recorded-history bounds and counts. A period-specific coverage calculation needs an explicit reporting window.'
            return result
        try:
            year_bounds = availability_year_bounds(question) if detail == 'yearly' else None
            if for_chart:
                availability_chart_kind(question)
        except ValueError as exc:
            result.notice = str(exc)
            return result
        try:
            catalog = self.stations.get_all(category='all', status='all')
            variables = self.variables.get_all()
            try:
                codes, variable_code = resolve_availability_scope(question, catalog, variables, detail, previous)
            except ValueError as exc:
                result.notice = str(exc)
                return result
            result.station_codes = codes
            result.variable_code = variable_code
            if not codes:
                result.status = 'empty'
                result.notice = 'No catalog stations match that selection.'
                return result
            rows, offset = [], 0
            chart = for_chart and detail == 'yearly'
            while True:
                options = {'include_days': True} if result.metric != 'records' else {}
                page = (self._fetch_chart(codes, result.variable_code, **options) if chart else
                        self._fetch(codes, result.variable_code, detail, offset, **options))
                rows.extend(page['rows'])
                result.stations_without_records = page['stations_without_records']
                selected_count = sum(1 for row in rows if not year_bounds or year_bounds[0] <= row['year'] <= year_bounds[1])
                row_limit = AVAILABILITY_CHART_ROW_LIMIT if chart else 1000
                if selected_count > row_limit or (not chart and selected_count == row_limit and page['next_offset'] is not None):
                    result.notice = (f'This availability {"chart" if chart else "table"} exceeds {row_limit:,} rows. '
                                     'Choose fewer stations, variables, or years; no partial result was returned.')
                    return result
                if page['next_offset'] is None:
                    break
                next_offset = page['next_offset']
                if type(next_offset) is not int or next_offset <= offset:
                    raise ValueError('Availability pagination did not advance')
                offset = next_offset
            for row in rows:
                if detail == 'yearly':
                    if (row.get('station_code') not in codes or row.get('variable_code') not in {v.code for v in variables} or
                        (result.variable_code and row.get('variable_code') != result.variable_code) or
                        type(row.get('year')) is not int or type(row.get('record_count')) is not int or row['record_count'] < 0):
                        raise ValueError('Yearly station evidence is missing')
                    if result.metric != 'records':
                        metric_value(row, result.metric)
                    if row['record_count'] == 0:
                        continue
                first, last = row.get('first_date'), row.get('last_date')
                if first is None or last is None or first > last:
                    raise ValueError('Invalid date bounds')
                if detail == 'summary' and (row.get('station_code') not in codes or
                    row.get('variable_code') not in {v.code for v in variables} or
                    (result.variable_code and row.get('variable_code') != result.variable_code) or
                    not isinstance(row.get('record_count'), int) or row['record_count'] < 1):
                    raise ValueError('Station-specific evidence is missing')
                if detail == 'cadence' and (not isinstance(row.get('interval_seconds'), int) or
                    not isinstance(row.get('record_count'), int) or row['record_count'] < 1):
                    raise ValueError('Cadence-specific evidence is missing')
            if detail == 'bounds' and len(rows) > 1:
                raise ValueError('Expected one combined bounds row')
            if year_bounds:
                rows = [row for row in rows if year_bounds[0] <= row['year'] <= year_bounds[1]]
            if detail == 'yearly':
                result.stations_without_records = sorted(set(codes) - {row['station_code'] for row in rows if row['record_count'] > 0})
            result.rows = rows
            result.status = 'ok' if rows else 'empty'
            return result
        except SQLAlchemyError:
            result.status = 'query_failed'
            result.notice = 'The availability query failed; coverage was not determined.'
            return result
        except (ValueError, KeyError, TypeError):
            result.status = 'validation_failed'
            result.notice = 'The availability result did not contain the required scope-specific evidence.'
            return result

    @traceable(name='get_data_availability', run_type='tool',
               process_inputs=lambda inputs: {k: v for k, v in inputs.items() if k != 'self'})
    def _fetch_chart(self, station_codes, variable_code, *, include_days=False):
        try:
            writer = get_stream_writer()
        except RuntimeError:
            writer = None
        if writer:
            writer({'activity': 'tool', 'tool': 'get_data_availability'})
        return self.analysis.availability_snapshot(station_codes, variable_code, 'yearly',
                                                   **({'include_days': True} if include_days else {}))

    @traceable(name='get_data_availability', run_type='tool',
               process_inputs=lambda inputs: {k: v for k, v in inputs.items() if k != 'self'})
    def _fetch(self, station_codes, variable_code, detail, offset, *, include_days=False):
        try:
            writer = get_stream_writer()
        except RuntimeError:
            writer = None
        if writer:
            writer({'activity': 'tool', 'tool': 'get_data_availability'})
        return self.analysis.availability(station_codes, variable_code, detail, offset, 100,
                                          **({'include_days': True} if include_days else {}))

    @staticmethod
    def render(result):
        if result.status not in {'ok', 'empty'}:
            return f'Could not determine availability ({result.status}). {result.notice}'
        if not result.rows:
            return 'No matching recorded observations were found for the selected stations and variable. ' + result.notice
        if result.detail == 'bounds':
            row = result.rows[0]
            return (f"Recorded date bounds across {', '.join(result.station_codes)}: {row['first_date']} through {row['last_date']}. "
                    'These are combined bounds, not dates attributed to every station. They do not establish continuous coverage.')
        keys = (['station_code', 'variable_code', 'year', 'interval_seconds', 'record_count'] if result.detail == 'yearly' else
                ['station_code', 'variable_code', 'interval_seconds', 'first_date', 'last_date', 'record_count']
                if result.detail == 'summary' else ['interval_seconds', 'first_date', 'last_date', 'record_count'])
        if result.detail == 'yearly' and result.metric != 'records':
            keys += ['observed_days', 'expected_days', result.metric]
        headings = {'observed_days': 'Recorded days', 'expected_days': 'Calendar days',
                    'available_percent': 'Available days (%)', 'missing_percent': 'Missing days (%)', 'station_code': 'Station', 'variable_code': 'Variable', 'interval_seconds': 'Cadence (s)',
                    'first_date': 'First recorded date', 'last_date': 'Last recorded date', 'record_count': 'Recorded rows', 'year': 'Year'}
        lines = ['Recorded availability for the selected stations:', '', '| ' + ' | '.join(headings[k] for k in keys) + ' |',
                 '|' + '|'.join('---' for _ in keys) + '|']
        for row in result.rows:
            lines.append('| ' + ' | '.join(str(row.get(k, '—')).replace('|', '\\|').replace('\n', ' ') for k in keys) + ' |')
        if result.stations_without_records:
            lines += ['', 'Selected stations with no matching records: ' + ', '.join(result.stations_without_records) + '.']
        lines += ['', 'Bounds describe recorded finite observations, including partial readings. They do not prove continuous coverage. '
                  'Counts are records by cadence, not unique days or coverage percentages. Missing measurements are not zero.']
        if result.metric != 'records':
            lines[-1] = metric_notice(result.metric)
        return '\n'.join(lines)
