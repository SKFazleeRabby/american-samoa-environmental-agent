"""Explorer HTTP endpoints reuse repositories, services, catalogs and model configuration."""
import csv
from datetime import date
from io import StringIO
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from api.dependencies import get_dashboard_service
from api.explorer_schemas import (ExplorerExportPreview, ExplorerOverview, ExplorerPage, ExplorerPageRequest,
                                  ExplorerQuestion, ExplorerReport, ExplorerSelection)
from ai_drought_agent.app.services.explorer_planner import ExplorerPlanner
from ai_drought_agent.app.services.explorer_service import ExplorerService


router = APIRouter(prefix="/explorer", tags=["Data explorer"])


def get_explorer_service(catalog=Depends(get_dashboard_service)):
    return ExplorerService(catalog=catalog)


Service = Annotated[ExplorerService, Depends(get_explorer_service)]


@router.get("/overview", response_model=ExplorerOverview)
def overview(service: Service, start_date: date | None = None, end_date: date | None = None):
    return service.overview(start_date, end_date)


@router.post("/query", response_model=ExplorerReport)
def explore(question: ExplorerQuestion, service: Service):
    scope, planner = ExplorerPlanner(service).plan(question)
    return service.report(scope, planner)


@router.post("/records", response_model=ExplorerPage)
def records(request: ExplorerPageRequest, service: Service):
    rows = service.export_records(request)
    return service.page(rows, request.page, request.page_size)


@router.post("/export/preview", response_model=ExplorerExportPreview)
def export_preview(selection: ExplorerSelection, service: Service):
    rows = service.export_records(selection)
    return {"total_rows": len(rows), "missing_rows": sum(r["value"] is None for r in rows),
            "partial_rows": sum(r["status"] == "partial" for r in rows),
            "observed_rows": sum(r["status"] == "observed" for r in rows), "scope": selection}


@router.post("/export.csv", summary="Export every matching supported record, independently of pagination")
def export_csv(selection: ExplorerSelection, service: Service):
    rows = service.export_records(selection)
    fields = ["period", "end_date", "station_code", "station_name", "variable_code", "variable_name",
              "value", "unit", "aggregation", "status", "observed_days", "expected_days", "completeness_pct"]
    output = StringIO(newline="")
    output.write("\ufeff")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        # Catalog text is untrusted spreadsheet input, including names and units.
        writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value for key, value in row.items()})
    filename = f"observations_{selection.start_date}_{selection.end_date}_{selection.resolution}.csv"
    return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
