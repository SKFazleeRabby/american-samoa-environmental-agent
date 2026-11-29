from datetime import UTC, date, datetime, timedelta

import pytest

from ai_drought_agent.app.services.reporting_calendar import latest_assessment, rolling_start
from ai_drought_agent.app.services.dashboard_service import DashboardWindow
from ai_drought_agent.app.services.drought_service import DroughtService


def test_tuesday_cutoff_and_completed_samoa_week():
    assert latest_assessment(datetime(2026, 11, 24, 11, 59, tzinfo=UTC)) == date(2026, 11, 17)
    assert latest_assessment(datetime(2026, 11, 24, 12, tzinfo=UTC)) == date(2026, 11, 24)
    window = DashboardWindow.for_assessment(date(2026, 11, 24))
    assert (window.start, window.end) == (date(2026, 11, 17), date(2026, 11, 23))
    with pytest.raises(ValueError, match='Tuesday'):
        DashboardWindow.for_assessment(date(2026, 11, 23))


def test_rolling_month_boundaries():
    assert rolling_start(date(2026, 11, 23), 3) == date(2026, 8, 24)
    assert rolling_start(date(2026, 11, 23), 12) == date(2025, 11, 24)
    assert rolling_start(date(2024, 3, 30), 1) == date(2024, 2, 29)
    assert rolling_start(date(2025, 12, 31), 3) == date(2025, 10, 1)


def test_spi_and_percentile_share_windows_and_ignore_after_cutoff():
    service = DroughtService(available_data=True)
    end = date(2024, 2, 29)
    data = {}
    for year in range(1990, 2025):
        day = date(year, 1, 1)
        while day.year == year:
            data[day] = 1 + (year % 17) + day.month / 12
            day += timedelta(days=1)
    original = service.spi_report(data, end.replace(day=1), through_date=end)
    for result in original['results']:
        comparison = service.historical_comparison(data, result['start_date'], end,
            lookback_months=result['timescale_months'])
        assert result['empirical_percentile'] == comparison['percentile']
        assert result['historical_windows'] == comparison['historical_windows']
        assert result['end_date'] == end
    data[end + timedelta(days=1)] = 1e9
    assert service.spi_report(data, end.replace(day=1), through_date=end) == original
