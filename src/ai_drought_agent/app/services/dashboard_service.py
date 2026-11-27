"""Dashboard orchestration over database repositories and existing scientific services.

No LLM, MCP transport, mock observations, or HTTP concepts belong in this layer.
"""
from calendar import monthrange
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from math import isfinite
from statistics import mean
from zoneinfo import ZoneInfo
from threading import RLock
from time import monotonic

from ai_drought_agent.app.database.repositories.dashboard_repository import DashboardRepository
from ai_drought_agent.app.database.repositories.observation_repository import ObservationRepository
from ai_drought_agent.app.database.repositories.station_repository import StationRepository
from ai_drought_agent.app.database.repositories.variable_repository import VariableRepository
from ai_drought_agent.app.services.drought_service import DroughtService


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

    def __post_init__(self):
        if self.start > self.end or (self.end - self.start).days >= 366:
            raise ValueError("Reporting windows must contain 1–366 inclusive days.")
        if self.start < date(1900, 1, 1):
            raise ValueError("Reporting dates must be on or after 1900-01-01.")
        if self.end >= datetime.now(ZoneInfo(TIMEZONE)).date():
            raise ValueError("The reporting period must end on a completed American Samoa local day.")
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
    )}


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
        else:
            rainfall = set(self.cached_input(('eligible_daily', 'precipitation'),
                lambda: self.observations.list_daily_station_codes("precipitation")))
            selected = {s.code: s for s in known.values() if s.status == "active" and s.code in rainfall}
        if not selected:
            raise ValueError("No active stations with stored daily rainfall are available.")
        if len(selected) > 50:
            raise ValueError("Network exceeds 50 stations; select an explicit group of up to 50 stations.")
        return DashboardSnapshot(self, window, [selected[key] for key in sorted(selected)])


class DashboardSnapshot:
    """Request-scoped cached inputs; the combined endpoint does not repeat rainfall queries."""
    def __init__(self, service, window, stations):
        self.service, self.window, self.stations = service, window, stations
        self.drought_service = DroughtService()
        self.codes = [s.code for s in stations]
        self.days = (window.end - window.start).days + 1
        self.month = window.spi_month
        self.metadata = {
            "start_date": window.start, "end_date": window.end, "days": self.days,
            "station_codes": self.codes,
            "scope": "selected_stations" if window.codes else "active_station_network",
            "generated_at": datetime.now(UTC),
            "notices": [
                "Island membership is not stored; supply verified station codes for an island-specific scope.",
                "SPI-based USDM equivalents are indicators, not official drought designations.",
                "Missing, invalid, non-finite, and conflicting daily rainfall records leave gaps.",
            ],
        }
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
        return self.service.cached_input(('rainfall', tuple(self.codes), start, end),
            lambda: self.drought_service.rainfall_by_station(
                self.service.observations.get_multi_station_daily_observations(self.codes, "precipitation", start, end), self.codes))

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
    def drought(self):
        def assess(series):
            return {"spi": self.drought_service.spi_report(series, self.month),
                    "dry_spell": self.drought_service.longest_dry_spell(series, self.window.start, self.window.end, self.window.threshold_mm),
                    "historical_comparison": self.drought_service.historical_comparison(series, self.window.start, self.window.end)}
        area = assess(self.area)  # Area first, then station-wide assessments and comparison.
        stations = [{"station_code": code, **assess(self.rain_by_station[code])} for code in self.codes]
        return {"metadata": self.metadata, "ending_month": self.month.isoformat()[:7], "area": area,
                "stations": stations, "comparison": self.drought_service.compare_station_reports(stations)}

    @cached_property
    def rainfall(self):
        points, running, missing = [], 0., 0
        for day in days_between(self.window.start, self.window.end):
            value = self.area.get(day)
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
            elif not missing:
                running += value
            points.append({"date": day, "rainfall_mm": value,
                           "cumulative_rainfall_mm": None if missing else running,
                           "previous_period_mm": self.area.get(day - timedelta(days=self.days)),
                           "historical_mean_mm": mean(historical) if historical else None,
                           "historical_samples": len(historical),
                           "reporting_stations": sum(day in series for series in self.rain_by_station.values())})
        return {"metadata": self.metadata, "observed_days": self.days - missing, "missing_days": missing,
                "total_rainfall_mm": None if missing else running, "points": points}

    @cached_property
    def historical(self):
        return {"metadata": self.metadata,
                "comparison": self.drought_service.historical_comparison(self.area, self.window.start, self.window.end),
                "windows": self.drought_service.historical_rainfall_windows(self.area, self.window.start, self.window.end)}

    def weekly(self, weeks=8, reference_mm=25.):
        rows = []
        for offset in reversed(range(weeks)):
            end = self.window.end - timedelta(days=7 * offset)
            start = end - timedelta(days=6)
            total, missing = self.drought_service._rainfall_total(self.area, start, end)
            rows.append({"start_date": start, "end_date": end, "rainfall_mm": total,
                         "missing_days": missing, "below_reference": total < reference_mm if total is not None else None})
        return {"metadata": self.metadata, "threshold_mm": reference_mm, "weeks": rows}

    @cached_property
    def station_summary(self):
        rows = []
        for station in self.stations:
            dry = self.drought_service.longest_dry_spell(self.rain_by_station[station.code], self.window.start, self.window.end, self.window.threshold_mm)
            total, missing = self.drought_service._rainfall_total(self.rain_by_station[station.code], self.window.start, self.window.end)
            rows.append({"station": station_data(station), "rainfall_mm": total, "missing_days": missing,
                         "observed_days": dry["observed_days"], "longest_confirmed_dry_spell_days": dry["longest_confirmed_run_days"]})
        complete = [row for row in rows if row["missing_days"] == 0]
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
             "status": "ok" if total is not None else "unavailable", "observed_days": self.rainfall["observed_days"],
             "expected_days": self.days, "contributing_stations": len(self.codes), "note": "Sum of complete, equally weighted area daily rainfall."},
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
                    grouped[key] = (priority, row["value"])
            contributors = sorted({station for station, _ in grouped})
            daily = [mean(grouped[(station, day)][1] for station in contributors)
                     for day in days_between(self.window.start, self.window.end)
                     if contributors and all((station, day) in grouped for station in contributors)]
            variable = metadata.get(actual[code])
            metrics.append({"code": code, "label": variable.name if variable else code.replace("_", " ").title(),
                            "source_variable_code": actual[code],
                            "unit": variable.unit if variable else None, "value": mean(daily) if daily else None,
                            "status": "ok" if len(daily) == self.days and len(contributors) == len(self.codes) else "partial" if daily else "unavailable",
                            "observed_days": len(daily), "expected_days": self.days,
                            "contributing_stations": len(contributors), "expected_stations": len(self.codes),
                            "note": "Mean of complete days among selected stations with usable data for this variable; partial status identifies spatial/time gaps. Daily summaries preferred, otherwise finest-cadence sample means. Units come from metadata, not assumed mm or Celsius."})
        return {"metadata": self.metadata, "metrics": metrics}

    @cached_property
    def alerts(self):
        insights = []
        if self.rainfall["missing_days"]:
            insights.append({"code": "rainfall_gaps", "severity": "info", "title": "Rainfall coverage is incomplete",
                             "message": "Missing days prevent a complete-period area rainfall total. Review coverage before ranking conditions.",
                             "metric": "missing_days", "value": self.rainfall["missing_days"]})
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
