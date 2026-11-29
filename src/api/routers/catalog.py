from typing import Annotated, Literal

from fastapi import APIRouter, Depends

from api.dependencies import get_dashboard_service
from api.schemas import StationOut, VariableOut
from ai_drought_agent.app.services.dashboard_service import DashboardService, station_data


router = APIRouter(tags=["Catalog"])
Service = Annotated[DashboardService, Depends(get_dashboard_service)]


@router.get("/stations", response_model=list[StationOut])
def stations(service: Service, category: Literal["weather", "stream", "all"] = "all",
             status: Literal["active", "inactive", "all"] = "active"):
    return [station_data(station) for station in service.stations.get_all(category=category, status=status)]


@router.get("/variables", response_model=list[VariableOut])
def variables(service: Service):
    return service.variables.get_all()
