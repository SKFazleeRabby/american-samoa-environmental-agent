"""Local numeric/policy checks: no network, database, or model calls."""
from datetime import date
from math import isfinite

import pytest

from ai_drought_agent.app.services.drought_service import DroughtService
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.config.station_policy import analysis_allowed, analysis_codes, require_analysis_station


def test_available_area_mean_does_not_require_every_station():
    a, b = date(2025, 1, 1), date(2025, 1, 2)
    data = {'A': {a: 10, b: 4}, 'B': {a: 20}, 'NoData': {}}
    assert DroughtService(available_data=True).average_daily_rainfall(data) == {a: 15, b: 4}
    assert DroughtService().average_daily_rainfall(data) == {}


def test_partial_historical_windows_compare_means_and_report_coverage():
    values = {date(2025,1,1):10, date(2025,1,3):20,
        date(1991,1,1):10,date(1991,1,2):20,date(1992,1,1):30}
    report = DroughtService(available_data=True).historical_comparison(values,date(2025,1,1),date(2025,1,3))
    assert report['observed_rainfall_mm'] == 30
    assert report['analysis_mean_mm_per_day'] == 15
    assert report['historical_mean_mm_per_day'] == 22.5
    assert report['historical_windows'] == 2
    assert report['percentile'] == 50
    assert report['percent_of_normal'] == pytest.approx(100*15/22.5)
    assert report['day_coverage_pct'] == pytest.approx(200/3)
    assert report['baseline_year_coverage_pct'] == pytest.approx(200/30)
    assert report['provisional'] is True


def test_available_spi_uses_two_distinct_baseline_samples_without_faking_missing_days():
    values = {date(2025,1,1):10,date(2025,1,3):20,
        date(1991,1,1):10,date(1992,1,1):30}
    report = DroughtService(available_data=True).spi_report(values,date(2025,1,1))
    assert report['minimum_historical_windows'] == 2
    assert report['recommended_historical_windows'] == 30
    for row in report['results']:
        assert isfinite(row['spi']) and row['status']=='provisional'
        assert row['observed_days'] == 2 and row['missing_days'] > 0
        assert row['rainfall_mm'] == 30 and row['analysis_mean_mm_per_day'] == 15
    unavailable = DroughtService(available_data=True).spi_report({date(2025,1,1):0},date(2025,1,1))
    assert all(row['spi'] is None and row['status']=='insufficient_history' for row in unavailable['results'])


def test_exclusions_are_configurable_case_insensitive_and_do_not_require_deactivation(monkeypatch):
    monkeypatch.setattr(settings,'analysis_excluded_stations',' Gml Smo, Airport5101 ')
    assert analysis_codes(['Aasu Uh','GML SMO','Airport5101']) == ['Aasu Uh']
    assert analysis_allowed('gml smo') is False
    with pytest.raises(ValueError,match='Data Explorer'):
        require_analysis_station('Gml Smo')
    monkeypatch.setattr(settings,'analysis_excluded_stations','')
    assert analysis_allowed('Gml Smo')
