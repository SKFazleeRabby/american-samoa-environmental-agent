from sqlalchemy import select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Source, Station, Variable

class SourceRepository:
    def get_active_sources(self, station_code: str | None = None, variable_code: str | None = None) -> list[dict]:
        stmt = select(Source.source, Source.source_station_code, Source.source_variable_code, Source.api_endpoint, Station.code.label("station_code"), Variable.code.label("variable_code")).join(Station, Source.station_id == Station.id).join(Variable, Source.variable_id == Variable.id).where(Source.is_active.is_(True))
        if station_code:
            stmt = stmt.where(Station.code == station_code)
        if variable_code:
            stmt = stmt.where(Variable.code == variable_code)
        with database.session() as session:
            rows = session.execute(stmt).mappings().all()
        return [dict(row) for row in rows]
