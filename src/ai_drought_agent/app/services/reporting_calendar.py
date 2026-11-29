"""Tuesday assessment labels with an explicit completed-daily-data approximation."""
from datetime import UTC, date, datetime, time, timedelta
from calendar import monthrange


def assessment_cutoff(day: date) -> datetime:
    if day.weekday() != 1:
        raise ValueError('assessment_date must be a Tuesday.')
    return datetime.combine(day, time(12), UTC)


def latest_assessment(now: datetime | None = None) -> date:
    now = (now or datetime.now(UTC)).astimezone(UTC)
    day = now.date() - timedelta(days=(now.weekday() - 1) % 7)
    return day - timedelta(days=7) if assessment_cutoff(day) > now else day


def rolling_start(end: date, months: int) -> date:
    """Subtract calendar months from the exclusive end, clamping month-end dates."""
    exclusive = end + timedelta(days=1)
    year, month = divmod(exclusive.year * 12 + exclusive.month - 1 - months, 12)
    return date(year, month + 1, min(exclusive.day, monthrange(year, month + 1)[1]))
