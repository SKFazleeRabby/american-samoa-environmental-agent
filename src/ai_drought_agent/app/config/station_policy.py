"""Analysis exclusions do not change station status, ingestion, or Explorer access."""
from ai_drought_agent.app.config.settings import settings


def excluded_station_codes():
    return {code.strip().casefold() for code in settings.analysis_excluded_stations.split(',') if code.strip()}


def analysis_allowed(code):
    return code.strip().casefold() not in excluded_station_codes()


def analysis_codes(codes):
    return [code for code in codes if analysis_allowed(code)]


def require_analysis_station(code):
    if not analysis_allowed(code):
        raise ValueError(f'{code} is excluded from analysis by ANALYSIS_EXCLUDED_STATIONS; its data remains available in Data Explorer.')
