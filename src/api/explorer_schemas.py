"""Data explorer contracts: canonical scopes are shared by records and exports."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, FiniteFloat

from api.schemas import StationOut, VariableOut


from ai_drought_agent.app.models.explorer import ExplorerSelection, ExplorerScope, ExplorerQuestion, ExplorerPageRequest


class ExplorerRecord(BaseModel):
    period: date
    end_date: date
    station_code: str
    station_name: str
    variable_code: str
    variable_name: str
    value: FiniteFloat | None
    unit: str
    aggregation: str
    status: Literal["observed", "partial", "missing", "conflict"]
    observed_days: int
    expected_days: int
    completeness_pct: FiniteFloat | None = None


class ExplorerPage(BaseModel):
    rows: list[ExplorerRecord]
    total_rows: int
    page: int
    page_size: int
    total_pages: int


class ExplorerStatistic(BaseModel):
    station_code: str | None = None
    variable_code: str
    variable_name: str
    unit: str
    aggregation: str
    value: FiniteFloat | None
    observed_days: int
    expected_days: int
    coverage_percent: FiniteFloat | None
    status: str


class ExplorerChartPoint(BaseModel):
    variable_code: str | None = None
    date: date
    station_code: str
    station_name: str
    value: FiniteFloat | None
    second_value: FiniteFloat | None = None


class ExplorerReport(BaseModel):
    scope: ExplorerScope
    planner: str
    summary: str
    summary_table: list[ExplorerStatistic]
    detailed_analysis: list[str]
    data: ExplorerPage
    chart_data: list[ExplorerChartPoint]
    variables: list[VariableOut]
    stations: list[StationOut]


class ExplorerOverview(BaseModel):
    start_date: date
    end_date: date
    week_end: date
    completed_days: int
    timezone: str
    generated_at: str
    stations: list[StationOut]
    variables: list[VariableOut]
    summaries: list[ExplorerStatistic]
    reporting_station_codes: list[str]
    station_observed_days: dict[str, int]
    latest_observed_at: str | None
    notices: list[str]


class ExplorerExportPreview(BaseModel):
    total_rows: int
    missing_rows: int
    partial_rows: int
    observed_rows: int
    scope: ExplorerSelection
