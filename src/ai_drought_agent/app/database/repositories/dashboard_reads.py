"""Shared query helpers; no schema changes occur in request handlers."""
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import text

from ai_drought_agent.app.database.models import Observation


def has_read_models(session):
    return session.bind.dialect.name == 'postgresql' and session.scalar(text(
        "SELECT to_regclass('dashboard_daily_observations') IS NOT NULL "
        "AND to_regclass('dashboard_latest_observations') IS NOT NULL "
        "AND to_regclass('dashboard_read_migrations') IS NOT NULL"
    ))


def timestamp_envelope(start, end):
    # local_date remains authoritative. Include every UTC offset and end-stamped
    # daily readings; the conservative envelope still prunes unrelated chunks.
    lower = datetime.combine(start, time.min, UTC) - timedelta(days=1)
    upper = datetime.combine(end, time.min, UTC) + timedelta(days=2)
    return Observation.observed_at >= lower, Observation.observed_at < upper


def has_available_read_models(session):
    return session.bind.dialect.name == 'postgresql' and session.scalar(text(
        "SELECT to_regclass('dashboard_recorded_daily_observations') IS NOT NULL"
    ))
