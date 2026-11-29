"""Stable, chart-ready dashboard contracts. Missing observations remain null."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    name: str
    latitude: FiniteFloat | None
    longitude: FiniteFloat | None
    elevation_m: FiniteFloat | None
    timezone: str
    category: str
    status: str
    operator: str | None
    analysis_excluded: bool = False


class VariableOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    name: str
    unit: str
    description: str | None
    aggregation: str | None


class ReportMetadata(BaseModel):
    drought_week_start: date | None = None
    drought_week_end: date | None = None
    assessment_date: date | None = None
    assessment_cutoff_utc: datetime | None = None
    daily_data_cutoff_utc: datetime | None = None
    cutoff_lag_hours: int | None = None
    start_date: date
    end_date: date
    days: int
    timezone: str = "Pacific/Pago_Pago"
    date_basis: str = "inclusive recorded local dates; completed days only"
    station_codes: list[str]
    scope: Literal["active_station_network", "selected_stations"]
    aggregation: str = "daily mean of available eligible stations; provisional SPI and historical comparisons use available-day means with coverage"
    generated_at: datetime
    baseline_start_year: int = 1991
    baseline_end_year: int = 2020
    official_usdm_designation: bool = False
    notices: list[str] = Field(default_factory=list)


class Coverage(BaseModel):
    expected_station_days: int = 0
    observed_station_days: int = 0
    record_coverage_pct: FiniteFloat = 0
    sampling_completeness_pct: FiniteFloat | None = None
    unknown_completeness_days: int = 0
    partial_days: int = 0
    status: Literal['ok', 'partial', 'unavailable'] = 'unavailable'


class Metric(Coverage):
    code: str
    label: str
    value: FiniteFloat | str | None
    unit: str | None = None
    source_variable_code: str | None = None
    status: Literal["ok", "partial", "unavailable"]
    observed_days: int | None = None
    expected_days: int | None = None
    contributing_stations: int = 0
    expected_stations: int | None = None
    note: str = ""


class OverviewOut(BaseModel):
    metadata: ReportMetadata
    metrics: list[Metric]


class RainfallPoint(Coverage):
    date: date
    rainfall_mm: FiniteFloat | None
    cumulative_rainfall_mm: FiniteFloat | None
    previous_period_mm: FiniteFloat | None
    historical_mean_mm: FiniteFloat | None
    historical_samples: int
    reporting_stations: int


class RainfallOut(Coverage):
    metadata: ReportMetadata
    unit: str = "mm"
    observed_days: int
    missing_days: int
    total_rainfall_mm: FiniteFloat | None
    points: list[RainfallPoint]


class SPIResult(Coverage):
    empirical_percentile: FiniteFloat | None = None
    percentile_usdm_category: str | None = None
    timescale_months: Literal[3, 6, 12]
    start_date: date
    end_date: date
    rainfall_mm: FiniteFloat | None
    missing_days: int
    historical_windows: int
    status: str
    spi: FiniteFloat | None
    spi_usdm_category: str | None
    spi_usdm_description: str | None
    observed_days: int = 0
    expected_days: int = 0
    day_coverage_pct: FiniteFloat = 0
    analysis_mean_mm_per_day: FiniteFloat | None = None
    baseline_year_coverage_pct: FiniteFloat = 0
    baseline_mean_day_coverage_pct: FiniteFloat = 0
    baseline_mean_station_coverage_pct: FiniteFloat = 0
    provisional: bool = False
    comparison_basis: str = 'complete_window_totals'


class SPIReport(BaseModel):
    baseline_start_year: int
    baseline_end_year: int
    minimum_historical_windows: int
    recommended_historical_windows: int = 30
    method: str = 'complete_window_totals'
    note: str = ''
    distribution: str
    results: list[SPIResult]


class DrySpell(BaseModel):
    start_date: date
    end_date: date
    threshold_mm: FiniteFloat
    observed_days: int
    missing_days: int
    longest_confirmed_run_days: int | None
    spell_start_date: date | None
    spell_end_date: date | None


class HistoricalComparison(Coverage):
    status: str = 'unavailable'
    start_date: date
    end_date: date
    baseline_start_year: int
    baseline_end_year: int
    window_matching: str
    historical_windows: int
    missing_days: int
    observed_rainfall_mm: FiniteFloat | None
    historical_mean_mm: FiniteFloat | None
    percent_of_normal: FiniteFloat | None
    percentile: FiniteFloat | None
    observed_days: int = 0
    expected_days: int = 0
    day_coverage_pct: FiniteFloat = 0
    analysis_mean_mm_per_day: FiniteFloat | None = None
    historical_mean_mm_per_day: FiniteFloat | None = None
    comparison_basis: str = 'complete_window_totals'
    provisional: bool = False
    baseline_year_coverage_pct: FiniteFloat = 0
    baseline_mean_day_coverage_pct: FiniteFloat = 0
    baseline_mean_station_coverage_pct: FiniteFloat = 0
    note: str = ''


class DroughtAssessment(BaseModel):
    spi: SPIReport
    dry_spell: DrySpell
    historical_comparison: HistoricalComparison


class StationAssessment(DroughtAssessment):
    station_code: str


class StationComparisonRow(BaseModel):
    station_code: str
    rainfall_mm: FiniteFloat | None
    percent_of_normal: FiniteFloat | None
    rainfall_percentile: FiniteFloat | None
    historical_windows: int
    longest_confirmed_dry_spell_days: int | None
    missing_days: int
    spi_3: FiniteFloat | None
    spi_6: FiniteFloat | None
    spi_12: FiniteFloat | None
    spi_3_status: str
    spi_6_status: str
    spi_12_status: str


class Extreme(BaseModel):
    value: FiniteFloat
    station_codes: list[str]


class StationComparison(BaseModel):
    rows: list[StationComparisonRow]
    station_extremes: dict[str, Extreme]


class DroughtOut(BaseModel):
    metadata: ReportMetadata
    ending_month: str
    area: DroughtAssessment
    stations: list[StationAssessment]
    comparison: StationComparison


class HistoricalWindow(Coverage):
    year: int
    start_date: date
    end_date: date
    rainfall_mm: FiniteFloat | None
    missing_days: int
    analysis_mean_mm_per_day: FiniteFloat | None = None
    observed_days: int = 0
    expected_days: int = 0
    day_coverage_pct: FiniteFloat = 0


class HistoricalOut(BaseModel):
    metadata: ReportMetadata
    comparison: HistoricalComparison
    windows: list[HistoricalWindow]


class WeekOut(Coverage):
    assessment_date: date | None = None
    spi_3: FiniteFloat | None = None
    calculated_category: str | None = None
    empirical_percentile: FiniteFloat | None = None
    analysis_start_date: date | None = None
    analysis_end_date: date | None = None
    analysis_record_coverage_pct: FiniteFloat | None = None
    start_date: date
    end_date: date
    rainfall_mm: FiniteFloat | None
    missing_days: int
    below_reference: bool | None


class WeeklyOut(BaseModel):
    metadata: ReportMetadata
    threshold_mm: FiniteFloat
    note: str = "Available rainfall accumulated over trailing seven-day windows, with coverage. Reference comparisons require complete known coverage; not forecasts or official drought categories."
    weeks: list[WeekOut]


class StationSummary(Coverage):
    station: StationOut
    rainfall_mm: FiniteFloat | None
    missing_days: int
    observed_days: int
    longest_confirmed_dry_spell_days: int | None


class StationsOut(BaseModel):
    metadata: ReportMetadata
    stations: list[StationSummary]
    least_rainfall_station_codes: list[str]
    longest_dry_spell_station_codes: list[str]


class Insight(BaseModel):
    code: str
    severity: Literal["info", "monitor", "attention"]
    title: str
    message: str
    station_codes: list[str] = Field(default_factory=list)
    metric: str
    value: FiniteFloat | None = None


class AlertsOut(BaseModel):
    metadata: ReportMetadata
    insights: list[Insight]


class DataUpdate(BaseModel):
    station_code: str
    variable_code: str
    unit: str
    latest_observed_at: datetime
    latest_local_date: date | None


class DataStatusOut(BaseModel):
    metadata: ReportMetadata
    updates: list[DataUpdate]
    stations_without_updates: list[str]
    note: str = "Latest usable observation timestamps, not ingestion times; no freshness guarantee."


class DashboardOut(BaseModel):
    metadata: ReportMetadata
    overview: OverviewOut
    rainfall: RainfallOut
    drought: DroughtOut
    historical: HistoricalOut
    weekly: WeeklyOut
    stations: StationsOut
    alerts: AlertsOut
    data_status: DataStatusOut
