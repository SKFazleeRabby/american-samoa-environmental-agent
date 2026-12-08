from datetime import date

import pytest

from ai_drought_agent.app.services.explorer_dates import named_month_period, calendar_year_period


@pytest.mark.parametrize('text,start,end',[
    ('monthly average rainfall in afono in 2026','2026-01-01','2026-12-06'),
    ('rainfall this year','2026-01-01','2026-12-06'),
    ('rainfall year to date','2026-01-01','2026-12-06'),
    ('rainfall ytd','2026-01-01','2026-12-06'),
    ('monthly totals last year','2025-01-01','2025-12-31'),
    ('rainfall during 2024','2024-01-01','2024-12-31'),
    ('rainfall next year','2027-01-01','2027-12-31'),
])
def test_calendar_years_are_bounded_only_when_current(text,start,end):
    assert calendar_year_period(text,date(2026,12,7),date(2026,12,6)) == (date.fromisoformat(start),date.fromisoformat(end))


@pytest.mark.parametrize('text',['january 2026','since june 2026','first quarter 2026',
    '2025 to 2026','from 2026-01-01 to 2026-12-31','last 30 days in 2026'])
def test_year_parser_does_not_overwrite_more_specific_dates(text):
    assert calendar_year_period(text,date(2026,12,7),date(2026,12,6)) is None


@pytest.mark.parametrize("text,start,end", [
    ("rainfall in december 2025", "2025-12-01", "2025-12-31"),
    ("from march 2026 to oct 2026", "2026-03-01", "2026-10-31"),
    ("in oct. 2026", "2026-10-01", "2026-10-31"),
    ("march through oct 2026", "2026-03-01", "2026-10-31"),
    ("dec 2025 to feb 2026", "2025-12-01", "2026-02-28"),
    ("february 2024", "2024-02-01", "2024-02-29"),
    ("november 2026", "2026-11-01", "2026-11-29"),
])
def test_calendar_month_periods(text, start, end):
    assert named_month_period(text, date(2026, 11, 30), date(2026, 11, 29)) == (
        date.fromisoformat(start), date.fromisoformat(end))


@pytest.mark.parametrize("text", [
    "in october", "since march 2026", "until october 2026", "october 15, 2026",
    "15 october 2026", "compare october 2025 with october 2026",
    "the first fortnight of october 2026", "the last ten days of october 2026",
    "the second half of october 2026", "early october 2026",
    "from the 13th of october 2026 to the 26th of october 2026",
])
def test_other_date_grammar_is_not_silently_changed_to_whole_month(text):
    assert named_month_period(text, date(2026, 11, 30), date(2026, 11, 29)) is None


@pytest.mark.parametrize('text,start,end', [
    ('january last year', '2025-01-01', '2025-01-31'),
    ('january of the previous year', '2025-01-01', '2025-01-31'),
    ('last year from march to november', '2025-03-01', '2025-11-30'),
    ('march through november this year', '2026-03-01', '2026-11-30'),
    ('february two years ago', '2024-02-01', '2024-02-29'),
    ('january 3 years ago', '2023-01-01', '2023-01-31'),
    ('january next year', '2027-01-01', '2027-01-31'),
])
def test_relative_calendar_years_override_previous_year(text, start, end):
    assert named_month_period(text, date(2026, 12, 6), date(2026, 12, 5), reference_year=2020) == (
        date.fromisoformat(start), date.fromisoformat(end))


def test_previous_selection_year_is_used_only_without_explicit_or_relative_year():
    args = (date(2026, 12, 6), date(2026, 12, 5))
    assert named_month_period('february', *args, reference_year=2020) == (date(2020, 2, 1), date(2020, 2, 29))
    assert named_month_period('january 2024', *args, reference_year=2020) == (date(2024, 1, 1), date(2024, 1, 31))
    assert named_month_period('january 2024 last year', *args, reference_year=2020) is None
