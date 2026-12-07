from datetime import UTC, date, datetime
from typing import Literal

from ai_drought_agent.app.config.semantic_registry import resolve_variable_code
from ai_drought_agent.app.config.settings import settings
from ai_drought_agent.app.config.station_policy import analysis_codes
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.services.drought_service import DroughtService
from ai_drought_agent.app.services.availability_metrics import add_day_coverage, metric_notice
from ai_drought_agent.app.validation.analysis_validator import AnalysisValidator


class StationAnalysisService:
    def __init__(self, observations: ObservationRepository):
        self.observations = observations
        self.drought = DroughtService(available_data=True)

    def compare_rainfall(self, station_codes: list[str], start: date, end: date) -> dict:
        """Report available local-day accumulations and coverage in one database query."""
        if start > end:
            raise ValueError("start_date must be on or before end_date.")
        codes = sorted(set(analysis_codes(station_codes)))
        records = self.observations.get_multi_station_daily_observations(codes, "precipitation", start, end)
        daily = self.drought.rainfall_by_station(records, codes)
        qualifying = self.drought.rainfall_by_station([r for r in records if r.get('quality_flag') != 'partial'], codes)
        rows = []
        for code, series in daily.items():
            comparison = self.drought.longest_dry_spell(qualifying[code], start, end)
            total, missing = self.drought.analysis_total(series, start, end)
            rows.append({
                "station_code": code, "rainfall_mm": total, "missing_days": missing,
                "observed_days": len(series),
                "partial_days": len(series) - len(qualifying[code]),
                **self.drought.window_stats(series, start, end),
                "longest_confirmed_dry_spell_days": comparison["longest_confirmed_run_days"],
            })
        complete = [row for row in rows if row["rainfall_mm"] is not None and row['missing_days'] == 0 and row['partial_days'] == 0]
        highest = max((row["rainfall_mm"] for row in complete), default=None)
        lowest = min((row["rainfall_mm"] for row in complete), default=None)
        return {
            "start_date": start, "end_date": end, "unit": "mm", "rows": rows,
            "most_rainfall_stations": [row["station_code"] for row in complete if row["rainfall_mm"] == highest],
            "least_rainfall_stations": [row["station_code"] for row in complete if row["rainfall_mm"] == lowest],
        }

    def observation_samples(self, station_codes: list[str], variable_code: str, start: str, end: str) -> dict:
        lower, upper = (datetime.fromisoformat(value) for value in (start, end))
        lower, upper = (point if point.tzinfo else point.replace(tzinfo=UTC) for point in (lower, upper))
        if lower >= upper:
            raise ValueError("The observation start must precede the end.")
        codes = sorted(set(analysis_codes(station_codes)))
        limit = max(1, min(settings.max_rows, 100))
        records = self.observations.get_station_samples(codes, variable_code, lower, upper, limit + 1)
        grouped = {code: [] for code in codes}
        for row in records:
            grouped[row["station_code"]].append({key: value for key, value in row.items() if key != "sample_row"})
        samples = []
        for code, rows in grouped.items():
            sample = rows[:limit]
            validation = AnalysisValidator().validate_rows(
                sample, lower.isoformat(), upper.isoformat(), station_code=code, variable_code=variable_code,
            )
            samples.append({
                "station_code": code, "rows": sample if validation["valid"] else [],
                "validation": validation, "truncated": len(rows) > limit,
            })
        return {
            "start": lower, "end": upper, "per_station_limit": limit, "samples": samples,
            "notice": "Use database summaries or narrower periods for complete statistics.",
        }

    def availability(self, station_codes: list[str] | None = None, variable_code: str | None = None,
                     detail: Literal['summary', 'bounds', 'cadence', 'yearly'] = 'summary', offset: int = 0, limit: int = 100, *, include_days: bool = False) -> dict:
        if detail not in {'summary', 'bounds', 'cadence', 'yearly'} or offset < 0 or not 1 <= limit <= 100:
            raise ValueError('Use summary, bounds, cadence, or yearly detail, offset >= 0, and limit between 1 and 100.')
        result = self.availability_snapshot(station_codes, variable_code, detail, include_days=include_days)
        rows = result['rows']
        result.update(rows=rows[offset:offset + limit], offset=offset,
                      next_offset=offset + limit if offset + limit < len(rows) else None)
        result['notice'] += ' Rows are paginated; use next_offset for additional rows.'
        return result

    def availability_snapshot(self, station_codes=None, variable_code=None, detail='summary', *, include_days=False) -> dict:
        """Build one complete aggregate snapshot for in-process consumers.

        Public MCP pagination remains in availability(); chart generation need not
        repeat the same aggregate database query for every transport page.
        """
        if detail not in {'summary', 'bounds', 'cadence', 'yearly'}:
            raise ValueError('Unsupported availability detail.')
        station_codes = analysis_codes(station_codes) if station_codes is not None else None
        variable = resolve_variable_code(variable_code) if variable_code is not None else None
        if include_days and detail != 'yearly':
            raise ValueError('Day percentages require yearly detail.')
        records = self.observations.data_availability(
            station_codes, variable, by_year=detail == 'yearly',
            **({'include_days': True} if include_days else {}))
        if detail == 'bounds':
            rows = [{'first_date': min(row['first_date'] for row in records),
                     'last_date': max(row['last_date'] for row in records)}] if records else []
        elif detail == 'cadence':
            cadences = {}
            for row in records:
                cadence = row['interval_seconds']
                item = cadences.setdefault(cadence, {'interval_seconds': cadence, 'record_count': 0,
                    'first_date': row['first_date'], 'last_date': row['last_date']})
                item['record_count'] += row['record_count']
                item['first_date'] = min(item['first_date'], row['first_date'])
                item['last_date'] = max(item['last_date'], row['last_date'])
            rows = sorted(cadences.values(), key=lambda row: row['interval_seconds'])
        elif detail == 'summary':
            rows = records
        else:
            rows = self._yearly_availability(records)
            if include_days:
                rows = add_day_coverage(rows)
        dates = [row['first_date'] for row in records if row['first_date'] is not None]
        last_dates = [row['last_date'] for row in records if row['last_date'] is not None]
        return {
            'detail': detail, 'first_date': min(dates, default=None), 'last_date': max(last_dates, default=None),
            'cadences_seconds': sorted({row['interval_seconds'] for row in records}),
            'rows': rows, 'total_rows': len(rows), 'offset': 0, 'next_offset': None,
            'stations_without_records': sorted(set(station_codes or []) - {row['station_code'] for row in records}),
            'date_basis': 'recorded_local_date',
            **({'coverage_notice': metric_notice('available_percent')} if include_days else {}),
            'notice': 'Bounds describe recorded finite observations, including partial readings; they do not imply continuous coverage. Counts are by cadence and may overlap. Excluded analysis stations and records without a local date are omitted.',
        }

    @staticmethod
    def _yearly_availability(records: list[dict]) -> list[dict]:
        groups = {}
        for row in records:
            key = (row["station_code"], row["variable_code"], row["unit"], row["interval_seconds"])
            year = int(row["year"])
            if isinstance(row["year"], bool) or row["year"] != year:
                raise ValueError("Yearly availability requires whole-number years.")
            # PostgreSQL EXTRACT returns Decimal; expose integer years consistently.
            groups.setdefault(key, {})[year] = {**row, "year": year}
        rows = []
        first_year = min((int(row["year"]) for row in records), default=None)
        last_year = max((int(row["year"]) for row in records), default=None)
        for (station, code, unit, interval), yearly in groups.items():
            for year in range(first_year, last_year + 1):
                rows.append(yearly.get(year, {
                    "station_code": station, "variable_code": code, "unit": unit,
                    "interval_seconds": interval, "year": year, "record_count": 0,
                    "first_date": None, "last_date": None,
                }))
        return rows
