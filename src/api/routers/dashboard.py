import csv
from io import StringIO
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from api.dependencies import get_snapshot
from api.schemas import (
    AlertsOut, DashboardOut, DataStatusOut, DroughtOut, HistoricalOut,
    OverviewOut, RainfallOut, StationsOut, WeeklyOut,
)
from ai_drought_agent.app.services.dashboard_service import DashboardSnapshot


router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
Snapshot = Annotated[DashboardSnapshot, Depends(get_snapshot)]
Weeks = Annotated[int, Query(ge=1, le=52)]
Reference = Annotated[float, Query(ge=0, le=10000, allow_inf_nan=False)]


@router.get("", response_model=DashboardOut, summary="Load all dashboard panels from one request")
def dashboard(snapshot: Snapshot, weeks: Weeks = 8, weekly_reference_mm: Reference = 25.):
    return snapshot.full(weeks, weekly_reference_mm)


@router.get("/overview", response_model=OverviewOut)
def overview(snapshot: Snapshot):
    return snapshot.overview


@router.get('/current', response_model=OverviewOut, summary='Current conditions without historical baseline calculations')
def current(snapshot: Snapshot):
    return snapshot.current


@router.get("/rainfall", response_model=RainfallOut, summary="Daily area rainfall, cumulative total, and chart comparators")
def rainfall(snapshot: Snapshot):
    return snapshot.rainfall


@router.get("/drought", response_model=DroughtOut, summary="Area-first SPI-3/6/12, dry spells, history, and station comparison")
def drought(snapshot: Snapshot):
    return snapshot.drought


@router.get("/historical-rainfall", response_model=HistoricalOut)
def historical_rainfall(snapshot: Snapshot):
    return snapshot.historical


@router.get("/weekly-rainfall", response_model=WeeklyOut)
def weekly_rainfall(snapshot: Snapshot, weeks: Weeks = 8, weekly_reference_mm: Reference = 25.):
    return snapshot.weekly(weeks, weekly_reference_mm)


@router.get("/stations", response_model=StationsOut, summary="Map-ready station metadata, rainfall totals, dry runs, and priorities")
def stations(snapshot: Snapshot):
    return snapshot.station_summary


@router.get("/alerts", response_model=AlertsOut)
def alerts(snapshot: Snapshot):
    return snapshot.alerts


@router.get("/data-status", response_model=DataStatusOut)
def data_status(snapshot: Snapshot):
    return snapshot.data_status


@router.get("/stations.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}},
            summary="Export the same station comparison shown in the dashboard")
def station_export(snapshot: Snapshot):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["station_code", "station_name", "rainfall_mm", "observed_days", "missing_days", "longest_confirmed_dry_spell_days",
                     'status', 'record_coverage_pct', 'sampling_completeness_pct', 'unknown_completeness_days'])
    for row in snapshot.station_summary["stations"]:
        # Prefix formula-like labels so spreadsheet applications do not execute station names.
        safe = lambda value: "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
        writer.writerow([safe(row["station"]["code"]), safe(row["station"]["name"]), row["rainfall_mm"],
                         row["observed_days"], row["missing_days"], row["longest_confirmed_dry_spell_days"],
                         row['status'], row['record_coverage_pct'], row['sampling_completeness_pct'], row['unknown_completeness_days']])
    filename = f"station-rainfall_{snapshot.window.start}_{snapshot.window.end}.csv"
    return Response(stream.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
