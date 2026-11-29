from datetime import datetime
from sqlalchemy import func, select
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Station, Variable
from ai_drought_agent.app.config.station_policy import analysis_codes, require_analysis_station


class AnalyticsQueryRepository:
    def aggregate(self, station_codes: list[str], variable_code: str, start: datetime,
                  end: datetime, aggregation: str = "mean") -> list[dict]:

        station_codes = analysis_codes(station_codes)
        aggregate_fn = func.sum(Observation.value) if aggregation == "sum" else func.avg(Observation.value)

        stmt = select(
                Station.code.label("station_code"), Variable.code.label("variable_code"),
                Variable.unit.label("unit"), aggregate_fn.label("value")
            ).join(
                Station, Observation.station_id == Station.id
            ).join(
                Variable, Observation.variable_id == Variable.id
            ).where(
                Station.code.in_(station_codes), Variable.code == variable_code,
                Observation.observed_at >= start, Observation.observed_at < end,
                Observation.recorded()
            ).group_by(
                Station.code, Variable.code, Variable.unit
            ).order_by(Station.code)

        with database.session() as session:
            rows = session.execute(stmt).mappings().all()

        return [dict(row) for row in rows]

    def extrema(self, station_code, variable_code, start, end):
        require_analysis_station(station_code)
        stmt = (select(func.min(Observation.value), func.max(Observation.value), func.count())
                .join(Station, Observation.station_id == Station.id)
                .join(Variable, Observation.variable_id == Variable.id)
                .where(Station.code == station_code, Variable.code == variable_code,
                    Observation.observed_at >= start, Observation.observed_at < end,
                    Observation.recorded()))

        with database.session() as session:
            minimum, maximum, count = session.execute(stmt).one()

        return {"station_code": station_code, "variable_code": variable_code,
                "min": minimum, "max": maximum, "count": count}

    def daily_series(self, station_codes: list[str], variable_code: str,
                     start: datetime, end: datetime) -> list[dict]:
        """Return stored daily values with their recorded local date."""
        if start >= end:
            raise ValueError("Start must be before end.")
        station_codes = analysis_codes(station_codes)
        day = func.coalesce(Observation.local_date, func.date(Observation.observed_at)).label("day")
        stmt = (
            select(
                Station.code.label("station_code"), day, Observation.observed_at,
                Variable.unit.label("unit"), Observation.value,
            )
            .select_from(Observation)
            .join(Station, Observation.station_id == Station.id)
            .join(Variable, Observation.variable_id == Variable.id)
            .where(
                Station.code.in_(station_codes), Variable.code == variable_code,
                Observation.observed_at >= start, Observation.observed_at < end,
                Observation.recorded(),
            )
            .order_by(Station.code, day, Observation.observed_at)
        )
        with database.session() as session:
            return [dict(row) for row in session.execute(stmt).mappings()]
