"""Bounded, read-only inputs for the environmental data explorer."""
from sqlalchemy import func, select

from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Source, Station, Variable
from ai_drought_agent.app.database.repositories.dashboard_reads import timestamp_envelope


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
            return set(session.execute(observed)) | set(session.execute(configured))

    def daily_inputs(self, stations, variables, start, end):
        statement = (
            select(Station.code.label("station_code"), Variable.code.label("variable_code"),
                   Observation.local_date, Observation.interval_seconds,
                   func.min(Observation.value).label("minimum"), func.max(Observation.value).label("maximum"),
                   func.avg(Observation.value).label("mean"), func.sum(Observation.value).label("total"),
                   func.count().label("samples"))
            .select_from(Observation).join(Station).join(Variable)
            .where(Station.code.in_(stations), Variable.code.in_(variables),
                   Observation.local_date.between(start, end), Observation.usable(),
                   *timestamp_envelope(start, end),
                   Observation.value.between(-1e308, 1e308))
            .group_by(Station.code, Variable.code, Observation.local_date, Observation.interval_seconds)
        )
        with self.session_factory() as session:
            return [dict(row) for row in session.execute(statement).mappings()]

    def latest_measurement(self, stations):
        statement = (select(func.max(Observation.observed_at)).select_from(Observation).join(Station)
                     .where(Station.code.in_(stations), Observation.usable(),
                            Observation.value.between(-1e308, 1e308)))
        with self.session_factory() as session:
            return session.scalar(statement)
