from datetime import datetime

from fastmcp import FastMCP

from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository

from ai_drought_agent.app.services.drought_service import DroughtService


mcp = FastMCP("American Samoa Environmental Data")

stations = StationRepository()
variables = VariableRepository()
observations = ObservationRepository()
drought = DroughtService()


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
    } for row in rows]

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
        "vaipito": "Vaipito Uh"
    }

    code = station_code.strip().lower()
    return STATION_ALIASES.get(code, code)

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

if __name__ == "__main__":
    mcp.run(transport="http", port=8001)