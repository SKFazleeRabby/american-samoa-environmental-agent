from datetime import date, datetime
from sqlalchemy import extract, func, select, text
from ai_drought_agent.app.database.repositories.dashboard_reads import has_read_models
from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Station, Variable


def _daily_observations(columns, variable_code: str):
    return (
        select(*columns).select_from(Observation)
        .join(Station, Observation.station_id == Station.id)
        .join(Variable, Observation.variable_id == Variable.id)
        .where(
            Variable.code == variable_code,
            Observation.interval_seconds == 86400,
            Observation.local_date.is_not(None),
            Observation.usable(),
        )
    )


class ObservationRepository:
    def get_station_samples(
        self, station_codes: list[str], variable_code: str, start: datetime, end: datetime, per_station_limit: int,
    ) -> list[dict]:
        ranked = (
            select(
                Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit,
                Observation.local_date, Observation.observed_at, Observation.value,
                Observation.interval_seconds, Observation.quality_flag,
                Observation.completeness_pct, Observation.ingestion_source,
                func.row_number().over(
                    partition_by=Station.code,
                    order_by=(Observation.observed_at, Observation.interval_seconds),
                ).label("sample_row"),
            )
            .select_from(Observation)
            .join(Station, Observation.station_id == Station.id)
            .join(Variable, Observation.variable_id == Variable.id)
            .where(
                Station.code.in_(station_codes), Variable.code == variable_code,
                Observation.observed_at >= start, Observation.observed_at < end,
                Observation.recorded(),
            ).subquery()
        )
        stmt = select(ranked).where(ranked.c.sample_row <= per_station_limit).order_by(
            ranked.c.station_code, ranked.c.sample_row,
        )
        with database.session() as session:
            return [dict(row) for row in session.execute(stmt).mappings()]

    def data_availability(self, station_codes: list[str] | None, variable_code: str | None) -> list[dict]:
        year = extract("year", Observation.local_date).label("year")
        stmt = (
            select(
                Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit,
                Observation.interval_seconds, year, func.count().label("record_count"),
                func.min(Observation.local_date).label("first_date"),
                func.max(Observation.local_date).label("last_date"),
            )
            .select_from(Observation)
            .join(Station, Observation.station_id == Station.id)
            .join(Variable, Observation.variable_id == Variable.id)
            .where(Observation.local_date.is_not(None), Observation.recorded())
            .group_by(Station.code, Variable.code, Variable.unit, Observation.interval_seconds, year)
            .order_by(Station.code, Variable.code, Observation.interval_seconds, year)
        )
        if station_codes is not None:
            stmt = stmt.where(Station.code.in_(station_codes))
        if variable_code is not None:
            stmt = stmt.where(Variable.code == variable_code)
        with database.session() as session:
            return [dict(row) for row in session.execute(stmt).mappings()]

    def get_daily_observations(self, station_code: str, variable_code: str, start: date, end: date) -> list[dict]:
        """Read daily totals by the day they represent, including the end date."""
        columns = (Observation.local_date, Observation.value, Variable.unit.label("unit"))
        stmt = _daily_observations(columns, variable_code).where(
            Station.code == station_code, Observation.local_date.between(start, end),
        )
        with database.session() as session:
            return [dict(row) for row in session.execute(stmt).mappings()]

    def list_daily_station_codes(self, variable_code: str) -> list[str]:
        stmt = _daily_observations((Station.code,), variable_code).distinct().order_by(Station.code)
        with database.session() as session:
            if has_read_models(session):
                return list(session.scalars(text('''
                    SELECT DISTINCT s.code FROM dashboard_daily_observations d
                    JOIN stations s ON s.id=d.station_id JOIN variables v ON v.id=d.variable_id
                    WHERE v.code=:variable ORDER BY s.code
                '''), {'variable': variable_code}))
            return list(session.scalars(stmt))

    def get_multi_station_daily_observations(
        self, station_codes: list[str], variable_code: str, start: date, end: date,
    ) -> list[dict]:
        columns = (Station.code.label("station_code"), Observation.local_date, Observation.value, Variable.unit)
        stmt = _daily_observations(columns, variable_code).where(
            Station.code.in_(station_codes), Observation.local_date.between(start, end),
        )
        with database.session() as session:
            if has_read_models(session):
                return [dict(row) for row in session.execute(text('''
                    SELECT s.code AS station_code, d.local_date, d.value, v.unit
                    FROM dashboard_daily_observations d
                    JOIN stations s ON s.id=d.station_id JOIN variables v ON v.id=d.variable_id
                    WHERE s.code=ANY(:codes) AND v.code=:variable AND d.local_date BETWEEN :start AND :end
                '''), {'codes': station_codes, 'variable': variable_code, 'start': start, 'end': end}).mappings()]
            return [dict(row) for row in session.execute(stmt).mappings()]

    def get_latest(self, station_code: str, variable_code: str) -> dict | None:
        stmt = (
            select(Observation.observed_at, Observation.local_date)
            .select_from(Observation)
            .join(Station, Observation.station_id == Station.id)
            .join(Variable, Observation.variable_id == Variable.id)
            .where(
                Station.code == station_code, Variable.code == variable_code,
                Observation.usable(),
            )
            .order_by(Observation.observed_at.desc())
            .limit(1)
        )
        with database.session() as session:
            row = session.execute(stmt).mappings().first()
        return dict(row) if row is not None else None

    def get_series(
        self, station_code: str, variable_code: str, start: datetime, end: datetime,
        interval_seconds: int | None = None, *, limit: int | None = None, valid_only: bool = False,
    ) -> list[dict]:
        stmt = select(
            Observation.observed_at, Observation.local_date, Observation.interval_seconds, 
            Observation.value, Observation.quality_flag, Observation.completeness_pct,
            Observation.ingestion_source, Station.code.label("station_code"),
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
        if valid_only:
            stmt = stmt.where(Observation.usable())
        stmt = stmt.order_by(Observation.observed_at, Observation.interval_seconds).limit(limit)
        
        with database.session() as session:
            rows = session.execute(stmt).mappings().all()
        
        return [dict(row) for row in rows]

    def get_multi_station_series(self, station_codes: list[str], variable_code: str, start: datetime, end: datetime) -> list[dict]:
        stmt = select(Observation.observed_at, Observation.local_date, Observation.interval_seconds, Observation.value, Observation.quality_flag, Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit.label("unit")).join(Station, Observation.station_id == Station.id).join(Variable, Observation.variable_id == Variable.id).where(Station.code.in_(station_codes), Variable.code == variable_code, Observation.observed_at >= start, Observation.observed_at < end).order_by(Station.code, Observation.observed_at)
        with database.session() as session:
            rows = session.execute(stmt).mappings().all()
        return [dict(row) for row in rows]
