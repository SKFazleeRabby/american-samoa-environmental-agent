from datetime import UTC, datetime

from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


def observation_preview(
    observations: ObservationRepository, station_code: str, variable_code: str, start: str, end: str,
) -> dict:
    """Supply a bounded sample for model context and make incomplete coverage explicit."""
    lower, upper = (datetime.fromisoformat(value) for value in (start, end))
    lower, upper = (point if point.tzinfo else point.replace(tzinfo=UTC) for point in (lower, upper))
    if lower >= upper:
        raise ValueError("The observation start must precede the end.")

    limit = max(1, min(settings.max_rows, 100))
    rows = observations.get_series(station_code, variable_code, lower, upper, limit=limit + 1, valid_only=True)
    sample = rows[:limit]
    result = AnalysisValidator().validate_rows(
        sample, lower.isoformat(), upper.isoformat(), station_code=station_code, variable_code=variable_code,
    )
    truncated = len(rows) > limit
    return {
        "rows": sample if result["valid"] else [],
        "validation": result,
        "truncated": truncated,
        "notice": "Use a shorter date range or a database aggregate for complete coverage." if truncated else None,
    }
