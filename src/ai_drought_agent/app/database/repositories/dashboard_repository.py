"""Read-only, bounded queries for dashboard sensor summaries and timestamps."""
from datetime import date

from sqlalchemy import Integer, func, select, text
from ai_drought_agent.app.database.repositories.dashboard_reads import has_read_models, timestamp_envelope

from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Station, Variable


class DashboardRepository:
    def __init__(self, session_factory=None):
        self.session_factory = session_factory or database.session

    def recorded_rainfall(self, codes, start, end):
        """Bounded raw readings for descriptive reports, including partial days."""
        statement = (select(Station.code.label('station_code'), Variable.unit,
            Observation.local_date, Observation.value, Observation.completeness_pct,
            Observation.quality_flag).select_from(Observation).join(Station).join(Variable)
            .where(Station.code.in_(codes), Variable.code == 'precipitation',
                Observation.interval_seconds == 86400, Observation.local_date.between(start, end),
                *timestamp_envelope(start, end), Observation.recorded()))
        with self.session_factory() as session:
            return [dict(row) for row in session.execute(statement).mappings()]

    def sensor_rows(self, codes: list[str], variables: list[str], start: date, end: date):
        """Aggregate samples at each stored cadence before selecting a daily representation."""
        statement = (
            select(Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit,
                   Observation.local_date, Observation.interval_seconds,
                   func.avg(Observation.value).label("value"), func.count().label("samples"),
                   func.min(Observation.completeness_pct).label('completeness_pct'),
                   func.count(Observation.completeness_pct).label('known_completeness'),
                   func.max((Observation.quality_flag == 'partial').cast(Integer)).label('has_partial'))
            .select_from(Observation).join(Station).join(Variable)
            .where(Station.code.in_(codes), Variable.code.in_(variables),
                   Observation.local_date.between(start, end), Observation.recorded(),
                   *timestamp_envelope(start, end),
                   Observation.value.between(-1e308, 1e308))
            .group_by(Station.code, Variable.code, Variable.unit,
                      Observation.local_date, Observation.interval_seconds)
        )
        with self.session_factory() as session:
            return [dict(row) for row in session.execute(statement).mappings()]

    def latest_updates(self, codes: list[str]):
        with self.session_factory() as session:
            if has_read_models(session):
                return [dict(row) for row in session.execute(text('''
                    SELECT s.code AS station_code, v.code AS variable_code, v.unit,
                        d.observed_at AS latest_observed_at, d.local_date AS latest_local_date
                    FROM dashboard_latest_observations d
                    JOIN stations s ON s.id=d.station_id JOIN variables v ON v.id=d.variable_id
                    WHERE s.code=ANY(:codes) ORDER BY v.code, s.code
                '''), {'codes': codes}).mappings()]
        ranked = (
            select(Station.code.label("station_code"), Variable.code.label("variable_code"), Variable.unit,
                   Observation.observed_at.label("latest_observed_at"),
                   Observation.local_date.label("latest_local_date"),
                   func.row_number().over(partition_by=(Observation.station_id, Observation.variable_id),
                                          order_by=Observation.observed_at.desc()).label("position"))
            .select_from(Observation).join(Station).join(Variable)
            .where(Station.code.in_(codes), Observation.usable(),
                   Observation.value.between(-1e308, 1e308)).subquery()
        )
        with self.session_factory() as session:
            return [dict(row) for row in session.execute(select(ranked).where(ranked.c.position == 1)
                    .order_by(ranked.c.variable_code, ranked.c.station_code)).mappings()]
