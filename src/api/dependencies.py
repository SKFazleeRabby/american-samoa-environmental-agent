from datetime import date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Query, Request
from pydantic import StringConstraints

from ai_drought_agent.app.services.dashboard_service import DashboardService, DashboardWindow, TIMEZONE


def get_dashboard_service(request: Request) -> DashboardService:
    return request.app.state.dashboard_service


def reporting_window(
    assessment_date: date | None = None,
    days: Annotated[int | None, Query(ge=1, le=366)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
    station_codes: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]] | None, Query(max_length=50)] = None,
    ending_month: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    threshold_mm: Annotated[float, Query(gt=0, le=1000, allow_inf_nan=False)] = 1.,
) -> DashboardWindow:
    if assessment_date is not None or (start_date is None and end_date is None and ending_month is None and days is None):
        if start_date is not None or end_date is not None or ending_month is not None or days is not None:
            raise ValueError('Do not combine assessment_date with custom dates or ending_month.')
        return DashboardWindow.for_assessment(assessment_date, tuple(station_codes or ()), threshold_mm)
    if start_date is not None and end_date is None:
        raise ValueError("Provide end_date when start_date is specified.")
    end = end_date or (datetime.now(ZoneInfo(TIMEZONE)).date() - timedelta(days=1))
    start = start_date or (end - timedelta(days=(days or 10) - 1))
    return DashboardWindow(start, end, tuple(station_codes or ()), ending_month, threshold_mm)


def get_snapshot(
    window: Annotated[DashboardWindow, Depends(reporting_window)],
    service: Annotated[DashboardService, Depends(get_dashboard_service)],
):
    return service.snapshot(window)
