from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from math import fsum

from fastmcp import FastMCP
from ai_drought_agent.app.tools.document_tools import (
    search_documents, get_document_passage, get_document_metadata,
)

from ai_drought_agent.app.agents.schemas.visualization import VisualizationRequest
from ai_drought_agent.app.database.models import Station
from ai_drought_agent.app.database.repositories.analytics_query_repository import AnalyticsQueryRepository
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.services.drought_service import (
    BASELINE_END_YEAR,
    BASELINE_START_YEAR,
    DroughtService,
)
from ai_drought_agent.app.services.observation_preview import observation_preview
from ai_drought_agent.app.services.station_analysis_service import StationAnalysisService
from ai_drought_agent.app.config.semantic_registry import resolve_variable_code
from ai_drought_agent.app.config.station_policy import analysis_allowed, require_analysis_station
from ai_drought_agent.app.services.visualization_service import VisualizationService


mcp = FastMCP("American Samoa Environmental Data")
mcp.tool(search_documents)
mcp.tool(get_document_passage)
mcp.tool(get_document_metadata)
stations = StationRepository(analysis=True)
variables = VariableRepository()
observations = ObservationRepository()
analytics = AnalyticsQueryRepository()
visual = VisualizationService()
drought = DroughtService(available_data=True)


@mcp.tool
def calculate_percent_of_normal(observed: float, normal: float) -> float | None:
    """Calculate observed rainfall as a percentage of an established baseline."""
    return drought.percent_of_normal(observed, normal)


@mcp.tool
def calculate_percentile(historical_values: list[float], current_value: float) -> float:
    """Rank a current observation against comparable historical values, including ties."""
    if not historical_values:
        raise ValueError("historical_values cannot be empty")
    return drought.percentile(historical_values, current_value)


@mcp.tool
def calculate_longest_dry_run(daily_precip_mm: list[float], threshold_mm: float = 1.0) -> int:
    """Find the longest run strictly below the threshold in a complete daily series."""
    return drought.longest_dry_run(daily_precip_mm, threshold_mm)


def _known_drought_stations() -> dict[str, Station]:
    return {station.code.casefold(): station for station in stations.get_all(category="all", status="all") if analysis_allowed(station.code)}


def _drought_station(station_code: str, known_stations: dict[str, Station]) -> Station:
    require_analysis_station(_resolve_station_code(station_code.strip().casefold()))
    code = station_code.strip().casefold()
    station = known_stations.get(code) or known_stations.get(_resolve_station_code(code).casefold())
    if station is None:
        raise ValueError(f"Unknown station: {station_code}")
    return station


def _active_drought_station(station_code: str) -> Station:
    station = _drought_station(station_code, _known_drought_stations())
    if station.status != "active":
        raise ValueError(f"Station {station.code} is inactive and cannot be used for drought indicators.")
    return station


def _completed_day_range(start: date, end: date, timezone: str) -> None:
    if start > end:
        raise ValueError("start_date must be on or before end_date.")
    if end >= datetime.now(ZoneInfo(timezone)).date():
        raise ValueError("The reporting period must end on a completed local day.")


def _daily_precipitation(station_code: str, start: date, end: date, *, qualifying_only=False) -> dict[date, float]:
    rows = observations.get_daily_observations(station_code, "precipitation", start, end)
    return drought.daily_rainfall([r for r in rows if not qualifying_only or r.get('quality_flag') != 'partial'])


def _report_coverage(rows, codes, start, end):
    normalized = [dict(row, station_code=row.get('station_code', codes[0])) for row in rows]
    daily = drought.rainfall_by_station(normalized, codes)
    groups = {}
    for row in normalized:
        code, day = row['station_code'], row['local_date']
        if code in codes and start <= day <= end and day in daily[code]:
            groups.setdefault((code, day), []).append(row.get('completeness_pct'))
    percentages = [min(pcts) if all(p is not None for p in pcts) else None for pcts in groups.values()]
    expected = ((end-start).days+1) * len(codes)
    unknown = sum(p is None for p in percentages)
    return dict(observed_station_days=len(groups), expected_station_days=expected,
        record_coverage_pct=100 * len(groups) / expected,
        sampling_completeness_pct=None if unknown else fsum(percentages) / expected,
        unknown_completeness_days=unknown)


def _spi_month(ending_month: str | None, timezone: str, through: date | None = None) -> date:
    if ending_month is None:
        through = through or (datetime.now(ZoneInfo(timezone)).date() - timedelta(days=1))
        if through.day != monthrange(through.year, through.month)[1]:
            through = through.replace(day=1) - timedelta(days=1)
        month = through.replace(day=1)
    else:
        month = date.fromisoformat(f"{ending_month}-01")
    end = month.replace(day=monthrange(month.year, month.month)[1])
    _completed_day_range(month, end, timezone)
    return month


def _spi_data_bounds(month: date) -> tuple[date, date]:
    start = min(date(BASELINE_START_YEAR - 1, 1, 1), date(month.year - 1, 1, 1))
    end = month.replace(day=monthrange(month.year, month.month)[1])
    return start, max(end, date(BASELINE_END_YEAR, 12, 31))


def _comparison_data_bounds(start: date, end: date) -> tuple[date, date]:
    lookback_years = (end - start).days // 365 + 1
    first_baseline_day = date(BASELINE_START_YEAR - lookback_years, 1, 1)
    return min(start, first_baseline_day), max(end, date(BASELINE_END_YEAR, 12, 31))


@mcp.tool
def calculate_spi(station_code: str, ending_month: str | None = None) -> dict:
    """Report provisional available-data SPI-3/6/12 and coverage for an eligible active station.

    Supply a station code or alias and optionally a local calendar month as YYYY-MM.
    Defaults to the most recent completed local calendar month.
    Calibrate available-day rainfall means against matched 1991–2020 windows.
    Partial data and fewer than 30 baseline years may contribute; report the
    provisional status, coverage, and actual baseline sample count.
    """
    station = _active_drought_station(station_code)
    month = _spi_month(ending_month, station.timezone)
    rows = observations.get_daily_observations(station.code, 'precipitation', *_spi_data_bounds(month))
    report = drought.spi_report(drought.daily_rainfall(rows), month)
    for row in report['results']:
        row.update(_report_coverage(rows, [station.code], row['start_date'], row['end_date']))
    return {"station_code": station.code, "ending_month": month.isoformat()[:7], **report}


@mcp.tool
def get_longest_dry_spell(station_code: str, start_date: date, end_date: date, threshold_mm: float = 1.0) -> dict:
    """Get the longest confirmed dry spell at a station over inclusive local dates.

    A dry day has less rainfall than threshold_mm. Missing days break a spell.
    """
    station = _active_drought_station(station_code)
    _completed_day_range(start_date, end_date, station.timezone)
    daily = _daily_precipitation(station.code, start_date, end_date, qualifying_only=True)
    return {"station_code": station.code, **drought.longest_dry_spell(daily, start_date, end_date, threshold_mm)}


@mcp.tool
def compare_historical_rainfall(station_code: str, start_date: date, end_date: date) -> dict:
    """Compare active-station rainfall over inclusive local dates to matching 1991–2020 windows.

    Only for requested baseline/normal comparisons or drought assessments, not
    ordinary observation retrieval or period totals. Past dates alone do not require this tool.
    Compare available daily rainfall means and report provisional percent-of-normal,
    empirical percentile, recorded rainfall sum, and current/baseline coverage.
    """
    station = _active_drought_station(station_code)
    _completed_day_range(start_date, end_date, station.timezone)
    rows = observations.get_daily_observations(station.code, 'precipitation', *_comparison_data_bounds(start_date, end_date))
    return {"station_code": station.code, **drought.historical_comparison(drought.daily_rainfall(rows), start_date, end_date),
        **_report_coverage(rows, [station.code], start_date, end_date)}


@mcp.tool
def calculate_area_drought(
    station_codes: list[str] | None = None,
    ending_month: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    threshold_mm: float = 1.0,
    include_station_comparison: bool = False,
) -> dict:
    """Calculate area-wide SPI-3/6/12, dry spell, and historical rainfall comparison.

    By default use active stations with stored daily rainfall. For a specific island,
    supply its verified station codes or aliases. Give all selected stations equal
    weight per local day using whichever eligible stations have readings.
    SPI and historical comparisons use available-day means and report provisional
    results with coverage and baseline sample counts.
    Supply both inclusive dates for the dry spell and rainfall comparison, or omit
    them to use the SPI-3 window. SPI defaults to the last full local calendar month
    through end_date, or the latest complete local month when no dates are provided.
    Set include_station_comparison for a drought assessment. The tool calculates
    the area first, then each station over the same periods, and compares stations
    by rainfall, longest dry spell, and SPI at each timescale.
    """
    timezone = "Pacific/Pago_Pago"
    if (start_date is None) != (end_date is None):
        raise ValueError("Provide both start_date and end_date or omit both.")
    if start_date is not None and end_date is not None:
        _completed_day_range(start_date, end_date, timezone)

    known_stations = _known_drought_stations()
    if station_codes is None:
        recorded = observations.list_daily_station_codes("precipitation")
        codes = [code for code in recorded if code.casefold() in known_stations
                 and known_stations[code.casefold()].status == "active"]
        scope = "active_daily_rainfall_stations"
    else:
        selected = [_drought_station(code, known_stations) for code in station_codes]
        inactive = [station.code for station in selected if station.status != "active"]
        if inactive:
            raise ValueError(f"Inactive stations cannot enter drought indicators: {', '.join(inactive)}")
        codes = sorted({station.code for station in selected})
        scope = "selected_stations"
    if not codes:
        raise ValueError("At least one active daily rainfall station is required.")

    month = _spi_month(ending_month, timezone, through=end_date)
    start, end = _spi_data_bounds(month)
    if start_date is not None and end_date is not None:
        comparison_start, comparison_end = _comparison_data_bounds(start_date, end_date)
        start, end = min(start, comparison_start), max(end, comparison_end)
    rows = observations.get_multi_station_daily_observations(codes, "precipitation", start, end)
    daily_by_station = drought.rainfall_by_station(rows, codes)
    qualifying = drought.rainfall_by_station([r for r in rows if r.get('quality_flag') != 'partial'], codes)
    daily = drought.average_daily_rainfall(daily_by_station)
    spi = drought.spi_report(daily, month)
    if start_date is None or end_date is None:
        spi_3 = spi["results"][0]
        start_date, end_date = spi_3["start_date"], spi_3["end_date"]

    report = {
        "scope": scope,
        "station_codes": codes,
        "aggregation": "equal_weight_mean_of_available_eligible_stations_per_local_day",
        "provisional": True,
        "spi": {"ending_month": month.isoformat()[:7], **spi},
        "dry_spell": drought.longest_dry_spell(DroughtService().average_daily_rainfall(qualifying), start_date, end_date, threshold_mm),
        "historical_comparison": drought.historical_comparison(daily, start_date, end_date),
    }
    for result in [*report['spi']['results'], report['historical_comparison']]:
        result.update(_report_coverage(rows, codes, result['start_date'], result['end_date']))
    if include_station_comparison:
        station_reports = [
            {
                "station_code": code,
                "spi": drought.spi_report(series, month),
                "dry_spell": drought.longest_dry_spell(qualifying[code], start_date, end_date, threshold_mm),
                "historical_comparison": drought.historical_comparison(series, start_date, end_date),
            }
            for code, series in daily_by_station.items()
        ]
        report["station_analyses"] = station_reports
        for station_report in station_reports:
            for result in [*station_report['spi']['results'], station_report['historical_comparison']]:
                result.update(_report_coverage([r for r in rows if r['station_code']==station_report['station_code']],
                    [station_report['station_code']], result['start_date'], result['end_date']))
        report["station_comparison"] = drought.compare_station_reports(station_reports)
    return report


@mcp.tool
def list_stations(category: str = "weather", status: str = "active") -> list[dict]:
    """
    Retrieve environmental monitoring stations from the database,
    optionally filtered by station category and operational status.

    Use this tool when users ask to list, discover, or filter available
    monitoring stations.

    Args:
        category: Station category to filter by.
            - "weather": Weather monitoring stations (default).
            - "stream": Stream monitoring stations.
            - "all": All station categories.

        status: Operational status to filter by.
            - "active": Active stations (default).
            - "inactive": Inactive stations.
            - "all": Stations regardless of status.

    Returns:
        list[dict]: A list of station records matching the filters.
            Returns an empty list if no stations match.

    Raises:
        ValueError: If category or status contains an unsupported value.
    """

    rows = stations.get_all(category=category, status=status)


    return [{
      "code": row.code, "name": row.name, "timezone": row.timezone,
      "category": row.category, "status": row.status
    } for row in rows if analysis_allowed(row.code)]

@mcp.tool
def station_resolver(station_code: str) -> str:
    """
    Resolve an alternate station identifier to its canonical database code.

    Use this tool when a user mentions a station code or alias.

    Args:
        station_code: Station identifier provided by the user.

    Returns:
        Canonical station code if an alias exists; otherwise,
        returns the original identifier normalized to lowercase.
    """

    return _resolve_station_code(station_code)


def _resolve_station_code(station_code: str) -> str:
    station_aliases = {
        "toap6": "Toa Ridge Wrcc",
        "sfgp6": "Siufaga Wrcc",
        "airport": "Airport5101",
        "pago pago": "Airport5101",
        "nstu": "Airport5101",
        "aasu": "Aasu Uh",
        "aunuu": "Aunuu Uh",
        "afono": "Afono Uh",
        "poloa": "Poloa Uh",
        "vaipito": "Vaipito Uh",
        "smo": "Gml Smo",
        "gml smo": "Gml Smo"
    }

    original = station_code.strip()
    code = original.casefold()
    canonical = {value.casefold(): value for value in station_aliases.values()}
    return station_aliases.get(code, canonical.get(code, original))

@mcp.tool
def list_variables() -> list[dict]:
    """List environmental variables currently available in the database. Never assume a
variable exists before checking this tool when availability is uncertain."""

    rows = variables.get_all()

    return [{
       "code": row.code, "name": row.name, "unit": row.unit,
       "description": row.description, "aggregation": row.aggregation
    } for row in rows]

@mcp.tool
def get_observations(station_code: str, variable_code: str, start: str, end: str) -> list[dict]:
    """Retrieve observations for one station and variable over an ISO date-time range."""

    return observations.get_series(
        station_code, variable_code,
        datetime.fromisoformat(start), datetime.fromisoformat(end)
    )


@mcp.tool
def get_observation_sample(station_code: str, variable_code: str, start: str, end: str) -> dict:
    """Get a bounded observation sample over an ISO date-time range (end exclusive).

    For complete-period statistics, use a database summary tool or narrow the range.
    Not a mandatory check after a summary already supplies the requested total and coverage.
    """
    return observation_preview(observations, station_code, variable_code, start, end)


def _selected_station_codes(station_codes: list[str] | None) -> list[str]:
    known = _known_drought_stations()
    if station_codes is None:
        return sorted(station.code for station in known.values())
    if not station_codes:
        raise ValueError("Supply at least one station code or omit station_codes.")
    return sorted({_drought_station(code, known).code for code in station_codes})


@mcp.tool
def compare_station_rainfall(start_date: date, end_date: date, station_codes: list[str] | None = None) -> dict:
    """Rank station rainfall totals in one query over inclusive completed local dates.

    Defaults to stations with stored daily precipitation. Returns tied wettest/driest
    stations, recorded mm accumulations, and coverage. Partial sums are reported
    without extrapolation; only complete comparable sums enter wettest/driest rankings.
    """
    _completed_day_range(start_date, end_date, "Pacific/Pago_Pago")
    codes = (
        observations.list_daily_station_codes("precipitation") if station_codes is None
        else _selected_station_codes(station_codes)
    )
    return StationAnalysisService(observations).compare_rainfall(codes, start_date, end_date)


@mcp.tool
def get_observation_samples(
    start: str, end: str, variable_code: str, station_codes: list[str] | None = None,
) -> dict:
    """Get bounded samples for multiple stations in one SQL query, with per-station truncation."""
    return StationAnalysisService(observations).observation_samples(
        _selected_station_codes(station_codes), resolve_variable_code(variable_code), start, end,
    )


@mcp.tool
def get_data_availability(station_codes: list[str] | None = None, variable_code: str | None = None,
                          detail: str = 'summary', offset: int = 0, limit: int = 100, include_days: bool = False) -> dict:
    """Get compact coverage; use detail='bounds' for earliest/latest dates only,
    detail='cadence' for daily/hourly sampling,
    and detail='yearly' for annual counts and missing years.
    Filter rainfall with variable_code='precipitation'. Bounds span the full selection.
    Set include_days=True with yearly detail for distinct-day percentages.
    Results are paginated at 100 rows; follow next_offset for further rows.
    """
    codes = _selected_station_codes(station_codes)
    return StationAnalysisService(observations).availability(codes, variable_code, detail, offset, limit, include_days=include_days)


@mcp.tool
def get_latest_observation(station_code: str, variable_code: str) -> dict | None:
    """Find the most recent usable observation date for a station and variable."""
    return observations.get_latest(station_code, variable_code)


@mcp.tool
def summarize_variable(station_code: str, variable_code: str, start:str, end: str, aggregation: str = "mean") -> list[dict]:
    """Aggregate one variable at one station over an ISO date range; aggregation is sum or mean.

    Use compare_station_rainfall for rainfall totals with daily deduplication and coverage.
    Do not call this tool when the user only wants recorded observations.
    """
    if aggregation not in ("sum", "mean"):
        raise ValueError("aggregation must be sum or mean")

    return analytics.aggregate(
        [station_code], variable_code,
        datetime.fromisoformat(start), datetime.fromisoformat(end),
        aggregation
    )

@mcp.tool
def compare_stations(station_codes: list[str], variable_code: str, start: str, end: str, aggregation: str = "mean") -> list[dict]:
    """Compare a shared variable across verified canonical station codes."""
    if aggregation not in ("sum", "mean"):
            raise ValueError("aggregation must be sum or mean")

    return analytics.aggregate(
        station_codes, variable_code,
        datetime.fromisoformat(start), datetime.fromisoformat(end),
        aggregation
    )

@mcp.tool
def get_extrema(station_code: str, variable_code: str, start: str, end: str) -> dict:
    """Get minimum and maximum for one station and variable."""
    return analytics.extrema(
        station_code, variable_code,
        datetime.fromisoformat(start), datetime.fromisoformat(end),
    )

@mcp.tool
def create_visualizations(question: str, goal: str, columns: list[str], rows: list[dict]) -> str:
    """
        Generate visualizations from structured data based on a user's analytical request.

        Use this tool when a user requests a chart, graph, or visual representation
        of data, or when a visualization would help explain analytical results.

        Args:
            question: Original user question or analytical request.
            goal: Description of what the visualization should communicate.
            columns: Exact column names from the supplied rows.
            rows: Data records retrieved from the source or prepared by analysis.

        Returns:
            Serialized Plotly figure JSON for the client to render.
    """
    vis_request = VisualizationRequest(question=question, goal=goal, columns=columns, rows=rows)
    return visual.execute_visualizations(vis_request)

if __name__ == "__main__":
    import os

    mcp.run(transport="http", host=os.getenv('MCP_HOST', '127.0.0.1'), port=8001)
