from datetime import datetime
from sqlalchemy import select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Station, Variable


class ObservationRepository:
    def get_series(self, station_code: str, variable_code: str, start: datetime, end: datetime, interval_seconds: int | None = None) -> list[dict]:
        stmt = select(
            Observation.observed_at, Observation.local_date, Observation.interval_seconds, 
            Observation.value, Observation.quality_flag, Station.code.label("station_code"), 
            Variable.code.label("variable_code"), Variable.unit.label("unit")
        ).join(
            Station, Observation.station_id == Station.id
        ).join(
            Variable, Observation.variable_id == Variable.id
        ).where(
            Station.code == station_code, Variable.code == variable_code, 
            Observation.observed_at >= start, Observation.observed_at < end
        )
        
        if interval_seconds is not None:
            stmt = stmt.where(Observation.interval_seconds == interval_seconds)
        
        stmt = stmt.order_by(Observation.observed_at)
        
        with database.session() as session:
            rows = session.execute(stmt).mappings().all()
        
        return [dict(row) for row in rows]

    def get_multi_station_series(self, station_codes: list[str], variable_code: str, start: datetime, end: datetime) -> list[dict]:
        stmt = select(Observation.observed_at, Observation.local_date, Observation.interval_seconds, Observation.value, Observation.quality_flag, Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit.label("unit")).join(Station, Observation.station_id == Station.id).join(Variable, Observation.variable_id == Variable.id).where(Station.code.in_(station_codes), Variable.code == variable_code, Observation.observed_at >= start, Observation.observed_at < end).order_by(Station.code, Observation.observed_at)
        with database.session() as session:
            rows = session.execute(stmt).mappings().all()
        return [dict(row) for row in rows]
