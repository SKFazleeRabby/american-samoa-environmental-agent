"""ORM analytics over observations already stored at daily resolution."""

from datetime import datetime

from sqlalchemy import func, select

from ai_drought_agent.app.database.connection import database
from ai_drought_agent.app.database.models import Observation, Station, Variable


class AnalyticsQueryRepository:
    def _statement(self, station_codes, variable_code, start, end, *columns):
        if start >= end:
            raise ValueError("Start must be before end.")
        return (
            select(Station.code.label("station_code"), *columns)
            .select_from(Observation)
            .join(Station, Observation.station_id == Station.id)
            .join(Variable, Observation.variable_id == Variable.id)
            .where(
                Station.code.in_(station_codes), Variable.code == variable_code,
                Observation.observed_at >= start, Observation.observed_at < end,
                Observation.quality_flag != "invalid",
            )
        )

    def _execute(self, stmt):
        with database.session() as session:
            return [dict(row) for row in session.execute(stmt).mappings().all()]

    def aggregate(self, station_codes: list[str], variable_code: str,
                  start: datetime, end: datetime, aggregation: str = "mean") -> list[dict]:
        """Summarize stored daily values across the requested period."""
        if aggregation not in {"mean", "sum"}:
            raise ValueError(f"Unsupported aggregation: {aggregation}")
        aggregate_fn = func.sum if aggregation == "sum" else func.avg
        stmt = self._statement(
            station_codes, variable_code, start, end,
            Variable.code.label("variable_code"), Variable.unit.label("unit"),
            aggregate_fn(Observation.value).label("value"),
        ).group_by(Station.code, Variable.code, Variable.unit).order_by(Station.code)
        return self._execute(stmt)

    def daily_series(self, station_codes: list[str], variable_code: str,
                     start: datetime, end: datetime) -> list[dict]:
        """Return stored daily values unchanged, using the recorded local date.

        observed_at preserves the original timestamp and provides the day when
        local_date is absent. No daily resampling or aggregation is performed.
        """
        day = func.coalesce(Observation.local_date, func.date(Observation.observed_at)).label("day")
        stmt = self._statement(
            station_codes, variable_code, start, end,
            day, Observation.observed_at, Variable.unit.label("unit"), Observation.value,
        ).order_by(Station.code, day, Observation.observed_at)
        return self._execute(stmt)
