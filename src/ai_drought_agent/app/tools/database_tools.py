from langchain.tools import tool
from typing import Literal
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.services.observation_preview import observation_preview
from ai_drought_agent.app.services.station_analysis_service import StationAnalysisService


stations = StationRepository(analysis=True)
variables = VariableRepository()
observations = ObservationRepository()

@tool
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
    } for row in rows]

@tool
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
    
    STATION_ALIASES = {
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

    code = station_code.strip().lower()
    return STATION_ALIASES.get(code, code)

@tool
def list_variables() -> list[dict]:
    """List environmental variables currently available in the database. Never assume a
variable exists before checking this tool when availability is uncertain."""

    rows = variables.get_all()
    
    return [{
       "code": row.code, "name": row.name, "unit": row.unit, 
       "description": row.description, "aggregation": row.aggregation
    } for row in rows]

@tool
def get_observations(station_code: str, variable_code: str, start: str, end: str) -> dict:
    """Sample observations over an ISO date-time range (end exclusive; use a timezone offset)."""
    return observation_preview(observations, station_code, variable_code, start, end)


@tool
def get_data_availability(station_codes: list[str] | None = None, variable_code: str | None = None,
                          detail: Literal['summary', 'bounds', 'cadence', 'yearly'] = 'summary', offset: int = 0, limit: int = 100) -> dict:
    """Get compact recorded date bounds by default. Filter rainfall with variable_code='precipitation'.
    first_date/last_date cover the entire selected scope, not just this page; bounds do not imply no gaps.
    Use detail='bounds' for earliest/latest recorded dates only, without per-station inventories.
    Use detail='cadence' for daily/hourly/subdaily sampling questions, without annual or station inventories.
    Request detail='yearly' only for annual counts or availability charts. Follow next_offset for more rows.
    Responses contain at most 100 rows; narrow station/variable filters before requesting yearly detail.
    """
    if station_codes is None:
        station_codes = [station.code for station in stations.get_all(category="all", status="all")]
    return StationAnalysisService(observations).availability(station_codes, variable_code, detail, offset, limit)


@tool(response_format="content_and_artifact")
def visualize_availability(rows: list[dict]) -> tuple[str, dict]:
    """Delegate a coverage chart to VisualizationAgent using exact get_data_availability rows."""
    from ai_drought_agent.app.agents.visualization_agent import VisualizationAgent

    chart = VisualizationAgent.availability_figure(rows)
    return "The availability chart is attached to the discovery answer.", chart.model_dump(mode="json")
