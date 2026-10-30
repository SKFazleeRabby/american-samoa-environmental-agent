from datetime import datetime

from langchain.tools import tool
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository


stations = StationRepository()
variables = VariableRepository()
observations = ObservationRepository()

@tool
def list_stations() -> list[dict]:
    rows = stations.get_active()
    
    return [{
      "code": row.code, "name": row.name, "timezone": row.timezone, 
      "category": row.category, "status": row.status
    } for row in rows]

@tool
def list_variables() -> list[dict]:
    rows = variables.get_all()
    
    return [{
       "code": row.code, "name": row.name, "unit": row.unit, 
       "description": row.description, "aggregation": row.aggregation
    } for row in rows]

@tool
def get_observations(station_code: str, variable_code: str, start: str, end: str) -> list[dict]:
    return observations.get_series(
        station_code, variable_code,
        datetime.fromisoformat(start), datetime.fromisoformat(end)
    )