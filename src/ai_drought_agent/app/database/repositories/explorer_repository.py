"""Bounded, read-only inputs for the environmental data explorer."""
from sqlalchemy import case, func, select, text

from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Source, Station, Variable
from ai_drought_agent.app.database.repositories.dashboard_reads import has_read_models, timestamp_envelope


class ExplorerRepository:
    def __init__(self, session_factory=None):
        self.session_factory = session_factory or database.session

    def supported_pairs(self, stations, variables):
        # Support is established by a configured source or an existing observation,
        # never by the Cartesian product of every station and every variable.
        observed = (select(Station.code, Variable.code).select_from(Observation)
                    .join(Station).join(Variable)
                    .where(Station.code.in_(stations), Variable.code.in_(variables)).distinct())
        configured = (select(Station.code, Variable.code).select_from(Source)
                      .join(Station).join(Variable)
                      .where(Station.code.in_(stations), Variable.code.in_(variables), Source.is_active.is_(True)))
        with self.session_factory() as session:
            if session.bind.dialect.name == 'postgresql' and session.scalar(text("SELECT to_regclass('explorer_observed_pairs') IS NOT NULL")):
                pairs = session.execute(text('''
                    SELECT s.code,v.code FROM explorer_observed_pairs p
                    JOIN stations s ON s.id=p.station_id JOIN variables v ON v.id=p.variable_id
                    WHERE s.code=ANY(:stations) AND v.code=ANY(:variables) AND p.observation_count>0
                '''), {'stations': stations, 'variables': variables})
                return set(pairs) | set(session.execute(configured))
            return set(session.execute(observed)) | set(session.execute(configured))

    def daily_inputs(self, stations, variables, start, end):
        statement = (
            select(Station.code.label("station_code"), Variable.code.label("variable_code"),
                   Observation.local_date, Observation.interval_seconds,
                   func.min(Observation.value).label("minimum"), func.max(Observation.value).label("maximum"),
                   func.avg(Observation.value).label("mean"), func.sum(Observation.value).label("total"),
                   func.min(Observation.completeness_pct).label("completeness_pct"),
                   func.max(case((Observation.quality_flag == 'partial',1),else_=0)).label("has_partial"),
                   func.count().label("samples"))
            .select_from(Observation).join(Station).join(Variable)
            .where(Station.code.in_(stations), Variable.code.in_(variables),
                   Observation.local_date.between(start, end), Observation.recorded(),
                   *timestamp_envelope(start, end),
                   Observation.value.between(-1e308, 1e308))
            .group_by(Station.code, Variable.code, Observation.local_date, Observation.interval_seconds)
        )
        with self.session_factory() as session:
            return [dict(row) for row in session.execute(statement).mappings()]

    def latest_completed_date(self, stations, variables, before):
        statement = (select(func.max(Observation.local_date)).select_from(Observation)
                     .join(Station).join(Variable)
                     .where(Station.code.in_(stations), Variable.code.in_(variables),
                            Observation.local_date < before, Observation.recorded()))
        with self.session_factory() as session:
            # Prune Timescale chunks for the usual recent-data case; retain an
            # unrestricted fallback so stale stations still use their latest data.
            from datetime import timedelta
            recent = before - timedelta(days=30)
            latest = session.scalar(statement.where(Observation.local_date >= recent,
                                    *timestamp_envelope(recent, before)))
            if latest is not None:
                return latest
            return session.scalar(statement)

    def latest_measurement(self, stations):
        statement = (select(func.max(Observation.observed_at)).select_from(Observation).join(Station)
                     .where(Station.code.in_(stations), Observation.usable(),
                            Observation.value.between(-1e308, 1e308)))
        with self.session_factory() as session:
            if has_read_models(session):
                return session.scalar(text('''
                    SELECT max(d.observed_at) FROM dashboard_latest_observations d
                    JOIN stations s ON s.id=d.station_id WHERE s.code=ANY(:stations)
                '''), {'stations': stations})
            return session.scalar(statement)
