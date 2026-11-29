"""Dashboard orchestration over database repositories and existing scientific services.

No LLM, MCP transport, mock observations, or HTTP concepts belong in this layer.
"""
from calendar import monthrange
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from math import isfinite, fsum
from statistics import mean
from zoneinfo import ZoneInfo
from threading import RLock
from time import monotonic

from ai_drought_agent.app.database.repositories.dashboard_repository import DashboardRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.services.drought_service import DroughtService
from ai_drought_agent.app.config.station_policy import analysis_allowed, excluded_station_codes


from ai_drought_agent.app.services.reporting_calendar import assessment_cutoff, latest_assessment, rolling_start


TIMEZONE = "Pacific/Pago_Pago"


class UnknownStationError(LookupError):
    pass


@dataclass(frozen=True)
class DashboardWindow:
    start: date
    end: date
    codes: tuple[str, ...] = ()
    ending_month: str | None = None
    threshold_mm: float = 1.0

    assessment_date: date | None = None
    align_drought: bool = False

    @classmethod
    def for_assessment(cls, day=None, codes=(), threshold_mm=1.):
        day = day or latest_assessment()
        return cls(day - timedelta(days=7), day - timedelta(days=1), codes, None, threshold_mm, day)

    def __post_init__(self):
        if self.assessment_date:
            if assessment_cutoff(self.assessment_date) > datetime.now(UTC):
                raise ValueError("Assessment cutoff has not passed yet.")
            if self.ending_month or self.start != self.assessment_date - timedelta(days=7) or self.end != self.assessment_date - timedelta(days=1):
                raise ValueError("Weekly assessments require the seven completed local days before Tuesday.")
        if self.start > self.end or (self.end - self.start).days >= 366:
            raise ValueError("Reporting windows must contain 1–366 inclusive days.")
        if self.start < date(1900, 1, 1):
            raise ValueError("Reporting dates must be on or after 1900-01-01.")
        if self.end > datetime.now(ZoneInfo(TIMEZONE)).date():
            raise ValueError("The reporting period cannot end after today in American Samoa.")
        if not isfinite(self.threshold_mm) or not 0 < self.threshold_mm <= 1000:
            raise ValueError("Dry-day threshold must be finite and between 0 and 1000 mm.")
        if len(self.codes) > 50:
            raise ValueError("Select no more than 50 stations.")
        self.spi_month  # Validate calendar selection before performing any database queries.

    @property
    def spi_month(self):
        if self.ending_month:
            try:
                month = date.fromisoformat(self.ending_month + "-01")
            except ValueError:
                raise ValueError("ending_month must be a valid YYYY-MM calendar month.") from None
        else:
            through = self.end
            if through.day != monthrange(through.year, through.month)[1]:
                through = through.replace(day=1) - timedelta(days=1)
            month = through.replace(day=1)
        if month.replace(day=monthrange(month.year, month.month)[1]) > self.end:
            raise ValueError("SPI ending month must finish on or before the reporting end date.")
        return month


def days_between(start, end):
    return (start + timedelta(days=i) for i in range((end - start).days + 1))


def station_data(station):
    return {key: getattr(station, key) for key in (
        "code", "name", "latitude", "longitude", "elevation_m", "timezone", "category", "status", "operator",
    )} | {'analysis_excluded': not analysis_allowed(station.code)}


class DashboardService:
    def __init__(self, stations=None, observations=None, variables=None, dashboard=None,
                 *, cache_seconds=0, cache_max_entries=16, clock=monotonic):
        self.stations = stations or StationRepository()
        self.observations = observations or ObservationRepository()
        self.variables = variables or VariableRepository()
        self.dashboard = dashboard or DashboardRepository()
        self.cache_seconds, self.cache_max_entries, self.clock = cache_seconds, cache_max_entries, clock
        self._cache, self._cache_lock = OrderedDict(), RLock()

    def cached_input(self, key, load):
        if self.cache_seconds <= 0:
            return load()
        # Coalesce simultaneous requests for baseline inputs. Store only inputs,
        # never whole responses, so scope and report timestamps remain request-specific.
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None and self.clock() - cached[0] < self.cache_seconds:
                self._cache.move_to_end(key)
                return deepcopy(cached[1])
            value = load()
            self._cache[key] = (self.clock(), deepcopy(value))
            self._cache.move_to_end(key)
            while len(self._cache) > self.cache_max_entries:
                self._cache.popitem(last=False)
            return value

    def snapshot(self, window):
        known = {s.code.casefold(): s for s in self.stations.get_all(category="all", status="all")}
        if window.codes:
            missing = [code for code in window.codes if code.strip().casefold() not in known]
            if missing:
                raise UnknownStationError("Unknown station codes: " + ", ".join(missing))
            selected = {known[code.strip().casefold()].code: known[code.strip().casefold()] for code in window.codes}
            if any(s.status != "active" for s in selected.values()):
                raise ValueError("Inactive stations cannot enter dashboard drought indicators or their baselines.")
            if any(not analysis_allowed(s.code) for s in selected.values()):
                raise ValueError('Selected station is excluded by ANALYSIS_EXCLUDED_STATIONS; use Data Explorer for its observations.')
        else:
            rainfall = set(self.cached_input(('eligible_daily', 'precipitation'),
                lambda: self.observations.list_daily_station_codes("precipitation")))
            selected = {s.code: s for s in known.values() if s.status == "active" and s.code in rainfall and analysis_allowed(s.code)}
        if not selected:
            raise ValueError("No active stations with stored daily rainfall are available.")
        if len(selected) > 50:
            raise ValueError("Network exceeds 50 stations; select an explicit group of up to 50 stations.")
        return DashboardSnapshot(self, window, [selected[key] for key in sorted(selected)])


class DashboardSnapshot:
    """Request-scoped cached inputs; the combined endpoint does not repeat rainfall queries."""
    def __init__(self, service, window, stations):
        self.service, self.window, self.stations = service, window, stations
        self.drought_service = DroughtService(available_data=True)
        self.codes = [s.code for s in stations]
        self.days = (window.end - window.start).days + 1
        self.month = window.end.replace(day=1) if window.assessment_date else window.spi_month
        self.metadata = {
            "start_date": window.start, "end_date": window.end, "days": self.days,
            "date_basis": "inclusive selected Samoa local dates; today may be incomplete",
            "station_codes": self.codes,
            "scope": "selected_stations" if window.codes else "active_station_network",
            "generated_at": datetime.now(UTC),
            "notices": [
                "Island membership is not stored; supply verified station codes for an island-specific scope.",
                "SPI-based USDM equivalents are indicators, not official drought designations.",
                "Descriptive rainfall includes available partial accumulations. Missing, invalid, non-finite, and conflicting readings are not filled with zero or extrapolated.",
                "Record coverage is recorded station-days / selected station-days. Sampling completeness averages stored percentages across the same denominator, counting absent station-days as 0%; any unknown recorded percentage makes sampling completeness unknown.",
                "SPI and historical comparisons use available daily station means, including partial readings. Contributor sets may change by day and year. Results are provisional; coverage and baseline counts must accompany interpretation.",
                'Stations excluded from analysis (still available in Explorer): ' + (', '.join(sorted(excluded_station_codes())) or 'none') + '.',
                "Airport temperature is from METAR; its relative humidity is derived from temperature and dew point. Hourly sensor completeness differs from the binary availability indicator on Airport 24-hour rainfall reports. Soil moisture is not supplied by METAR.",
            ],
        }
        day = window.assessment_date
        if window.align_drought:
            candidate = min(window.end - timedelta(days=(window.end.weekday() - 1) % 7), latest_assessment())
            day = candidate if candidate >= window.start else None
        self.assessment_day = day
        if window.align_drought or day:
            self.metadata.update(assessment_date=day, drought_week_start=day - timedelta(days=7) if day else None,
                drought_week_end=day - timedelta(days=1) if day else None)
            if day:
                cutoff = assessment_cutoff(day)
                self.metadata.update(assessment_cutoff_utc=cutoff, daily_data_cutoff_utc=cutoff - timedelta(hours=1), cutoff_lag_hours=1)
                self.metadata['notices'].append('Drought indicators use the last eligible Tuesday in the selected range, with completed daily data through Monday, one hour before the Tuesday 12:00 UTC cutoff. Other observations follow the selected dates. Airport rainfall retains its reported 24-hour observation-date convention.')
            else:
                self.metadata['notices'].append('No eligible Tuesday assessment falls in the selected date range. Drought indicators are unavailable; other observations still follow the selected dates.')
        if window.end == datetime.now(ZoneInfo(TIMEZONE)).date():
            self.metadata['notices'].append('The selected range includes today in Samoa. Today may be incomplete; available readings are shown with coverage.')
        if service.cache_seconds:
            self.metadata['notices'].append(f'Observation inputs may be cached for up to {service.cache_seconds} seconds.')

    @cached_property
    def rain_by_station(self):
        # Include baseline, previous period, trailing weeks, and SPI-12 lookback in one batch.
        start = min(date(1990, 1, 1), self.window.start - timedelta(days=self.days),
                    self.window.end - timedelta(days=364), date(self.month.year - 1, 1, 1))
        end = max(date(2020, 12, 31), self.window.end)
        return self._rainfall_inputs(start, end)

    def _rainfall_inputs(self, start, end):
        rows = self.service.cached_input(('rainfall_rows', tuple(self.codes), start, end),
            lambda: self.service.observations.get_multi_station_daily_observations(self.codes, 'precipitation', start, end))
        self.rain_rows = rows
        return self.drought_service.rainfall_by_station(rows, self.codes)

    @cached_property
    def current(self):
        """Lightweight conditions without reading or computing historical baselines."""
        short = DashboardSnapshot(self.service, self.window, self.stations)
        short.rain_by_station = self._rainfall_inputs(self.window.start, self.window.end)
        return short._overview(include_drought=False)

    @cached_property
    def area(self):
        return self.drought_service.average_daily_rainfall(self.rain_by_station)

    @cached_property
    def qualifying_by_station(self):
        self.rain_by_station  # Load the indexed daily inputs first.
        return self.drought_service.rainfall_by_station(
            [r for r in self.rain_rows if r.get('quality_flag') != 'partial'], self.codes)

    @cached_property
    def recorded_rainfall(self):
        # Descriptive totals may include partial readings. Historical analysis
        # uses the separate indexed recorded-daily projection, including partials.
        start = min(self.window.start, self.window.end - timedelta(days=363))
        rows = self.service.cached_input(('recorded_rainfall', tuple(self.codes), start, self.window.end),
            lambda: self.service.dashboard.recorded_rainfall(self.codes, start, self.window.end))
        grouped = {}
        for row in rows:
            grouped.setdefault((row['station_code'], row['local_date']), []).append(row)
        result = {}
        for key, group in grouped.items():
            normalized = self.drought_service.daily_rainfall(group)
            if key[1] not in normalized:
                continue
            percentages = [r['completeness_pct'] for r in group]
            result[key] = dict(value=normalized[key[1]],
                pct=min(percentages) if all(p is not None for p in percentages) else None,
                partial=any(r['quality_flag'] == 'partial' for r in group))
        return result

    def coverage(self, start, end, codes=None):
        codes = self.codes if codes is None else codes
        days = list(days_between(start, end))
        rows = [self.recorded_rainfall.get((code, day)) for code in codes for day in days]
        observed = [r for r in rows if r is not None]
        unknown = sum(r['pct'] is None for r in observed)
        partial_days = sum(any(self.recorded_rainfall.get((code, day)) is None or
            self.recorded_rainfall[(code, day)]['partial'] for code in codes) for day in days)
        return dict(expected_station_days=len(rows), observed_station_days=len(observed),
            record_coverage_pct=100 * len(observed) / len(rows) if rows else 0.,
            sampling_completeness_pct=None if unknown else fsum(r['pct'] for r in observed) / len(rows) if rows else 0.,
            unknown_completeness_days=unknown, partial_days=partial_days,
            status='unavailable' if not observed else 'partial' if partial_days or unknown else 'ok')

    def available_area(self, day):
        values = [r['value'] for code in self.codes if (r := self.recorded_rainfall.get((code, day))) is not None]
        return mean(values) if values else None

    @cached_property
    def drought_snapshot(self):
        # Reuse the database-backed rainfall batch; only the assessment window changes.
        day = self.assessment_day or min(self.window.end - timedelta(days=(self.window.end.weekday() - 1) % 7), latest_assessment())
        day = max(day, date(1900, 1, 9))
        child = DashboardSnapshot(self.service, DashboardWindow.for_assessment(day, self.window.codes, self.window.threshold_mm), self.stations)
        child.rain_by_station = self.rain_by_station if self.assessment_day else {code: {} for code in self.codes}
        child.rain_rows = self.rain_rows if self.assessment_day else []
        child.metadata = {**self.metadata}
        return child

    @cached_property
    def drought(self):
        if self.window.align_drought:
            return self.drought_snapshot.drought
        def assess(series, codes, confirmed_series):
            report = {"spi": self.drought_service.spi_report(series, self.month, through_date=self.window.end if self.window.assessment_date else None),
                    "dry_spell": self.drought_service.longest_dry_spell(confirmed_series, self.window.start, self.window.end, self.window.threshold_mm),
                    "historical_comparison": self.drought_service.historical_comparison(series, rolling_start(self.window.end, 3) if self.window.assessment_date else self.window.start, self.window.end, lookback_months=3 if self.window.assessment_date else None)}
            for result in [*report['spi']['results'], report['historical_comparison']]:
                start, end = result['start_date'], result['end_date']
                result.update(self.analysis_coverage(start, end, codes))
                baseline = self.drought_service.historical_rainfall_windows(series, start, end, lookback_months=result.get("timescale_months", 3) if self.window.assessment_date else None)
                spatial = [self.analysis_coverage(row['start_date'], row['end_date'], codes)['record_coverage_pct']
                    for row in baseline if row['rainfall_mm'] is not None]
                result['baseline_mean_station_coverage_pct'] = mean(spatial) if spatial else 0.
            return report
        area = assess(self.area, self.codes, DroughtService().average_daily_rainfall(self.qualifying_by_station))
        stations = [{"station_code": code, **assess(self.rain_by_station[code], [code], self.qualifying_by_station[code])} for code in self.codes]
        return {"metadata": self.metadata, "ending_month": self.month.isoformat()[:7], "area": area,
                "stations": stations, "comparison": self.drought_service.compare_station_reports(stations)}

    @cached_property
    def rainfall(self):
        points, running, missing = [], 0., 0
        for day in days_between(self.window.start, self.window.end):
            value = self.available_area(day)
            historical = []
            for year in range(1991, 2021):
                try:
                    match = day.replace(year=year)
                except ValueError:
                    continue
                if match in self.area:
                    historical.append(self.area[match])
            if value is None:
                missing += 1
            else:
                running += value
            points.append({"date": day, "rainfall_mm": value,
                           "cumulative_rainfall_mm": running if value is not None else None,
                           "previous_period_mm": self.area.get(day - timedelta(days=self.days)),
                           "historical_mean_mm": mean(historical) if historical else None,
                           "historical_samples": len(historical),
                           "reporting_stations": sum((code, day) in self.recorded_rainfall for code in self.codes),
                           **self.coverage(day, day)})
        return {"metadata": self.metadata, "observed_days": self.days - missing, "missing_days": missing,
                "total_rainfall_mm": running if missing < self.days else None, "points": points,
                **self.coverage(self.window.start, self.window.end)}

    @cached_property
    def historical(self):
        if self.window.align_drought:
            return self.drought_snapshot.historical
        start = rolling_start(self.window.end, 3) if self.window.assessment_date else self.window.start
        kwargs = dict(lookback_months=3) if self.window.assessment_date else {}
        comparison = self.drought_service.historical_comparison(self.area, start, self.window.end, **kwargs)
        comparison.update(self.analysis_coverage(start, self.window.end, self.codes))
        windows = self.drought_service.historical_rainfall_windows(self.area, start, self.window.end, **kwargs)
        for row in windows:
            row.update(self.analysis_coverage(row['start_date'], row['end_date'], self.codes))
            row['status'] = 'ok' if row['record_coverage_pct'] == 100 and row['sampling_completeness_pct'] == 100 else 'partial' if row['observed_station_days'] else 'unavailable'
        spatial = [row['record_coverage_pct'] for row in windows if row['rainfall_mm'] is not None]
        comparison['baseline_mean_station_coverage_pct'] = mean(spatial) if spatial else 0.
        return {"metadata": self.metadata,
                "comparison": comparison, "windows": windows}

    @cached_property
    def analysis_daily_rows(self):
        grouped = {}
        for row in self.rain_rows:
            code, day = row['station_code'], row['local_date']
            if day in self.rain_by_station[code]:
                grouped.setdefault((code, day), []).append(row)
        result = {}
        for key, rows in grouped.items():
            percentages = [row.get('completeness_pct') for row in rows]
            result[key] = dict(completeness_pct=min(percentages) if all(p is not None for p in percentages) else None,
                partial=any(row.get('quality_flag') == 'partial' for row in rows))
        return result

    def analysis_coverage(self, start, end, codes):
        days = list(days_between(start, end))
        daily = {key: self.analysis_daily_rows[key] for code in codes for day in days
            if (key := (code, day)) in self.analysis_daily_rows}
        expected = ((end-start).days+1) * len(codes)
        unknown = sum(r.get('completeness_pct') is None for r in daily.values())
        partial_days = sum(any((code, day) not in daily or daily[(code, day)]['partial'] or
            daily[(code, day)]['completeness_pct'] != 100 for code in codes) for day in days)
        return dict(observed_station_days=len(daily), expected_station_days=expected,
            record_coverage_pct=100 * len(daily) / expected if expected else 0.,
            sampling_completeness_pct=None if unknown else fsum(r.get('completeness_pct', 0) for r in daily.values()) / expected if expected else 0.,
            unknown_completeness_days=unknown, partial_days=partial_days)

    def weekly(self, weeks=8, reference_mm=25.):
        if self.window.align_drought:
            return self.drought_snapshot.weekly(weeks, reference_mm) if self.assessment_day else {"metadata": self.metadata, "threshold_mm": reference_mm, "weeks": []}
        rows = []
        for offset in reversed(range(weeks)):
            end = self.window.end - timedelta(days=7 * offset)
            start = end - timedelta(days=6)
            values = [self.available_area(day) for day in days_between(start, end)]
            recorded = [v for v in values if v is not None]
            total, missing = (fsum(recorded) if recorded else None), 7 - len(recorded)
            coverage = self.coverage(start, end)
            assessment = {}
            if self.window.assessment_date:
                spi = self.drought_service.spi_report(self.area, end.replace(day=1), through_date=end, timescales=(3,))['results'][0]
                assessment = dict(assessment_date=end + timedelta(days=1), spi_3=spi['spi'],
                    calculated_category=spi['spi_usdm_category'], empirical_percentile=spi['empirical_percentile'],
                    analysis_start_date=spi['start_date'], analysis_end_date=end,
                    analysis_record_coverage_pct=self.analysis_coverage(spi['start_date'], end, self.codes)['record_coverage_pct'])
            rows.append({"start_date": start, "end_date": end, "rainfall_mm": total, **assessment,
                         "missing_days": missing, **coverage,
                         "below_reference": total < reference_mm if total is not None and coverage['status'] == 'ok' else None})
        return {"metadata": self.metadata, "threshold_mm": reference_mm, "weeks": rows}

    @cached_property
    def station_summary(self):
        rows = []
        for station in self.stations:
            dry = self.drought_service.longest_dry_spell(self.qualifying_by_station[station.code], self.window.start, self.window.end, self.window.threshold_mm)
            readings = [self.recorded_rainfall[(station.code, day)]['value']
                for day in days_between(self.window.start, self.window.end) if (station.code, day) in self.recorded_rainfall]
            coverage = self.coverage(self.window.start, self.window.end, [station.code])
            total, missing = (fsum(readings) if readings else None), self.days - len(readings)
            rows.append({"station": station_data(station), "rainfall_mm": total, "missing_days": missing,
                         "observed_days": len(readings), **coverage,
                         "longest_confirmed_dry_spell_days": dry["longest_confirmed_run_days"]})
        complete = [row for row in rows if row['status'] == 'ok']
        least = min((r["rainfall_mm"] for r in complete), default=None)
        longest = max((r["longest_confirmed_dry_spell_days"] for r in complete), default=None)
        return {"metadata": self.metadata, "stations": rows,
                "least_rainfall_station_codes": [r["station"]["code"] for r in complete if r["rainfall_mm"] == least],
                "longest_dry_spell_station_codes": [r["station"]["code"] for r in complete if r["longest_confirmed_dry_spell_days"] == longest]}

    @cached_property
    def overview(self):
        return self._overview()

    def _overview(self, include_drought=True):
        total = self.rainfall["total_rainfall_mm"]
        metrics = [
            {"code": "rainfall", "label": "Station-average period rainfall", "value": total, "unit": "mm",
             **self.coverage(self.window.start, self.window.end), "observed_days": self.rainfall["observed_days"],
             "expected_days": self.days, "contributing_stations": len({code for code, day in self.recorded_rainfall if self.window.start <= day <= self.window.end}),
             "expected_stations": len(self.codes),
             "note": "Sum of daily means of available station readings, including partial accumulations. Contributors may vary daily. No extrapolation or missing-to-zero substitution."},
            {"code": "active_stations", "label": "Included active rainfall stations", "value": len(self.codes), "status": "ok"},
        ]
        if include_drought:
            spi = self.drought["area"]["spi"]["results"][0]
            metrics.insert(1, {"code": "drought_classification", "label": "SPI-3 USDM equivalent", "value": spi["spi_usdm_category"],
                "status": "ok" if spi["spi"] is not None else "unavailable", "note": spi["status"] + "; not an official designation"})
        wanted = ["soil_moisture", "air_temperature", "relative_humidity"]
        metadata = {v.code: v for v in self.service.variables.get_all()}
        aliases = {"soil_moisture": ("soil_moisture",),
                   "air_temperature": ("air_temperature", "air_temp", "temperature"),
                   "relative_humidity": ("relative_humidity", "humidity")}
        actual = {code: next((candidate for candidate in aliases[code] if candidate in metadata), None) for code in wanted}
        variables = [code for code in actual.values() if code]
        rows = self.service.cached_input(('sensors', tuple(self.codes), tuple(variables), self.window.start, self.window.end),
            lambda: self.service.dashboard.sensor_rows(self.codes, variables, self.window.start, self.window.end))
        for code in wanted:
            grouped = {}
            for row in rows:
                if row["variable_code"] != actual[code] or not isfinite(row["value"]):
                    continue
                key = (row["station_code"], row["local_date"])
                # Prefer stored daily summaries; otherwise use the finest stored cadence's sample mean.
                priority = (0, 0) if row["interval_seconds"] == 86400 else (1, row["interval_seconds"])
                if key not in grouped or priority < grouped[key][0]:
                    grouped[key] = (priority, row["value"], row)
            contributors = sorted({station for station, _ in grouped})
            daily = [mean(grouped[(station, day)][1] for station in contributors if (station, day) in grouped)
                     for day in days_between(self.window.start, self.window.end)
                     if any((station, day) in grouped for station in contributors)]
            expected = self.days * len(self.codes)
            unknown = sum(r.get('known_completeness', 0) != r['samples'] or r['interval_seconds'] != 86400 for _, _, r in grouped.values())
            sampling = None if unknown else fsum(r['completeness_pct'] for _, _, r in grouped.values()) / expected
            partial = len(grouped) != expected or unknown or any(r.get('has_partial') for _, _, r in grouped.values())
            partial_days = sum(any((station, day) not in grouped or
                grouped[(station, day)][2].get('has_partial') or
                grouped[(station, day)][2].get('known_completeness', 0) != grouped[(station, day)][2]['samples'] or
                grouped[(station, day)][2]['interval_seconds'] != 86400 for station in self.codes)
                for day in days_between(self.window.start, self.window.end))
            variable = metadata.get(actual[code])
            metrics.append({"code": code, "label": variable.name if variable else code.replace("_", " ").title(),
                            "source_variable_code": actual[code],
                            "unit": variable.unit if variable else None, "value": mean(daily) if daily else None,
                            "status": "partial" if daily and partial else "ok" if daily else "unavailable",
                            "record_coverage_pct": 100 * len(grouped) / expected,
                            "sampling_completeness_pct": sampling,
                            "unknown_completeness_days": unknown,
                            "partial_days": partial_days,
                            "observed_station_days": len(grouped), "expected_station_days": expected,
                            "observed_days": len(daily), "expected_days": self.days,
                            "contributing_stations": len(contributors), "expected_stations": len(self.codes),
                            "note": "Mean of available daily station means, including partial readings. Contributors may vary. Daily summaries preferred, otherwise finest-cadence sample means; intraday completeness is unknown unless supplied on daily summaries. Units come from metadata."})
        return {"metadata": self.metadata, "metrics": metrics}

    @cached_property
    def alerts(self):
        insights = []
        if self.rainfall['status'] != 'ok':
            insights.append({"code": "rainfall_gaps", "severity": "info", "title": "Rainfall coverage is incomplete",
                             "message": "Reported rainfall uses available readings, including partial accumulations. Check record coverage and sampling completeness; totals are not estimates of missing rainfall. SPI and historical percentiles use provisional available-day means; confirmed dry spells retain qualifying observations.",
                             "metric": "record_coverage_pct", "value": self.rainfall['record_coverage_pct']})
        percentile = self.historical["comparison"]["percentile"]
        if percentile is not None and percentile <= 20:
            insights.append({"code": "low_rainfall_percentile", "severity": "attention", "title": "Rainfall is historically low",
                             "message": "The matched-window rainfall percentile is at or below 20; inspect station results and local water conditions.",
                             "metric": "rainfall_percentile", "value": percentile})
        for metric, title in [("rainfall_mm", "Lowest rainfall received"), ("longest_confirmed_dry_spell_days", "Longest confirmed dry run"), ("spi_3", "Lowest SPI-3")]:
            extreme = self.drought["comparison"]["station_extremes"].get(metric)
            if extreme:
                insights.append({"code": metric, "severity": "monitor", "title": title,
                                 "message": "Compare these stations with the area assessment. These are relative priorities, not official warnings.",
                                 "metric": metric, **extreme})
        return {"metadata": self.metadata, "insights": insights}

    @cached_property
    def data_status(self):
        rows = self.service.dashboard.latest_updates(self.codes)
        return {"metadata": self.metadata, "updates": rows,
                "stations_without_updates": sorted(set(self.codes) - {r["station_code"] for r in rows})}

    def full(self, weeks=8, reference_mm=25.):
        return {"metadata": self.metadata, "overview": self.overview, "rainfall": self.rainfall,
                "drought": self.drought, "historical": self.historical, "weekly": self.weekly(weeks, reference_mm),
                "stations": self.station_summary, "alerts": self.alerts, "data_status": self.data_status}
