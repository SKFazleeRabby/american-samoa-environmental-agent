"""Shared interpretation and arithmetic for calendar-year availability charts."""
from datetime import date, datetime, timedelta
from math import isclose, isfinite
import re
from typing import Literal
from zoneinfo import ZoneInfo

AvailabilityMetric = Literal['records', 'available_percent', 'missing_percent']
YEARLY_PATTERN = r'by year|per year|each year|every year|yearly|annual(?:ly)?|year[- ](?:by|on|over)[- ]year'


def local_today():
    return datetime.now(ZoneInfo('Pacific/Pago_Pago')).date()


def availability_metric(question) -> AvailabilityMetric:
    text = question.casefold()
    percentage = bool(re.search(r'percent(?:age)?s?|%|completeness|missingness', text))
    if percentage:
        return 'missing_percent' if re.search(r'\bmissing\b|missingness|gaps?', text) else 'available_percent'
    return 'records'


def chart_requested(question):
    return bool(re.search(r'\b(?:draw|plot|chart|graph|visualiz\w*|figure|heat\s*map)\b', question, re.I))


def chart_kind(question):
    text = question.casefold()
    if re.search(r'\b(?:pie|donut|histogram|box\s*plot|scatter\s*plot|stacked)\b', text):
        raise ValueError('Yearly availability supports heatmaps, line charts and grouped bar charts. Choose one of these.')
    return 'heatmap' if re.search(r'heat\s*map', text) else 'line' if re.search(r'\bline\b', text) else 'bar'


def station_category(question):
    text = question.casefold()
    weather = bool(re.search(r'\bweather\b|\bmeteorological\b', text))
    stream = bool(re.search(r'\bstream\b', text))
    return 'weather' if weather and not stream else 'stream' if stream and not weather else None


def year_bounds(question):
    """Resolve whole calendar years; percentage is a metric, never a date error."""
    text = question.casefold()
    if re.search(r'\bmonths?\b|\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b', text):
        raise ValueError('Yearly availability uses whole calendar years. Use a year/range, or request a daily measurement chart for a month.')
    years = [int(value) for value in re.findall(r'\b\d{4}\b', text)]
    current = local_today().year
    relative = re.search(r'\b(last|past|previous)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:(complete|completed|full)\s+)?years\b', text)
    if relative:
        if years:
            raise ValueError('Choose either a relative year window or explicit calendar years, not both.')
        words = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
        count = int(relative[2]) if relative[2].isdigit() else words[relative[2]]
        high = current - 1 if relative[3] or relative[1] == 'previous' else current
        if not 1 <= count <= 100 or high - count + 1 < 1900:
            raise ValueError('Choose between 1 and 100 calendar years.')
        return high - count + 1, high
    if re.search(r'\b(?:this|current) year\b|\b(?:last|previous) year\b', text):
        if years:
            raise ValueError('Choose a relative year or an explicit year, not both.')
        year = current if re.search(r'\b(?:this|current) year\b', text) else current - 1
        return year, year
    since = re.search(r'\b(since|after)\s+(\d{4})\b', text)
    if since:
        if len(years) != 1:
            raise ValueError('Use since YEAR, or one explicit continuous year range.')
        low = int(since[2]) + (since[1] == 'after')
        if not 1900 <= low <= current:
            raise ValueError('The requested start year must be in recorded calendar history.')
        return low, current
    if re.search(r'\b(?:last|past|this|next|previous|current)\s+(?:(?:\d+|[a-z]+)\s+)?years?\b|\b(?:since|before|after|until)\b', text):
        raise ValueError('Use a year, an inclusive year range, since YEAR, or last N years.')
    if not years:
        return None
    if len(years) > 2 or any(not 1900 <= year <= 2099 for year in years) or (len(years) == 2 and years[0] > years[1]):
        raise ValueError('Specify one year or an ordered continuous year range.')
    return years[0], years[-1]


def completed_days(year, today=None):
    today = today or local_today()
    start = date(year, 1, 1)
    end = min(date(year, 12, 31), today - timedelta(days=1))
    return max(0, (end - start).days + 1)


def add_day_coverage(rows):
    today = local_today()
    result = []
    for row in rows:
        observed = row.get('observed_days', 0 if row['record_count'] == 0 else None)
        expected = completed_days(row['year'], today)
        if type(observed) is not int or not 0 <= observed <= expected or observed > row['record_count']:
            raise ValueError('Coverage requires distinct recorded local-day evidence, not raw record counts.')
        available = 100.0 * observed / expected if expected else None
        result.append({**row, 'observed_days': observed, 'expected_days': expected,
                       'available_percent': available,
                       'missing_percent': 100.0 - available if available is not None else None})
    return result


def metric_value(row, metric):
    if metric == 'records':
        return row['record_count']
    if metric not in {'available_percent', 'missing_percent'}:
        raise ValueError('Unknown availability metric.')
    observed, expected = row.get('observed_days'), row.get('expected_days')
    if (type(observed) is not int or type(expected) is not int or not 0 <= observed <= expected <= 366
            or observed > row['record_count']):
        raise ValueError('Percentage charts require distinct observed-day and calendar-day counts.')
    value = row.get(metric)
    if expected == 0:
        if value is not None:
            raise ValueError('Future/unelapsed years must have no availability percentage.')
        return None
    calculated = 100.0 * observed / expected
    if metric == 'missing_percent':
        calculated = 100.0 - calculated
    if type(value) not in (int, float) or not isfinite(value) or not isclose(value, calculated, abs_tol=1e-8):
        raise ValueError('Availability percentage disagrees with its day-count evidence.')
    return value


def empty_value(metric, year):
    if metric == 'records':
        return 0
    if completed_days(year) == 0:
        return None
    return 100.0 if metric == 'missing_percent' else 0.0


def metric_label(metric):
    return {'records': 'Recorded rows', 'available_percent': 'Recorded days (%)',
            'missing_percent': 'Missing recorded days (%)'}[metric]


def metric_notice(metric):
    if metric == 'records':
        return ('Values are recorded observation rows, including partial readings, not rainfall amounts or coverage percentages. '
                'Zero means no recorded rows; variables and sampling intervals remain separate.')
    return ('Percentages use distinct local dates with any finite recorded observation divided by calendar days, '
            'not rainfall amounts, raw-row percentages, or within-day sampling completeness. Duplicate readings count once per day. '
            'Past years use 365/366 days; the current year stops at the last completed American Samoa local day, '
            'and future/unelapsed years are gaps. Partial readings count as available. '
            'Cadences remain separate. Calendar windows are not inferred station operating periods. '
            + ('Values show missing days (100 minus available-day percentage).' if metric == 'missing_percent' else
               'Values show available days; zero means no recorded days in the calendar window.'))
